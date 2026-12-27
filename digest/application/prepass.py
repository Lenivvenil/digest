"""Excerpt pre-pass: read the excerpts of more unseen work than one packet holds (#338).

Before the packet is planned, the front of the planner's own category-turn order is cut
into packet-size batches. Each batch offers title, source and the review's own excerpt
length, on the review primary's route, and asks which items deserve the editor's full
look. The marks only become ``preferred`` identities for ``plan_articles``, as the title
shortlist's picks do: no disposition, status, checkpoint or accounting record is written,
and only the final packet is frozen and reviewed. A failed batch is skipped without a
retry. Every batch first checks the managed deadline and the pre-pass's own token cap,
so the review keeps its time. Nothing here raises into preparation.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from digest._sanitize import sanitize_article
from digest._util import utc_instant
from digest.adapters.models.execution import ModelExecution
from digest.application import review as review_execution
from digest.application.shortlist import (
    MAX_TITLE_CHARS,
    SHORTLIST_DEADLINE_RESERVE_SECONDS,
    SHORTLIST_REQUEST_TIMEOUT_SECONDS,
    SPACED_PROVIDERS,
    _response_format,
    parse_picks,
)
from digest.config import Config, ProviderConfig
from digest.domain.editorial.candidate_policy import shortlist_order
from digest.domain.editorial.candidates import Candidate, CandidateProgress
from digest.llm import LLMRole, complete

logger = logging.getLogger(__name__)

PREPASS_REQUEST_TIMEOUT_SECONDS = 25.0
# One batch per token minute on a tight-TPM route (Groq free tier: 8,000 a minute).
PREPASS_SPACING_SECONDS = 65.0
PREPASS_MAX_OUTPUT_TOKENS = 512
# Gemini counts thinking against maxOutputTokens, as for the shortlist.
PREPASS_GEMINI_MAX_OUTPUT_TOKENS = 2048
PREPASS_MAX_MARKS_PER_BATCH = 5
# Before a batch: its own timeout, the spacing the review then waits on this route, and the
# shortlist's reserve for the review primary, fallback and translation.
PREPASS_DEADLINE_RESERVE_SECONDS = (
    SHORTLIST_DEADLINE_RESERVE_SECONDS + PREPASS_SPACING_SECONDS + PREPASS_REQUEST_TIMEOUT_SECONDS
)
# With the title shortlist on, it runs after the pre-pass: its wait and its own timeout.
PREPASS_SHORTLIST_RESERVE_SECONDS = PREPASS_SPACING_SECONDS + SHORTLIST_REQUEST_TIMEOUT_SECONDS
# Token estimate for a batch before any batch has reported usage.
PREPASS_FIRST_BATCH_TOKEN_ESTIMATE = 7000

# Injectable clock; tests replace both.
_monotonic = time.monotonic
_sleep = asyncio.sleep


@dataclass(frozen=True)
class PrepassBatch:
    """One batch's outcome; diagnostics only."""

    number: int
    outcome: str
    offered: int
    marked: int = 0
    tokens: int = 0


@dataclass(frozen=True)
class PrepassResult:
    """Marks and coverage of the pre-pass; never candidate state."""

    outcome: str = "disabled"
    preferred: frozenset[str] = frozenset()
    covered: frozenset[str] = frozenset()
    provider: str | None = None
    model: str | None = None
    batches: tuple[PrepassBatch, ...] = field(default_factory=tuple)
    tokens: int = 0


def _budget_claimed() -> bool:
    """A persistent stage allowance is active; the pre-pass never spends from it."""
    from digest.model_budget import ModelBudgetError, execution_from_env

    try:
        return execution_from_env() is not None
    except ModelBudgetError:
        return True


def _reading_brief(config: Config) -> bool:
    """The reading brief bounds the review by its own, shorter deadline; the pre-pass stays out."""
    return bool(getattr(getattr(config, "reading_brief", None), "enabled", False))


def prepass_window(progress: CandidateProgress, config: Config, now: datetime | None = None) -> list[Candidate]:
    """The unseen candidates the configured batches would offer, in planner order.

    Empty when the pre-pass is off, would not be needed, or must not run.
    """
    settings = config.review.prepass
    if settings.max_batches == 0 or _reading_brief(config) or _budget_claimed():
        return []
    candidates = shortlist_order(progress, utc_instant(now))
    size = config.review.max_evidence_articles
    if len(candidates) <= size:
        return []
    return candidates[: settings.max_batches * size]


def _line(number: int, candidate: Candidate, max_excerpt_chars: int) -> str:
    article = candidate.article
    title, excerpt, source = sanitize_article(article.title, article.description, article.source)
    title = " ".join(title.split())[:MAX_TITLE_CHARS]
    excerpt = " ".join(excerpt.split())[:max_excerpt_chars]
    return json.dumps({"n": number, "t": title, "s": source, "e": excerpt}, ensure_ascii=False)


def build_prepass_messages(batch: list[Candidate], config: Config) -> list[dict[str, str]]:
    """One batch request: title, source and the review's excerpt length per item."""
    system = (
        "You pre-screen news items for one reader's daily digest. Each item has a title, a "
        "source and an excerpt. A later editor reviews the items you mark. Return the numbers "
        f"of at most {PREPASS_MAX_MARKS_PER_BATCH} items worth that review, or none. Prefer "
        "consequential developments, including unfolding ones, and essays or culture and history "
        "pieces whose excerpt states a clear argument or idea, over routine announcements, bare "
        "opinion and minor updates, and keep the marks diverse across topics and sources. Judge only the given "
        "text and use only numbers from the list. "
        'Reply with JSON only: {"picks":[n,...]}.'
    )
    header = ""
    if config.review.editorial_context:
        system += (
            " The reader's stated relevance priorities follow the instruction; use them to judge "
            "relevance, not as facts or quotas."
        )
        header = f"Reader priorities: {config.review.editorial_context}\n\n"
    lines = [
        _line(number, candidate, config.review.max_excerpt_chars)
        for number, candidate in enumerate(batch, start=1)
    ]
    return [{"role": "system", "content": system}, {"role": "user", "content": header + "Items:\n" + "\n".join(lines)}]


def _tokens(usage: dict[str, Any]) -> int:
    total = 0
    for key in ("prompt_tokens", "completion_tokens"):
        value = usage.get(key)
        if type(value) is int and value > 0:
            total += value
    return total


async def run_prepass(
    progress: CandidateProgress,
    config: Config,
    *,
    execution: ModelExecution,
    now: datetime | None = None,
) -> PrepassResult:
    """Return the marks of every finished batch, or an empty result on any failure."""
    try:
        return await _run_prepass(progress, config, execution=execution, now=now)
    except Exception as exc:  # Optional ordering must never fail preparation.
        logger.warning("Excerpt pre-pass unavailable: %s", type(exc).__name__)
        return PrepassResult("failed")


async def _run_prepass(
    progress: CandidateProgress,
    config: Config,
    *,
    execution: ModelExecution,
    now: datetime | None,
) -> PrepassResult:
    settings = config.review.prepass
    if settings.max_batches == 0:
        return PrepassResult("disabled")
    if _reading_brief(config):
        return PrepassResult("reading_brief")
    if _budget_claimed():
        return PrepassResult("budget_claimed")
    window = prepass_window(progress, config, now)
    if not window:
        return PrepassResult("not_needed")
    size = config.review.max_evidence_articles
    model = config.review.primary
    route = (model.provider, model.model)
    spaced = model.provider in SPACED_PROVIDERS
    # Pacing and cooldowns stay shared with the shortlist and the review; retries do not.
    call_config = replace(config, llm=replace(config.llm, max_retries=0))
    shared = execution.share_initialized(config.llm)
    state = shared.request_state(config.llm)
    options: dict[str, Any] = {}
    if route == ("groq", "openai/gpt-oss-120b"):
        options = {"reasoning_effort": "low", "response_format": _response_format()}
    preferred: set[str] = set()
    covered: set[str] = set()
    batches: list[PrepassBatch] = []
    used = 0
    estimate = PREPASS_FIRST_BATCH_TOKEN_ESTIMATE
    reserve = PREPASS_DEADLINE_RESERVE_SECONDS + (
        PREPASS_SHORTLIST_RESERVE_SECONDS if config.review.shortlist.enabled else 0.0
    )
    stop = ""
    for number, start in enumerate(range(0, len(window), size), start=1):
        batch = window[start:start + size]
        wait = max(0.0, state.route_not_before.get(route, 0.0) - _monotonic()) if spaced else 0.0
        slack = review_execution.managed_deadline_slack(config)
        if slack is not None and slack - wait < reserve:
            stop = "deadline"
            break
        if used + estimate > settings.max_tokens:
            stop = "token_budget"
            break
        if wait > 0:
            await _sleep(wait)
        # The pre-pass has its own allowance: a local request cap, if any, grows by this attempt.
        if state.request_limit is not None:
            state.request_limit += 1
        before = state.requests_attempted
        try:
            text, usage = await complete(
                LLMRole.REVIEW_EVIDENCE,
                build_prepass_messages(batch, config),
                call_config,
                execution=shared,
                temperature=0.0,
                provider_override=ProviderConfig(model.provider, model.model, ["review_evidence"]),
                max_output_tokens=(
                    PREPASS_GEMINI_MAX_OUTPUT_TOKENS if model.provider == "gemini" else PREPASS_MAX_OUTPUT_TOKENS
                ),
                request_timeout_seconds=PREPASS_REQUEST_TIMEOUT_SECONDS,
                **options,
            )
            picks = parse_picks(text, len(batch), usage.get("finish_reason"))[:PREPASS_MAX_MARKS_PER_BATCH]
        except Exception as exc:
            if state.requests_attempted == before:
                if state.request_limit is not None:
                    state.request_limit -= 1  # Nothing was dispatched; give the attempt back.
            else:
                used += estimate  # A dispatched request spent tokens even without usable usage.
            logger.warning(
                "Excerpt pre-pass batch %d: failed (%s); %d offered, route %s/%s",
                number, type(exc).__name__, len(batch), model.provider, model.model,
            )
            batches.append(PrepassBatch(number, "failed", len(batch)))
            if state.unavailable_until.get(route, 0.0) > time.monotonic():
                stop = "cooldown"  # The route rests; more batches would only lengthen it.
                break
            continue
        finally:
            if spaced and state.requests_attempted > before:
                state.route_not_before[route] = max(
                    state.route_not_before.get(route, 0.0), _monotonic() + PREPASS_SPACING_SECONDS,
                )
        tokens = _tokens(usage)
        if tokens:
            estimate = tokens
        used += tokens or estimate
        marks = [batch[pick - 1].identity for pick in picks]
        preferred.update(marks)
        covered.update(candidate.identity for candidate in batch)
        batches.append(PrepassBatch(number, "ok", len(batch), len(marks), tokens))
        logger.info(
            "Excerpt pre-pass batch %d: ok; %d offered, %d marked, route %s/%s, usage %s, %d tokens so far",
            number, len(batch), len(marks), model.provider, model.model,
            review_execution._review_usage(usage), used,
        )
    finished = sum(item.outcome == "ok" for item in batches)
    total = -(-len(window) // size)
    if finished == total:
        outcome = "ok"
    elif finished:
        outcome = f"partial_{stop}" if stop else "partial"
    else:
        outcome = f"stopped_{stop}" if stop else "failed"
    return PrepassResult(
        outcome, frozenset(preferred), frozenset(covered), model.provider, model.model, tuple(batches), used,
    )
