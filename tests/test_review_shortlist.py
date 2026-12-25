"""Title-only shortlist reorders unseen admission without changing the packet contract (#324)."""

from __future__ import annotations

import json
import logging
import textwrap
import time
from collections import Counter
from copy import deepcopy
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from digest.adapters.models.execution import ModelExecution
from digest.application import review as review_module
from digest.application import shortlist as shortlist_module
from digest.application.candidate_review import merge_candidates, plan_packet
from digest.application.review import run_primary_review
from digest.application.shortlist import (
    SHORTLIST_MAX_PICKS,
    ShortlistResult,
    build_shortlist_messages,
    parse_picks,
    run_shortlist,
    shortlist_gate,
    weighted_size,
)
from digest.config import Config, ShortlistConfig, SourceConfig, load_config
from digest.domain.catalog.articles import article_hash
from digest.domain.editorial.candidate_policy import shortlist_order
from digest.domain.editorial.candidates import Candidate, CandidateArticle, CandidatePacket, CandidateProgress
from digest.llm import set_request_limit
from scripts.review_fixture import fixture_articles, fixture_config, fixture_response
from tests.test_candidate_review import NOW, _spread

CATEGORIES = {"ai": 5, "cloud": 5, "dev": 5, "security": 5, "science": 1, "world": 1}


def _ids(packet: CandidatePacket) -> list[str]:
    return [article_hash(item.title, item.link) for item in packet.articles]


def _spread_progress(per_category: int = 6) -> tuple[Config, CandidateProgress]:
    config, articles = _spread(CATEGORIES, per_category=per_category)
    config.review.shortlist = ShortlistConfig(enabled=True)
    return config, merge_candidates(CandidateProgress(), articles, config, {}, now=NOW)


def _status_error(status: int) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "https://provider.example/shortlist")
    return httpx.HTTPStatusError("offline", request=request, response=httpx.Response(status, request=request))


class _Provider:
    """Offline ``_call_provider`` double; each outcome is consumed by one dispatched request."""

    def __init__(self, outcomes: list[Any]) -> None:
        self.outcomes = list(outcomes)
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def __call__(self, client: Any, used: Any, messages: list[dict[str, str]], *args: Any, **kwargs: Any) -> Any:
        self.calls.append((used.model, {"messages": messages, "max_output_tokens": args[1] if len(args) > 1 else None,
                                        **kwargs}))
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        if outcome == "review":
            text, _ = await fixture_response(None, messages, None, provider_override=used)
            return text, {"finish_reason": "stop"}
        return outcome, {"finish_reason": "stop", "prompt_tokens": 900, "completion_tokens": 40}


async def _with_provider(provider: _Provider, coroutine: Any) -> Any:
    client = AsyncMock()
    client.__aenter__.return_value = client
    with (
        patch("httpx.AsyncClient", return_value=client),
        patch("digest.llm._call_provider", side_effect=provider.__call__),
    ):
        return await coroutine


# Planner -------------------------------------------------------------------------------------------------------


def test_empty_preference_reproduces_the_established_packet() -> None:
    config, progress = _spread_progress()
    baseline_state = deepcopy(progress)
    baseline = plan_packet(baseline_state, config, NOW)
    packet = plan_packet(progress, config, NOW, preferred=frozenset())
    unrelated = plan_packet(deepcopy(progress), config, NOW, preferred=frozenset({"0" * 64}))
    assert baseline is not None and packet is not None and unrelated is not None
    assert asdict(packet) == asdict(baseline) == asdict(unrelated)
    assert asdict(progress) == asdict(baseline_state)


def test_preferred_item_wins_its_category_slot_without_changing_category_counts() -> None:
    config, progress = _spread_progress()
    baseline = plan_packet(deepcopy(progress), config, NOW)
    assert baseline is not None and len(baseline.articles) == 20
    order = shortlist_order(progress, NOW)
    admitted = set(_ids(baseline))
    # The deepest unseen item of every category that the established plan leaves out.
    preferred = {}
    for candidate in order:
        if candidate.identity not in admitted:
            preferred[candidate.article.category] = candidate.identity
    packet = plan_packet(deepcopy(progress), config, NOW, preferred=frozenset(preferred.values()))
    assert packet is not None
    assert set(preferred.values()) <= set(_ids(packet))
    assert Counter(item.category for item in packet.articles) == Counter(item.category for item in baseline.articles)
    # The protected oldest-unseen opportunity is not a shortlist decision.
    assert packet.articles[0] == baseline.articles[0]
    assert packet.prompt_hash and packet.max_selections == baseline.max_selections


def _candidate(progress: CandidateProgress, source: SourceConfig, title: str, minute: int, status: str) -> Candidate:
    saved = CandidateArticle(title, f"https://{source.name}.example/{minute}", "Evidence excerpt", source.name,
                             source.category, None, source.url)
    identity = article_hash(saved.title, saved.link)
    candidate = Candidate(identity, saved, (NOW + timedelta(minutes=minute)).isoformat(), source.priority)
    candidate.status = status
    progress.candidates[identity] = candidate
    return candidate


def test_preference_leaves_retry_trial_and_protected_places_unchanged() -> None:
    config = fixture_config()
    ordinary = [SourceConfig(f"s{index}", f"https://s{index}.example/feed", "news", True, recency_hours=168)
                for index in range(3)]
    trial = SourceConfig("trial", "https://trial.example/feed", "news", True, trial=True, recency_hours=168)
    config.sources = [*ordinary, trial]
    config.review.max_evidence_articles = 6
    config.review.max_technical_retry_articles = 1
    config.adaptive.trial_slots = 1
    progress = CandidateProgress()
    unseen = [_candidate(progress, ordinary[index % 3], f"Unseen {index}", index, "not_presented")
              for index in range(12)]
    retry = _candidate(progress, ordinary[0], "Retry", 100, "technical_pending")
    trial_item = _candidate(progress, trial, "Trial item", 200, "not_presented")
    bindings = frozenset({(trial.name, trial.url, trial.category)})
    baseline = plan_packet(deepcopy(progress), config, NOW, trial_sources=bindings)
    assert baseline is not None
    preferred = frozenset({unseen[-1].identity, unseen[-2].identity})
    packet = plan_packet(deepcopy(progress), config, NOW, trial_sources=bindings, preferred=preferred)
    assert packet is not None
    ids = _ids(packet)
    assert len(ids) == len(_ids(baseline)) == 6
    assert packet.articles[0] == baseline.articles[0] == unseen[0].article
    assert retry.identity in ids and retry.identity in _ids(baseline)
    assert trial_item.identity in ids and trial_item.identity in _ids(baseline)
    assert preferred <= set(ids)
    assert not preferred & set(_ids(baseline))


# Request shape --------------------------------------------------------------------------------------------------


def test_weighted_size_counts_non_ascii_double() -> None:
    assert weighted_size("abc") == 3
    assert weighted_size("абв") == 6
    assert weighted_size("a😀") == 3


def _cyrillic_candidates(count: int) -> list[Candidate]:
    source = SourceConfig("Лента", "https://lenta.example/feed", "мир", True)
    progress = CandidateProgress()
    title = "Центральный банк объявил о существенном изменении ключевой ставки и правил кредитования номер"
    return [_candidate(progress, source, f"{title} {index}", index, "not_presented") for index in range(count)]


def test_long_cyrillic_titles_are_trimmed_from_the_tail_to_the_weighted_budget() -> None:
    config = fixture_config()
    config.review.editorial_context = "Экономика, банки и технологии"
    config.review.shortlist = ShortlistConfig(enabled=True, max_items=150)
    candidates = _cyrillic_candidates(150)
    messages, offered = build_shortlist_messages(candidates, config)
    size = sum(weighted_size(message["content"]) for message in messages)
    assert size <= 13000
    assert 20 < len(offered) < 150
    assert offered == candidates[: len(offered)]
    lines = messages[1]["content"].split("Items:\n", 1)[1].splitlines()
    assert [json.loads(line)["n"] for line in lines] == list(range(1, len(offered) + 1))
    assert json.loads(lines[0]) == {"n": 1, "t": candidates[0].article.title, "s": "Лента"}
    following = json.dumps({"n": len(offered) + 1, "t": candidates[len(offered)].article.title, "s": "Лента"},
                           ensure_ascii=False)
    assert size + 1 + weighted_size(following) > 13000
    assert "Экономика, банки и технологии" in messages[1]["content"]
    assert "relevance priorities" in messages[0]["content"]
    # Plain character length would have admitted more items.
    assert sum(len(message["content"]) for message in messages) < size


def test_offer_is_capped_by_max_items_and_respects_a_smaller_budget() -> None:
    config = fixture_config()
    config.review.shortlist = ShortlistConfig(enabled=True, max_items=20, payload_budget_chars=13000)
    _, offered = build_shortlist_messages(_cyrillic_candidates(60), config)
    assert len(offered) == 20
    config.review.shortlist = ShortlistConfig(enabled=True, payload_budget_chars=2000)
    messages, offered = build_shortlist_messages(_cyrillic_candidates(60), config)
    assert sum(weighted_size(message["content"]) for message in messages) <= 2000
    assert 0 < len(offered) < 20
    assert "Reader priorities" not in messages[1]["content"]


@pytest.mark.parametrize(
    "text,finish",
    [
        ("not json", "stop"),
        ('{"picks": "1,2"}', "stop"),
        ('{"choices": [1]}', "stop"),
        ("[1, 2]", "stop"),
        ('{"picks": [1, 99]}', "stop"),
        ('{"picks": [0]}', "stop"),
        ('{"picks": [1, "2"]}', "stop"),
        ('{"picks": [true]}', "stop"),
        ('{"picks": [1]}', "length"),
    ],
)
def test_foreign_shapes_and_numbers_reject_the_whole_answer(text: str, finish: str) -> None:
    with pytest.raises(ValueError):
        parse_picks(text, 10, finish)


def test_picks_are_deduplicated_and_capped() -> None:
    assert parse_picks('```json\n{"picks": [3, 1, 3]}\n```', 5) == [3, 1]
    many = json.dumps({"picks": list(range(1, 41))})
    assert parse_picks(many, 40, "STOP") == list(range(1, SHORTLIST_MAX_PICKS + 1))


# Execution ------------------------------------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _no_managed_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PREPARATION_DEADLINE", raising=False)


@pytest.mark.asyncio
async def test_successful_shortlist_prefers_picked_identities() -> None:
    config, progress = _spread_progress()
    offered = shortlist_order(progress, NOW)
    picks = [len(offered), len(offered) - 1]
    provider = _Provider([json.dumps({"picks": picks})])
    result = await _with_provider(provider, run_shortlist(progress, config, execution=ModelExecution(), now=NOW))
    assert result.outcome == "ok"
    assert result.preferred == frozenset({offered[-1].identity, offered[-2].identity})
    assert (result.provider, result.model) == (config.review.primary.provider, config.review.primary.model)
    assert result.usage == {"prompt_tokens": 900, "completion_tokens": 40}
    assert result.offered == len(offered) and 0 < result.payload_chars <= 13000
    (model, call), = provider.calls
    assert model == config.review.primary.model
    expected = 2048 if config.review.primary.provider == "gemini" else 512
    assert call["max_output_tokens"] == expected and call["request_timeout_seconds"] == 25.0
    assert all(item.status == "not_presented" for item in progress.candidates.values())
    packet = plan_packet(progress, config, NOW, preferred=result.preferred)
    assert packet is not None and result.preferred <= set(_ids(packet))


@pytest.mark.asyncio
async def test_groq_fallback_uses_review_output_controls_and_records_route() -> None:
    config, progress = _spread_progress()
    provider = _Provider([_status_error(503), '{"picks": [2]}'])
    result = await _with_provider(provider, run_shortlist(progress, config, execution=ModelExecution(), now=NOW))
    assert [model for model, _ in provider.calls] == [config.review.primary.model, config.review.secondary.model]
    assert result.outcome == "ok" and result.model == config.review.secondary.model
    controls = provider.calls[1][1]
    assert controls["reasoning_effort"] == "low"
    assert controls["response_format"]["json_schema"]["strict"] is True
    assert "reasoning_effort" not in provider.calls[0][1]


FAILURES: dict[str, list[Any]] = {
    "timeout": [httpx.ReadTimeout("slow"), httpx.ReadTimeout("slow")],
    "503_then_413": [_status_error(503), _status_error(413)],
    "bad_json": ["picks: 1, 2", "{not json"],
    "foreign_numbers": ['{"picks": [999]}', '{"picks": [1, -3]}'],
    "out_of_range": ['{"picks": [0]}', '{"picks": [10000]}'],
}


@pytest.mark.asyncio
@pytest.mark.parametrize("case", sorted(FAILURES))
async def test_failures_yield_empty_shortlist_and_todays_packet(case: str) -> None:
    config, progress = _spread_progress()
    baseline = plan_packet(deepcopy(progress), config, NOW)
    provider = _Provider(FAILURES[case])
    result = await _with_provider(provider, run_shortlist(progress, config, execution=ModelExecution(), now=NOW))
    assert result.outcome == "failed" and result.preferred == frozenset() and result.provider is None
    assert len(provider.calls) == 2 and not provider.outcomes
    packet = plan_packet(progress, config, NOW, preferred=result.preferred)
    assert baseline is not None and packet is not None and asdict(packet) == asdict(baseline)


@pytest.mark.asyncio
async def test_flag_off_and_small_pools_make_no_request() -> None:
    config, progress = _spread_progress()
    config.review.shortlist = ShortlistConfig()
    provider = _Provider([])
    assert (await _with_provider(provider, run_shortlist(progress, config, execution=ModelExecution()))
            == ShortlistResult("disabled"))
    config, progress = _spread_progress(per_category=3)
    result = await _with_provider(provider, run_shortlist(progress, config, execution=ModelExecution(), now=NOW))
    assert result.outcome == "not_needed" and result.offered == 18
    assert provider.calls == []


@pytest.mark.asyncio
async def test_unexpected_errors_never_reach_preparation(monkeypatch: pytest.MonkeyPatch) -> None:
    config, progress = _spread_progress()
    monkeypatch.setenv("PREPARATION_DEADLINE", "soon")
    result = await run_shortlist(progress, config, execution=ModelExecution(), now=NOW)
    assert result == ShortlistResult("failed")


@pytest.mark.asyncio
async def test_closed_deadline_gate_makes_no_request(monkeypatch: pytest.MonkeyPatch) -> None:
    config, progress = _spread_progress()
    monkeypatch.setenv("PREPARATION_DEADLINE", str(int(time.time() + 200)))
    provider = _Provider([])
    result = await _with_provider(provider, run_shortlist(progress, config, execution=ModelExecution(), now=NOW))
    assert result.outcome == "gate_closed_deadline" and result.preferred == frozenset()
    assert provider.calls == []


@pytest.mark.asyncio
async def test_gate_reserves_translation_spacing_and_request_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    config = fixture_config()
    execution = ModelExecution()
    monkeypatch.setenv("PREPARATION_DEADLINE", "10000")
    assert shortlist_gate(config, execution, now=10000 - 229) == (0, "deadline")
    assert shortlist_gate(config, execution, now=10000 - 230) == (1, "open")
    assert shortlist_gate(config, execution, now=10000 - 314) == (1, "open")
    assert shortlist_gate(config, execution, now=10000 - 315) == (2, "open")
    config.translation = replace(config.translation, enabled=True, timeout_seconds=90.0)
    assert shortlist_gate(config, execution, now=10000 - 319) == (0, "deadline")
    assert shortlist_gate(config, execution, now=10000 - 405) == (2, "open")
    monkeypatch.delenv("PREPARATION_DEADLINE")
    set_request_limit(config, execution, 6)
    assert shortlist_gate(config, execution) == (2, "open")
    set_request_limit(config, execution, 5)
    assert shortlist_gate(config, execution) == (1, "open")
    set_request_limit(config, execution, 4)
    assert shortlist_gate(config, execution) == (0, "request_budget")


@pytest.mark.asyncio
async def test_single_attempt_gate_skips_the_secondary(monkeypatch: pytest.MonkeyPatch) -> None:
    config, progress = _spread_progress()
    monkeypatch.setenv("PREPARATION_DEADLINE", str(int(time.time() + 260)))
    provider = _Provider([_status_error(503)])
    execution = ModelExecution()
    result = await _with_provider(provider, run_shortlist(progress, config, execution=execution, now=NOW))
    assert result.outcome == "failed"
    assert [model for model, _ in provider.calls] == [config.review.primary.model]
    assert execution.request_state(config.llm).route_not_before == {}


# Shared review run ----------------------------------------------------------------------------------------------


class _Clock:
    def __init__(self, now: float) -> None:
        self.now = now
        self.slept: list[float] = []

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


@pytest.mark.asyncio
@pytest.mark.parametrize("groq", ["ok", "503"])
async def test_outage_day_request_count_stays_bounded(groq: str, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = _Clock(1000.0)
    monkeypatch.setattr(shortlist_module, "_monotonic", clock.monotonic)
    monkeypatch.setattr(review_module, "_monotonic", clock.monotonic)
    monkeypatch.setattr(review_module, "_sleep", clock.sleep)
    config, progress = _spread_progress()
    execution = ModelExecution()
    shortlist_outcome: Any = '{"picks": [1]}' if groq == "ok" else _status_error(503)
    provider = _Provider([_status_error(503), shortlist_outcome, _status_error(503), _status_error(503), "review"])

    async def day() -> Any:
        result = await run_shortlist(progress, config, execution=execution, now=NOW)
        return result, await run_primary_review(fixture_articles(), config, execution=execution)

    result, review = await _with_provider(provider, day())
    gemini, secondary = config.review.primary.model, config.review.secondary.model
    assert [model for model, _ in provider.calls] == [gemini, secondary, gemini, gemini, secondary]
    assert result.outcome == ("ok" if groq == "ok" else "failed")
    assert [item.status for item in review.report.reviews] == ["unavailable", "ok"]
    # Translation adds at most translation.max_calls (default 1): 5 + 1 = 6 model requests in all.
    assert len(provider.calls) + config.translation.max_calls <= 6
    assert execution.request_state(config.llm).requests_attempted == 5
    assert clock.slept == [60.0]


@pytest.mark.asyncio
async def test_review_fallback_waits_only_the_remaining_spacing(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = _Clock(500.0)
    monkeypatch.setattr(shortlist_module, "_monotonic", clock.monotonic)
    monkeypatch.setattr(review_module, "_monotonic", clock.monotonic)
    monkeypatch.setattr(review_module, "_sleep", clock.sleep)
    config, progress = _spread_progress()
    execution = ModelExecution()
    route = (config.review.secondary.provider, config.review.secondary.model)
    provider = _Provider([_status_error(503), '{"picks": [1]}'])
    result = await _with_provider(provider, run_shortlist(progress, config, execution=execution, now=NOW))
    assert result.model == config.review.secondary.model
    assert execution.request_state(config.llm).route_not_before == {route: 560.0}
    clock.now = 535.0  # The review primary took 35 seconds.
    await review_module._await_route_spacing(execution, config, config.review.secondary)
    assert clock.slept == [25.0] and clock.now == 560.0
    await review_module._await_route_spacing(execution, config, config.review.secondary)
    await review_module._await_route_spacing(execution, config, config.review.primary)
    assert clock.slept == [25.0]


@pytest.mark.asyncio
async def test_primary_served_shortlist_leaves_review_fallback_unspaced(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = _Clock(10.0)
    monkeypatch.setattr(shortlist_module, "_monotonic", clock.monotonic)
    monkeypatch.setattr(review_module, "_monotonic", clock.monotonic)
    monkeypatch.setattr(review_module, "_sleep", clock.sleep)
    config, progress = _spread_progress()
    execution = ModelExecution()
    provider = _Provider(['{"picks": [1]}', _status_error(400), "review"])

    async def day() -> Any:
        await run_shortlist(progress, config, execution=execution, now=NOW)
        return await run_primary_review(fixture_articles(), config, execution=execution)

    review = await _with_provider(provider, day())
    assert [item.status for item in review.report.reviews] == ["unavailable", "ok"]
    assert clock.slept == []


# Preparation wiring ---------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_preparation_plans_with_shortlist_and_logs_it(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    from digest.application.preparation import CandidatePool, CandidateWork, _candidate_inputs, _shortlisted_inputs
    from digest.radar.collector import CollectionInventory

    now = datetime.now(UTC)
    config, articles = _spread(CATEGORIES, per_category=6, published=now)
    config.review.shortlist = ShortlistConfig(enabled=True)
    progress = merge_candidates(CandidateProgress(), articles, config, {}, now=now)
    pool = CandidatePool(progress, CollectionInventory(), {})
    order = shortlist_order(progress, now)
    pick = len(order)
    provider = _Provider([json.dumps({"picks": [pick]})])
    with caplog.at_level(logging.INFO, logger="digest.application.preparation"):
        merged, preferred = await _with_provider(
            provider, _shortlisted_inputs(pool, config, config, {}, str(tmp_path), ModelExecution())
        )
    assert merged is not None and merged.report is None
    assert preferred == frozenset({order[-1].identity})
    line = next(record.getMessage() for record in caplog.records if "Title shortlist" in record.getMessage())
    assert f"ok; {len(order)} offered, 1 picked" in line and "gemini/" in line
    work, _ = _candidate_inputs(pool, config, config, {}, str(tmp_path), False, merged=merged, preferred=preferred)
    assert isinstance(work, CandidateWork) and order[-1].identity in _ids(work.packet)


@pytest.mark.asyncio
async def test_preparation_without_flag_or_with_recoverable_report_skips_shortlist(tmp_path: Path) -> None:
    from digest.application.preparation import CandidatePool, MergedCandidates, _shortlisted_inputs
    from digest.radar.collector import CollectionInventory

    config, progress = _spread_progress()
    pool = CandidatePool(progress, CollectionInventory(), {})
    config.review.shortlist = ShortlistConfig()
    with patch("digest.application.shortlist.run_shortlist", side_effect=AssertionError("no shortlist")):
        assert await _shortlisted_inputs(pool, config, config, {}, str(tmp_path), ModelExecution()) == (
            None, frozenset())
        config.review.shortlist = ShortlistConfig(enabled=True)
        recovered = MergedCandidates(object(), set())  # type: ignore[arg-type]
        with patch("digest.application.preparation.merge_candidate_inputs", return_value=recovered):
            assert await _shortlisted_inputs(pool, config, config, {}, str(tmp_path), ModelExecution()) == (
                recovered, frozenset())


# Configuration --------------------------------------------------------------------------------------------------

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


def test_shortlist_config_defaults_off(tmp_path: Path) -> None:
    assert _load(tmp_path, "").review.shortlist == ShortlistConfig(False, 100, 13000)
    assert _load(tmp_path, "review: {shortlist: {}}\n").review.shortlist == ShortlistConfig()
    loaded = _load(tmp_path, "review:\n  shortlist: {enabled: true, max_items: 150, payload_budget_chars: 9000}\n")
    assert loaded.review.shortlist == ShortlistConfig(True, 150, 9000)


@pytest.mark.parametrize(
    "value",
    [
        "[]",
        "{enabled: yes-please}",
        '{enabled: "true"}',
        "{max_items: 19}",
        "{max_items: 151}",
        "{max_items: 50.0}",
        "{max_items: true}",
        "{payload_budget_chars: 13001}",
        "{payload_budget_chars: 1999}",
        "{max_titles: 50}",
    ],
)
def test_shortlist_config_rejects_invalid_or_unknown_settings(tmp_path: Path, value: str) -> None:
    with pytest.raises(ValueError, match="review.shortlist"):
        _load(tmp_path, f"review:\n  shortlist: {value}\n")


# Route after a primary outage (#334) -----------------------------------------------------------------------------


def _archive_review(directory: Path, day: str, config: Config, primary_status: str) -> None:
    review = {
        "reviews": [
            {"slot": "primary", "provider": config.review.primary.provider, "model": config.review.primary.model,
             "status": primary_status},
            {"slot": "secondary", "provider": config.review.secondary.provider,
             "model": config.review.secondary.model, "status": "ok"},
        ]
    }
    (directory / f"{day}.review.json").write_text(json.dumps(review), encoding="utf-8")


def _with_archive(config: Config, directory: Path) -> Config:
    config.obsidian = replace(config.obsidian, output_dir=str(directory))
    return config


def test_primary_outage_is_read_from_the_newest_earlier_archive(tmp_path: Path) -> None:
    config = _with_archive(fixture_config(), tmp_path)
    today = NOW.date().isoformat()
    yesterday = (NOW - timedelta(days=1)).date().isoformat()
    older = (NOW - timedelta(days=2)).date().isoformat()
    assert not shortlist_module.primary_failed_last_edition(config, today)
    _archive_review(tmp_path, older, config, "ok")
    _archive_review(tmp_path, yesterday, config, "unavailable")
    assert shortlist_module.primary_failed_last_edition(config, today)
    # Today's own report and later ones are never the signal.
    _archive_review(tmp_path, today, config, "ok")
    assert shortlist_module.primary_failed_last_edition(config, today)
    _archive_review(tmp_path, yesterday, config, "invalid")
    assert not shortlist_module.primary_failed_last_edition(config, today)
    (tmp_path / f"{yesterday}.review.json").write_text("{not json", encoding="utf-8")
    assert not shortlist_module.primary_failed_last_edition(config, today)


def test_outage_of_another_primary_model_is_no_signal(tmp_path: Path) -> None:
    config = _with_archive(fixture_config(), tmp_path)
    yesterday = (NOW - timedelta(days=1)).date().isoformat()
    other = replace(config, review=replace(config.review, primary=replace(config.review.primary, model="older")))
    _archive_review(tmp_path, yesterday, other, "unavailable")
    assert not shortlist_module.primary_failed_last_edition(config, NOW.date().isoformat())


@pytest.mark.asyncio
async def test_secondary_first_gate_needs_spacing_but_not_the_primary_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    config = fixture_config()
    execution = ModelExecution()
    monkeypatch.setenv("PREPARATION_DEADLINE", "10000")
    assert shortlist_gate(config, execution, now=10000 - 289, secondary_first=True) == (0, "deadline")
    assert shortlist_gate(config, execution, now=10000 - 290, secondary_first=True) == (1, "open")
    assert shortlist_gate(config, execution, now=10000 - 400, secondary_first=True) == (1, "open")


@pytest.mark.asyncio
async def test_after_a_primary_outage_the_shortlist_goes_straight_to_the_secondary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    config, progress = _spread_progress()
    _with_archive(config, tmp_path)
    _archive_review(tmp_path, (NOW - timedelta(days=1)).date().isoformat(), config, "unavailable")
    # The Dec 25 case: about 300 s of slack, too little for primary timeout plus a secondary attempt.
    monkeypatch.setenv("PREPARATION_DEADLINE", str(int(time.time() + 300)))
    offered = shortlist_order(progress, NOW)
    provider = _Provider([json.dumps({"picks": [len(offered)]})])
    execution = ModelExecution()
    result = await _with_provider(provider, run_shortlist(progress, config, execution=execution, now=NOW))
    assert result.outcome == "ok"
    assert (result.provider, result.model) == (config.review.secondary.provider, config.review.secondary.model)
    assert [model for model, _ in provider.calls] == [config.review.secondary.model]
    route = (config.review.secondary.provider, config.review.secondary.model)
    assert route in execution.request_state(config.llm).route_not_before


@pytest.mark.asyncio
async def test_without_an_outage_signal_the_dec_25_slack_still_tries_only_the_primary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    config, progress = _spread_progress()
    _with_archive(config, tmp_path)
    _archive_review(tmp_path, (NOW - timedelta(days=1)).date().isoformat(), config, "ok")
    monkeypatch.setenv("PREPARATION_DEADLINE", str(int(time.time() + 300)))
    provider = _Provider([_status_error(503)])
    result = await _with_provider(provider, run_shortlist(progress, config, execution=ModelExecution(), now=NOW))
    assert result.outcome == "failed"
    assert [model for model, _ in provider.calls] == [config.review.primary.model]


def _groq_primary(config: Config) -> Config:
    review = config.review
    config.review = replace(review, primary=review.secondary, secondary=review.primary)
    return config


@pytest.mark.asyncio
async def test_groq_primary_gate_reserves_spacing_for_the_single_attempt(monkeypatch: pytest.MonkeyPatch) -> None:
    config = _groq_primary(fixture_config())
    assert config.review.primary.provider == "groq"
    execution = ModelExecution()
    monkeypatch.setenv("PREPARATION_DEADLINE", "10000")
    assert shortlist_gate(config, execution, now=10000 - 289) == (0, "deadline")
    assert shortlist_gate(config, execution, now=10000 - 290) == (1, "open")
    assert shortlist_gate(config, execution, now=10000 - 315) == (2, "open")


@pytest.mark.asyncio
async def test_groq_primary_review_waits_after_a_groq_shortlist(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = _Clock(100.0)
    monkeypatch.setattr(shortlist_module, "_monotonic", clock.monotonic)
    monkeypatch.setattr(review_module, "_monotonic", clock.monotonic)
    monkeypatch.setattr(review_module, "_sleep", clock.sleep)
    config, progress = _spread_progress()
    _groq_primary(config)
    execution = ModelExecution()
    provider = _Provider(['{"picks": [1]}', "review"])

    async def day() -> Any:
        result = await run_shortlist(progress, config, execution=execution, now=NOW)
        clock.now += 20.0  # Planning between the shortlist and the review.
        return result, await run_primary_review(fixture_articles(), config, execution=execution)

    result, review = await _with_provider(provider, day())
    groq = config.review.primary.model
    assert result.model == groq and [model for model, _ in provider.calls] == [groq, groq]
    assert [item.status for item in review.report.reviews][0] == "ok"
    assert clock.slept == [40.0]


@pytest.mark.asyncio
async def test_gemini_primary_review_still_starts_without_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = _Clock(100.0)
    monkeypatch.setattr(shortlist_module, "_monotonic", clock.monotonic)
    monkeypatch.setattr(review_module, "_monotonic", clock.monotonic)
    monkeypatch.setattr(review_module, "_sleep", clock.sleep)
    config, progress = _spread_progress()
    assert config.review.primary.provider not in shortlist_module.SPACED_PROVIDERS
    execution = ModelExecution()
    provider = _Provider(['{"picks": [1]}', "review"])

    async def day() -> Any:
        await run_shortlist(progress, config, execution=execution, now=NOW)
        return await run_primary_review(fixture_articles(), config, execution=execution)

    await _with_provider(provider, day())
    assert clock.slept == [] and execution.request_state(config.llm).route_not_before == {}
