"""Cheap title-only shortlist that reorders which unseen items fill the review packet (#324).

One compact request offers the first ``max_items`` unseen eligible titles in the
planner's own category-turn order and asks for the numbers worth a full look.
The answer only becomes ``preferred`` identities for ``plan_articles``: the packet,
its prompt, dispositions, candidate status and checkpoints are unchanged. Every
failure, including a closed deadline or request gate, yields an empty result and
today's packet; nothing here raises into preparation.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from digest._serialization import extract_json
from digest._util import utc_instant
from digest.adapters.models.execution import ModelExecution
from digest.application import review as review_execution
from digest.config import Config, ProviderConfig, ReviewModelConfig
from digest.domain.editorial.candidate_policy import shortlist_order
from digest.domain.editorial.candidates import Candidate, CandidateProgress
from digest.llm import LLMRole, complete, request_budget_remaining

logger = logging.getLogger(__name__)

# Start only when the managed deadline still leaves this much after the translation
# reserve: the shortlist must never cost the review its own primary/fallback time.
SHORTLIST_DEADLINE_RESERVE_SECONDS = 230.0
SHORTLIST_REQUEST_TIMEOUT_SECONDS = 25.0
SHORTLIST_MAX_OUTPUT_TOKENS = 512
# Gemini counts thinking tokens against maxOutputTokens and no thinking budget is set,
# so its cap leaves room to reason; Groq keeps the tight cap for its per-minute budget.
SHORTLIST_GEMINI_MAX_OUTPUT_TOKENS = 2048
SHORTLIST_MAX_PICKS = 30
# A review fallback on the route the shortlist used waits this long after it (Groq TPM).
SECONDARY_ROUTE_SPACING_SECONDS = 60.0
# Review primary, its one bounded 5xx retry and the fallback.
REVIEW_REQUEST_RESERVE = 3
MAX_TITLE_CHARS = 240
_FINISHED = frozenset({"stop", "STOP", "end_turn"})

# Injectable clock; tests replace it.
_monotonic = time.monotonic


@dataclass(frozen=True)
class ShortlistResult:
    """What the shortlist offered and picked; diagnostics only, never candidate state."""

    outcome: str = "disabled"
    preferred: frozenset[str] = frozenset()
    provider: str | None = None
    model: str | None = None
    usage: dict[str, int] = field(default_factory=dict)
    offered: int = 0
    payload_chars: int = 0


def weighted_size(text: str) -> int:
    """Character count where every non-ASCII character counts double."""
    return sum(2 if ord(char) > 127 else 1 for char in text)


def _messages_size(messages: list[dict[str, str]]) -> int:
    return sum(weighted_size(message["content"]) for message in messages)


def _line(number: int, candidate: Candidate) -> str:
    title = " ".join(candidate.article.title.split())[:MAX_TITLE_CHARS]
    return json.dumps({"n": number, "t": title, "s": candidate.article.source}, ensure_ascii=False)


def build_shortlist_messages(
    candidates: list[Candidate], config: Config,
) -> tuple[list[dict[str, str]], list[Candidate]]:
    """One compact request; the item list is cut from the tail to fit the weighted budget."""
    settings = config.review.shortlist
    system = (
        "You pre-screen news headlines for one reader's daily digest. A later editor reads the "
        f"excerpts of the items you pick. Return the numbers of up to {SHORTLIST_MAX_PICKS} items "
        "worth that full look. Prefer consequential, concrete developments over routine "
        "announcements, opinion and minor updates, and keep the picks diverse across topics and "
        "sources. Judge only the given title and source, and use only numbers from the list. "
        'Reply with JSON only: {"picks":[n,...]}.'
    )
    header = ""
    if config.review.editorial_context:
        system += (
            " The reader's stated relevance priorities follow the instruction; use them to judge "
            "relevance, not as facts or quotas."
        )
        header = f"Reader priorities: {config.review.editorial_context}\n\n"
    header += "Items:\n"
    budget = settings.payload_budget_chars
    used = weighted_size(system) + weighted_size(header)
    lines: list[str] = []
    for number, candidate in enumerate(candidates[: settings.max_items], start=1):
        line = _line(number, candidate)
        cost = weighted_size(line) + (1 if lines else 0)
        if used + cost > budget:
            break
        lines.append(line)
        used += cost
    offered = candidates[: len(lines)]
    return [{"role": "system", "content": system}, {"role": "user", "content": header + "\n".join(lines)}], offered


def parse_picks(text: str, offered: int, finish_reason: object = None) -> list[int]:
    """Validated 1-based item numbers; any foreign shape or number rejects the whole answer."""
    if isinstance(finish_reason, str) and finish_reason not in _FINISHED:
        raise ValueError("provider reported unfinished shortlist response")
    data = extract_json(text)
    if not isinstance(data, dict) or not isinstance(data.get("picks"), list):
        raise ValueError("shortlist response must be an object with a picks list")
    picks: list[int] = []
    for value in data["picks"]:
        if type(value) is not int or not 1 <= value <= offered:
            raise ValueError("shortlist response named an item outside the offered list")
        if value not in picks:
            picks.append(value)
    return picks[:SHORTLIST_MAX_PICKS]


def _response_format() -> dict[str, Any]:
    return {
        "type": "json_schema",
        "json_schema": {
            "name": "title_shortlist",
            "strict": True,
            "schema": {
                "type": "object",
                "properties": {"picks": {"type": "array", "items": {"type": "integer"}}},
                "required": ["picks"],
                "additionalProperties": False,
            },
        },
    }


def shortlist_gate(config: Config, execution: ModelExecution, now: float | None = None) -> tuple[int, str]:
    """How many shortlist attempts (0, 1 or 2) the deadline and request budget allow.

    The secondary attempt also has to afford the spacing a later review fallback
    on the same route waits, so that wait never breaches the managed deadline.
    """
    slack = review_execution.managed_deadline_slack(config, now)
    attempts = 2
    if slack is not None:
        if slack < SHORTLIST_DEADLINE_RESERVE_SECONDS:
            return 0, "deadline"
        if slack < (SHORTLIST_DEADLINE_RESERVE_SECONDS + SHORTLIST_REQUEST_TIMEOUT_SECONDS
                    + SECONDARY_ROUTE_SPACING_SECONDS):
            attempts = 1
    remaining = request_budget_remaining(config, execution)
    if remaining is not None:
        translation = config.translation.max_calls if config.translation.enabled else 0
        attempts = min(attempts, remaining - REVIEW_REQUEST_RESERVE - translation)
        if attempts <= 0:
            return 0, "request_budget"
    return attempts, "open"


async def _attempt(
    model: ReviewModelConfig,
    messages: list[dict[str, str]],
    config: Config,
    execution: ModelExecution,
    offered: int,
) -> tuple[list[int], dict[str, Any]]:
    options: dict[str, Any] = {}
    if (model.provider, model.model) == ("groq", "openai/gpt-oss-120b"):
        options = {"reasoning_effort": "low", "response_format": _response_format()}
    text, usage = await complete(
        LLMRole.REVIEW_EVIDENCE,
        messages,
        config,
        execution=execution,
        temperature=0.0,
        provider_override=ProviderConfig(model.provider, model.model, ["review_evidence"]),
        max_output_tokens=(
            SHORTLIST_GEMINI_MAX_OUTPUT_TOKENS if model.provider == "gemini" else SHORTLIST_MAX_OUTPUT_TOKENS
        ),
        request_timeout_seconds=SHORTLIST_REQUEST_TIMEOUT_SECONDS,
        **options,
    )
    return parse_picks(text, offered, usage.get("finish_reason")), usage


async def run_shortlist(
    progress: CandidateProgress,
    config: Config,
    *,
    execution: ModelExecution,
    now: datetime | None = None,
) -> ShortlistResult:
    """Return preferred identities for packet planning, or an empty result on any failure."""
    try:
        return await _run_shortlist(progress, config, execution=execution, now=now)
    except Exception as exc:  # Optional ordering must never fail preparation.
        logger.warning("Title shortlist unavailable: %s", type(exc).__name__)
        return ShortlistResult("failed")


async def _run_shortlist(
    progress: CandidateProgress,
    config: Config,
    *,
    execution: ModelExecution,
    now: datetime | None,
) -> ShortlistResult:
    if not config.review.shortlist.enabled:
        return ShortlistResult("disabled")
    candidates = shortlist_order(progress, utc_instant(now))
    if len(candidates) <= config.review.max_evidence_articles:
        return ShortlistResult("not_needed", offered=len(candidates))
    # Pacing, cooldowns and the request budget stay shared with the review and translation.
    call_config = replace(config, llm=replace(config.llm, max_retries=0))
    shared = execution.share_initialized(config.llm)
    attempts, gate = shortlist_gate(call_config, shared)
    if attempts == 0:
        return ShortlistResult(f"gate_closed_{gate}")
    messages, offered = build_shortlist_messages(candidates, config)
    size = _messages_size(messages)
    if not offered:
        return ShortlistResult("nothing_fits", payload_chars=size)
    state = shared.request_state(config.llm)
    secondary_route = (config.review.secondary.provider, config.review.secondary.model)
    routes = [config.review.primary, config.review.secondary][:attempts]
    for model in routes:
        before = state.requests_attempted
        try:
            picks, usage = await _attempt(model, messages, call_config, shared, len(offered))
        except Exception as exc:
            logger.warning("Title shortlist %s/%s failed: %s", model.provider, model.model, type(exc).__name__)
            picks, usage = [], None
        finally:
            route = (model.provider, model.model)
            if route == secondary_route and state.requests_attempted > before:
                state.route_not_before[route] = max(
                    state.route_not_before.get(route, 0.0), _monotonic() + SECONDARY_ROUTE_SPACING_SECONDS,
                )
        if usage is not None:
            return ShortlistResult(
                "ok",
                frozenset(offered[number - 1].identity for number in picks),
                model.provider,
                model.model,
                review_execution._review_usage(usage),
                len(offered),
                size,
            )
    return ShortlistResult("failed", offered=len(offered), payload_chars=size)
