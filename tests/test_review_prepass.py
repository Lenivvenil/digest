"""Excerpt pre-pass marks preferred work without changing the packet contract (#338)."""

from __future__ import annotations

import json
import logging
import textwrap
from copy import deepcopy
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx
import pytest

from digest.adapters.models.execution import ModelExecution
from digest.application import prepass as prepass_module
from digest.application import review as review_module
from digest.application import shortlist as shortlist_module
from digest.application.candidate_review import merge_candidates, plan_packet
from digest.application.prepass import (
    PREPASS_MAX_MARKS_PER_BATCH,
    PREPASS_SPACING_SECONDS,
    build_prepass_messages,
    prepass_window,
    run_prepass,
)
from digest.application.review import run_primary_review
from digest.application.shortlist import run_shortlist
from digest.config import Config, PrepassConfig, ShortlistConfig, load_config
from digest.domain.editorial.candidate_policy import shortlist_order
from digest.domain.editorial.candidates import CandidateProgress
from digest.llm import request_budget_remaining, set_request_limit
from scripts.review_fixture import fixture_articles
from tests.test_candidate_review import NOW, _spread
from tests.test_review_shortlist import CATEGORIES, _Clock, _groq_primary, _ids, _Provider, _with_provider


def _progress(batches: int = 2, per_category: int = 12) -> tuple[Config, CandidateProgress]:
    config, articles = _spread(CATEGORIES, per_category=per_category)
    config.review.prepass = PrepassConfig(max_batches=batches)
    return config, merge_candidates(CandidateProgress(), articles, config, {}, now=NOW)


def _picks(*numbers: int) -> str:
    return json.dumps({"picks": list(numbers)})


@pytest.fixture(autouse=True)
def _no_managed_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PREPARATION_DEADLINE", raising=False)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    clock = _Clock(100.0)
    for module in (prepass_module, shortlist_module, review_module):
        monkeypatch.setattr(module, "_monotonic", clock.monotonic)
    for module in (prepass_module, shortlist_module, review_module):
        monkeypatch.setattr(module, "_sleep", clock.sleep)
    return clock


def test_off_by_default_and_window_empty() -> None:
    config, progress = _progress(batches=0)
    assert config.review.prepass == PrepassConfig(0, 60000)
    assert prepass_window(progress, config, NOW) == []


@pytest.mark.asyncio
async def test_zero_batches_make_no_request_and_keep_the_packet() -> None:
    config, progress = _progress(batches=0)
    baseline = plan_packet(deepcopy(progress), config, NOW)
    provider = _Provider([])
    result = await _with_provider(provider, run_prepass(progress, config, execution=ModelExecution(), now=NOW))
    assert result.outcome == "disabled" and result.preferred == frozenset() and provider.calls == []
    packet = plan_packet(progress, config, NOW, preferred=result.preferred)
    assert baseline is not None and packet is not None and asdict(packet) == asdict(baseline)


@pytest.mark.asyncio
async def test_batches_offer_planner_order_excerpts_and_mark_preferred(clock: _Clock) -> None:
    config, progress = _progress(batches=2)
    order = shortlist_order(progress, NOW)
    size = config.review.max_evidence_articles
    provider = _Provider([_picks(size, size - 1), _picks(1)])
    result = await _with_provider(provider, run_prepass(progress, config, execution=ModelExecution(), now=NOW))
    assert result.outcome == "ok" and len(provider.calls) == 2
    assert result.covered == frozenset(item.identity for item in order[: 2 * size])
    assert result.preferred == frozenset({order[size - 1].identity, order[size - 2].identity, order[size].identity})
    assert [batch.marked for batch in result.batches] == [2, 1]
    first = provider.calls[0][1]
    lines = first["messages"][1]["content"].split("Items:\n", 1)[1].splitlines()
    assert len(lines) == size and set(json.loads(lines[0])) == {"n", "t", "s", "e"}
    assert first["request_timeout_seconds"] == 25.0
    expected = 2048 if config.review.primary.provider == "gemini" else 512
    assert first["max_output_tokens"] == expected
    assert all(item.status == "not_presented" for item in progress.candidates.values())
    packet = plan_packet(progress, config, NOW, preferred=result.preferred)
    assert packet is not None and result.preferred <= set(_ids(packet))


def test_excerpts_are_cut_to_the_review_excerpt_length() -> None:
    config, progress = _progress()
    config.review.max_excerpt_chars = 60
    batch = shortlist_order(progress, NOW)[:3]
    batch[0].article = replace(batch[0].article, description="word " * 200)
    messages = build_prepass_messages(batch, config)
    first = json.loads(messages[1]["content"].split("Items:\n", 1)[1].splitlines()[0])
    assert len(first["e"]) <= 60 and first["n"] == 1


@pytest.mark.asyncio
async def test_marks_per_batch_are_capped() -> None:
    config, progress = _progress(batches=1)
    provider = _Provider([_picks(*range(1, 12))])
    result = await _with_provider(provider, run_prepass(progress, config, execution=ModelExecution(), now=NOW))
    assert len(result.preferred) == PREPASS_MAX_MARKS_PER_BATCH


@pytest.mark.asyncio
async def test_a_failed_batch_is_skipped_without_retry(clock: _Clock) -> None:
    config, progress = _progress(batches=3)
    request = httpx.Request("POST", "https://provider.example/prepass")
    error = httpx.HTTPStatusError("busy", request=request, response=httpx.Response(503, request=request))
    provider = _Provider([_picks(1), error, "{not json"])
    result = await _with_provider(provider, run_prepass(progress, config, execution=ModelExecution(), now=NOW))
    assert len(provider.calls) == 3 and not provider.outcomes
    assert result.outcome == "partial" and len(result.preferred) == 1
    assert [batch.outcome for batch in result.batches] == ["ok", "failed", "failed"]


@pytest.mark.asyncio
async def test_closing_deadline_keeps_the_marks_collected_so_far(monkeypatch: pytest.MonkeyPatch) -> None:
    config, progress = _progress(batches=3)
    slacks = iter([1000.0, 1000.0, 100.0])
    monkeypatch.setattr(review_module, "managed_deadline_slack", lambda *_args, **_kw: next(slacks))
    provider = _Provider([_picks(1), _picks(2)])
    result = await _with_provider(provider, run_prepass(progress, config, execution=ModelExecution(), now=NOW))
    assert len(provider.calls) == 2 and result.outcome == "partial_deadline" and len(result.preferred) == 2


class _Heavy(_Provider):
    """Each batch reports 4,000 tokens."""

    async def __call__(self, client: Any, used: Any, messages: list[dict[str, str]], *args: Any, **kwargs: Any) -> Any:
        await super().__call__(client, used, messages, *args, **kwargs)
        return _picks(1), {"finish_reason": "stop", "prompt_tokens": 3800, "completion_tokens": 200}


@pytest.mark.asyncio
async def test_token_cap_stops_before_the_next_batch() -> None:
    config, progress = _progress(batches=3)
    config.review.prepass = PrepassConfig(max_batches=3, max_tokens=7000)
    provider = _Heavy([_picks(1)])
    result = await _with_provider(provider, run_prepass(progress, config, execution=ModelExecution(), now=NOW))
    assert len(provider.calls) == 1 and result.tokens == 4000
    assert result.outcome == "partial_token_budget" and len(result.preferred) == 1
    tight = _Provider([])
    with patch.object(prepass_module, "PREPASS_FIRST_BATCH_TOKEN_ESTIMATE", 8000):
        stopped = await _with_provider(tight, run_prepass(progress, config, execution=ModelExecution(), now=NOW))
    assert tight.calls == [] and stopped.outcome == "stopped_token_budget"


@pytest.mark.asyncio
async def test_active_stage_allowance_is_never_spent(monkeypatch: pytest.MonkeyPatch) -> None:
    config, progress = _progress(batches=2)
    monkeypatch.setattr(prepass_module, "_budget_claimed", lambda: True)
    provider = _Provider([])
    result = await _with_provider(provider, run_prepass(progress, config, execution=ModelExecution(), now=NOW))
    assert result.outcome == "budget_claimed" and provider.calls == []
    assert prepass_window(progress, config, NOW) == []


@pytest.mark.asyncio
async def test_prepass_does_not_consume_the_local_request_cap() -> None:
    config, progress = _progress(batches=2)
    execution = ModelExecution()
    provider = _Provider([_picks(1), _picks(1)])

    async def run() -> tuple[int | None, int | None, Any]:
        set_request_limit(config, execution, 3)
        before = request_budget_remaining(config, execution)
        result = await run_prepass(progress, config, execution=execution, now=NOW)
        return before, request_budget_remaining(config, execution), result

    before, after, result = await _with_provider(provider, run())
    assert result.outcome == "ok" and before == after == 3


@pytest.mark.asyncio
async def test_groq_route_keeps_a_token_minute_between_shortlist_batches_and_review(clock: _Clock) -> None:
    config, progress = _progress(batches=2)
    config.review.shortlist = ShortlistConfig(enabled=True)
    _groq_primary(config)
    execution = ModelExecution()
    provider = _Provider([_picks(1), _picks(1), _picks(2), "review"])

    async def day() -> Any:
        prepass = await run_prepass(progress, config, execution=execution, now=NOW)
        await run_shortlist(progress, config, execution=execution, now=NOW, exclude=prepass.covered)
        return await run_primary_review(fixture_articles(), config, execution=execution)

    await _with_provider(provider, day())
    groq = config.review.primary.model
    assert [model for model, _ in provider.calls] == [groq] * 4
    # Batch 1 starts at once; batch 2 and the shortlist wait out the pre-pass spacing, the review the shortlist's.
    assert clock.slept == [PREPASS_SPACING_SECONDS, PREPASS_SPACING_SECONDS, 60.0]


@pytest.mark.asyncio
async def test_shortlist_offers_only_the_queue_beyond_the_window() -> None:
    config, progress = _progress(batches=1)
    config.review.shortlist = ShortlistConfig(enabled=True)
    window = prepass_window(progress, config, NOW)
    provider = _Provider([_picks(1)])
    result = await _with_provider(provider, run_shortlist(
        progress, config, execution=ModelExecution(), now=NOW, exclude=frozenset(item.identity for item in window)))
    order = shortlist_order(progress, NOW)
    assert result.preferred == frozenset({order[len(window)].identity})
    assert window[0].article.title not in provider.calls[0][1]["messages"][1]["content"]


@pytest.mark.asyncio
async def test_preparation_merges_both_preferences_and_logs_the_prepass(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    from digest.application.preparation import CandidatePool, _shortlisted_inputs
    from digest.radar.collector import CollectionInventory

    now = datetime.now(UTC)
    config, articles = _spread(CATEGORIES, per_category=12, published=now)
    config.review.shortlist = ShortlistConfig(enabled=True)
    config.review.prepass = PrepassConfig(max_batches=1)
    progress = merge_candidates(CandidateProgress(), articles, config, {}, now=now)
    pool = CandidatePool(progress, CollectionInventory(), {})
    order = shortlist_order(progress, now)
    size = config.review.max_evidence_articles
    provider = _Provider([_picks(size), _picks(1)])  # Pre-pass first, then the shortlist.
    with caplog.at_level(logging.INFO, logger="digest.application.preparation"):
        merged, preferred = await _with_provider(
            provider, _shortlisted_inputs(pool, config, config, {}, str(tmp_path), ModelExecution()))
    assert merged is not None and preferred == frozenset({order[size].identity, order[size - 1].identity})
    line = next(record.getMessage() for record in caplog.records if "Excerpt pre-pass" in record.getMessage())
    assert f"ok; 1 batches tried, {size} items read, 1 marked, 940 tokens" in line


@pytest.mark.asyncio
async def test_preparation_with_zero_batches_runs_the_shortlist_as_before(tmp_path: Path) -> None:
    from digest.application.preparation import CandidatePool, _shortlisted_inputs
    from digest.radar.collector import CollectionInventory

    now = datetime.now(UTC)
    config, articles = _spread(CATEGORIES, per_category=12, published=now)
    config.review.shortlist = ShortlistConfig(enabled=True)
    progress = merge_candidates(CandidateProgress(), articles, config, {}, now=now)
    order = shortlist_order(progress, now)
    alone = _Provider([_picks(1)])
    baseline = await _with_provider(
        alone, run_shortlist(deepcopy(progress), config, execution=ModelExecution(), now=now))
    pool = CandidatePool(progress, CollectionInventory(), {})
    provider = _Provider([_picks(1)])
    with patch("digest.application.prepass.run_prepass", side_effect=AssertionError("no prepass")):
        _, preferred = await _with_provider(
            provider, _shortlisted_inputs(pool, config, config, {}, str(tmp_path), ModelExecution()))
    assert preferred == baseline.preferred == frozenset({order[0].identity})
    assert provider.calls[0][1]["messages"] == alone.calls[0][1]["messages"]


@pytest.mark.asyncio
async def test_reading_brief_keeps_the_prepass_out() -> None:
    config, progress = _progress(batches=2)
    config.reading_brief = replace(config.reading_brief, enabled=True)
    provider = _Provider([])
    result = await _with_provider(provider, run_prepass(progress, config, execution=ModelExecution(), now=NOW))
    assert result.outcome == "reading_brief" and provider.calls == []
    assert prepass_window(progress, config, NOW) == []


@pytest.mark.asyncio
async def test_a_rate_limited_batch_stops_the_prepass() -> None:
    config, progress = _progress(batches=3)
    request = httpx.Request("POST", "https://provider.example/prepass")
    limited = httpx.HTTPStatusError("slow down", request=request, response=httpx.Response(
        429, request=request, headers={"retry-after": "600"}))
    provider = _Provider([_picks(1), limited])
    result = await _with_provider(provider, run_prepass(progress, config, execution=ModelExecution(), now=NOW))
    assert len(provider.calls) == 2 and result.outcome == "partial_cooldown"


class _NoUsage(_Provider):
    async def __call__(self, client: Any, used: Any, messages: list[dict[str, str]], *args: Any, **kwargs: Any) -> Any:
        await super().__call__(client, used, messages, *args, **kwargs)
        return _picks(1), {"finish_reason": "stop"}


@pytest.mark.asyncio
async def test_missing_usage_and_failed_answers_are_charged_at_the_estimate() -> None:
    config, progress = _progress(batches=3)
    config.review.prepass = PrepassConfig(max_batches=3, max_tokens=15000)
    provider = _NoUsage([_picks(1), _picks(1), _picks(1)])
    result = await _with_provider(provider, run_prepass(progress, config, execution=ModelExecution(), now=NOW))
    assert len(provider.calls) == 2 and result.tokens == 14000 and result.outcome == "partial_token_budget"
    broken = _Provider(["{not json", "{not json", "{not json"])
    failed = await _with_provider(broken, run_prepass(progress, config, execution=ModelExecution(), now=NOW))
    assert len(broken.calls) == 2 and failed.tokens == 14000 and failed.outcome == "stopped_token_budget"


@pytest.mark.asyncio
async def test_an_undispatched_batch_gives_its_request_back() -> None:
    config, progress = _progress(batches=2)
    execution = ModelExecution()
    provider = _Provider([])

    async def run() -> tuple[int | None, Any]:
        set_request_limit(config, execution, 3)
        state = execution.request_state(config.llm)
        route = (config.review.primary.provider, config.review.primary.model)
        state.unavailable_until[route] = float("inf")
        result = await run_prepass(progress, config, execution=execution, now=NOW)
        return request_budget_remaining(config, execution), result

    remaining, result = await _with_provider(provider, run())
    assert provider.calls == [] and remaining == 3 and result.outcome in {"failed", "stopped_cooldown"}


@pytest.mark.asyncio
async def test_preparation_with_both_off_skips_everything(tmp_path: Path) -> None:
    from digest.application.preparation import CandidatePool, _shortlisted_inputs
    from digest.radar.collector import CollectionInventory

    config, progress = _progress(batches=0)
    pool = CandidatePool(progress, CollectionInventory(), {})
    with patch("digest.application.prepass.run_prepass", side_effect=AssertionError("no prepass")):
        assert await _shortlisted_inputs(pool, config, config, {}, str(tmp_path), ModelExecution()) == (
            None, frozenset())


CONFIG = """
    llm:
      providers:
        - name: groq
          model: llama-3.3-70b-versatile
          role: [summarize]
    sources:
      - name: Test Feed
        url: https://example.com/feed
        category: Test
        enabled: true
"""


def _load(tmp_path: Path, review: str) -> Config:
    path = tmp_path / "config.yaml"
    path.write_text(textwrap.dedent(CONFIG) + review, encoding="utf-8")
    return load_config(path)


def test_prepass_config_loads_and_validates(tmp_path: Path) -> None:
    assert _load(tmp_path, "").review.prepass == PrepassConfig()
    assert _load(tmp_path, "review: {prepass: {max_batches: 3}}\n").review.prepass == PrepassConfig(3, 60000)


@pytest.mark.parametrize("value", ["[]", "{max_batches: 21}", "{max_batches: -1}", "{max_batches: true}",
                                   "{max_tokens: 100}", "{batch: 3}"])
def test_prepass_config_rejects_invalid_settings(tmp_path: Path, value: str) -> None:
    with pytest.raises(ValueError, match="review.prepass"):
        _load(tmp_path, f"review: {{prepass: {value}}}\n")


def test_both_pre_screens_admit_essays_culture_and_unfolding_events() -> None:
    from digest.application.shortlist import build_shortlist_messages

    config, progress = _progress()
    config.review.shortlist = ShortlistConfig(enabled=True)
    batch = shortlist_order(progress, NOW)[:3]
    shortlist_system = build_shortlist_messages(batch, config)[0][0]["content"]
    prepass_system = build_prepass_messages(batch, config)[0]["content"]
    for system in (shortlist_system, prepass_system):
        assert "including unfolding ones" in system and "essays or culture and history pieces" in system
        assert "bare opinion" in system and "concrete developments" not in system
