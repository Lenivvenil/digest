"""One opening place for the category the reader saw least, from the review's own selections (#333)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest

from digest.application import opening as opening_module
from digest.application.opening import choose_opening, log_opening
from digest.domain.catalog.articles import Article, article_hash
from digest.domain.editorial.exposure import ReviewExposure
from digest.domain.editorial.opening import OpeningDecision, decide_opening
from digest.presentation.review import primary_cards

NOW = datetime(2026, 12, 28, 2, tzinfo=UTC)
COUNTS = {
    "AI": (30, 14),
    "Engineering": (24, 9),
    "World": (8, 1),
    "Culture": (9, 0),
    "History": (10, 0),
}


def test_overflow_from_the_least_published_category_fills_the_place() -> None:
    selections = [("a1", "AI"), ("a2", "AI"), ("e1", "Engineering"), ("h1", "History")]
    assert decide_opening(selections, COUNTS, 3) == OpeningDecision("filled", "h1", "History", "Engineering")


def test_ties_on_published_go_to_the_category_shown_more_often() -> None:
    selections = [("a1", "AI"), ("c1", "Culture"), ("h1", "History")]
    assert decide_opening(selections, COUNTS, 1).promote == "h1"  # History shown 10 times, Culture 9.
    first = [("a1", "AI"), ("h1", "History"), ("h2", "History")]
    assert decide_opening(first, COUNTS, 1).promote == "h1"  # The review's order decides within a category.


def test_place_is_held_when_a_main_card_is_already_as_rare() -> None:
    selections = [("a1", "AI"), ("c1", "Culture"), ("h1", "History")]
    assert decide_opening(selections, COUNTS, 2) == OpeningDecision("held", category="Culture")
    selections = [("w1", "World"), ("a1", "AI"), ("e1", "Engineering")]
    assert decide_opening(selections, COUNTS, 2) == OpeningDecision("held", category="World")


@pytest.mark.parametrize("selections", [[], [("a1", "AI")], [("a1", "AI"), ("h1", "History")]])
def test_no_overflow_changes_nothing(selections: list[tuple[str, str]]) -> None:
    assert decide_opening(selections, COUNTS, 2) == OpeningDecision("no_overflow")


def test_unknown_published_counts_change_nothing() -> None:
    selections = [("a1", "AI"), ("h1", "History")]
    assert decide_opening(selections, None, 1).outcome == "counts_unknown"
    assert decide_opening(selections, {"AI": (3, None)}, 1).outcome == "counts_unknown"


def test_a_category_never_shown_counts_as_unpublished() -> None:
    selections = [("a1", "AI"), ("n1", "New")]
    assert decide_opening(selections, COUNTS, 1).promote == "n1"


# Publication order -------------------------------------------------------------------------------------------


def _articles(spec: list[tuple[str, str]]) -> dict[str, list[Article]]:
    grouped: dict[str, list[Article]] = {}
    for title, category in spec:
        grouped.setdefault(category, []).append(
            Article(title, f"https://example.com/{title}", f"Evidence {title}", "Source", category, NOW))
    return grouped


def _result(spec: list[tuple[str, str]], outcome: str = "selected") -> Any:
    ids = [article_hash(title, f"https://example.com/{title}") for title, _ in spec]
    return SimpleNamespace(
        outcome=outcome,
        selections=tuple(SimpleNamespace(evidence_id=identity, reason=f"Reason {title}")
                         for identity, (title, _) in zip(ids, spec, strict=True)),
        chosen=SimpleNamespace(review=SimpleNamespace(provider="groq", model="m")),
        report=SimpleNamespace(status="complete", evidence=SimpleNamespace(items=tuple(
            SimpleNamespace(evidence_id=identity, category=category)
            for identity, (_, category) in zip(ids, spec, strict=True)))),
    ), ids


SPEC = [("a1", "AI"), ("a2", "AI"), ("e1", "Engineering"), ("h1", "History"), ("c1", "Culture")]


def test_promote_takes_only_the_last_place_within_capacity() -> None:
    result, ids = _result(SPEC)
    articles = _articles(SPEC)
    baseline = primary_cards(result, articles, "en", max_cards=3)
    promoted = primary_cards(result, articles, "en", max_cards=3, promote=ids[3])
    assert [card.title for card in baseline] == ["a1", "a2", "e1"]
    assert [card.title for card in promoted] == ["a1", "a2", "h1"]


@pytest.mark.parametrize("promote", [None, "0" * 32, "inside"])
def test_promote_inside_capacity_unknown_or_absent_changes_nothing(promote: str | None) -> None:
    result, ids = _result(SPEC)
    articles = _articles(SPEC)
    target = ids[1] if promote == "inside" else promote
    assert primary_cards(result, articles, "en", max_cards=3, promote=target) == primary_cards(
        result, articles, "en", max_cards=3)


def test_promote_respects_an_excluded_closing_card() -> None:
    result, ids = _result(SPEC)
    articles = _articles(SPEC)
    cards = primary_cards(result, articles, "en", max_cards=3, exclude_ids=frozenset({ids[3]}), promote=ids[3])
    assert [card.title for card in cards] == ["a1", "a2", "e1"]


# Application ---------------------------------------------------------------------------------------------------


def _exposure(published: frozenset[str] | None, unreadable: int = 0) -> ReviewExposure:
    return ReviewExposure(window=(), items={}, published=published, reviewed_dates=frozenset(),
                          unanswered_dates=frozenset(), unreadable_packets=unreadable)


def test_choose_opening_reads_exposure_and_promotes(monkeypatch: pytest.MonkeyPatch) -> None:
    result, ids = _result(SPEC)
    exposure = _exposure(frozenset())
    monkeypatch.setattr(ReviewExposure, "category_counts", lambda self: COUNTS)
    seen: list[datetime] = []

    def load(_cache: Any, *, now: datetime) -> ReviewExposure:
        seen.append(now)
        return exposure

    monkeypatch.setattr("digest.application.review_exposure.load_review_exposure", load)
    decision = choose_opening(result, 3, "cache", now=NOW)
    assert decision == OpeningDecision("filled", ids[3], "History", "Engineering")
    # The window ends yesterday, so today's own packet does not count as shown.
    assert seen == [datetime(2026, 12, 27, 2, tzinfo=UTC)]


def test_a_closer_taken_from_the_main_cards_is_decided_again(monkeypatch: pytest.MonkeyPatch) -> None:
    result, ids = _result(SPEC)
    monkeypatch.setattr(ReviewExposure, "category_counts", lambda self: COUNTS)
    monkeypatch.setattr("digest.application.review_exposure.load_review_exposure",
                        lambda *_a, **_k: _exposure(frozenset()))
    # Without the closer, History beats Engineering; once a2 leaves, History is a main card already.
    assert choose_opening(result, 3, "cache", now=NOW).promote == ids[3]
    after = choose_opening(result, 3, "cache", now=NOW, exclude_ids=frozenset({ids[1]}))
    assert after == OpeningDecision("held", category="History")


def test_preparation_closing_reuses_the_opening_over_the_remaining_cards(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    from digest.application.preparation import _preparation_closing

    result, ids = _result(SPEC)
    articles = _articles(SPEC)
    occurrence = SimpleNamespace(source="Source", source_url="https://example.com/feed", category="AI")
    closing = SimpleNamespace(provenance=SimpleNamespace(evidence_id=ids[1], occurrence=occurrence))
    config = SimpleNamespace(
        closing=SimpleNamespace(enabled=True, approved_sources=[SimpleNamespace(
            name="Source", url="https://example.com/feed", category="AI")]),
        sources=[], radar=SimpleNamespace(language="en"), review=SimpleNamespace(max_selections=3),
    )
    monkeypatch.setattr("digest.closing.load_closing", lambda *_a: closing)
    monkeypatch.setattr("digest.application.review_request.eligible_ids", lambda *_a: {ids[1]})
    calls: list[frozenset[str]] = []

    def opening(_result: Any, capacity: int, _cache: Any, *, exclude_ids: frozenset[str] = frozenset()) -> Any:
        calls.append(exclude_ids)
        return OpeningDecision("filled", ids[4], "Culture", "History")

    monkeypatch.setattr(opening_module, "choose_opening", opening)
    cards, decision = _preparation_closing([], result, articles, config, str(tmp_path))  # type: ignore[arg-type]
    assert decision is closing and calls == [frozenset({ids[1]})]
    assert [card.title for card in cards] == ["a1", "e1", "c1"]
    from digest.adapters.storage.opening_log import load_opening_log

    assert list(load_opening_log(tmp_path).values()) == [("filled", "Culture")]


def test_partly_unreadable_history_changes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    result, _ = _result(SPEC)
    monkeypatch.setattr("digest.application.review_exposure.load_review_exposure",
                        lambda *_a, **_k: _exposure(frozenset(), unreadable=1))
    assert choose_opening(result, 3, "cache", now=NOW).outcome == "counts_unknown"


def test_choose_opening_without_overflow_reads_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    result, _ = _result(SPEC[:3])
    monkeypatch.setattr("digest.application.review_exposure.load_review_exposure",
                        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("no read")))
    assert choose_opening(result, 3, "cache", now=NOW).outcome == "no_overflow"
    abstained, _ = _result(SPEC, outcome="primary_abstained")
    assert choose_opening(abstained, 3, "cache", now=NOW).outcome == "no_overflow"


def test_choose_opening_with_unreadable_delivery_record_changes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    result, _ = _result(SPEC)
    monkeypatch.setattr("digest.application.review_exposure.load_review_exposure",
                        lambda *_a, **_k: _exposure(None))
    assert choose_opening(result, 3, "cache", now=NOW).outcome == "counts_unknown"


def test_choose_opening_never_raises(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    result, _ = _result(SPEC)

    def broken(*_args: Any, **_kwargs: Any) -> ReviewExposure:
        raise OSError("disk")

    monkeypatch.setattr("digest.application.review_exposure.load_review_exposure", broken)
    with caplog.at_level(logging.WARNING, logger=opening_module.__name__):
        assert choose_opening(result, 3, "cache", now=NOW).outcome == "unavailable"
    assert "Opening place unavailable: OSError" in caplog.text


def test_log_lines_name_the_categories(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger=opening_module.__name__):
        log_opening(OpeningDecision("filled", "x", "History", "Engineering"))
        log_opening(OpeningDecision("held", category="World"))
        log_opening(OpeningDecision("no_overflow"), "after closing")
    lines = [record.getMessage() for record in caplog.records]
    assert lines == ["Opening place: filled; History replaces Engineering",
                     "Opening place: held; World already on the main cards",
                     "Opening place after closing: no_overflow"]


# --- per-edition record for /bubble (#333 item 4) ---------------------------------------------


def test_record_keeps_the_final_decision_per_date_and_fourteen_dates(tmp_path: Any) -> None:
    from datetime import date, timedelta

    from digest.adapters.storage.opening_log import load_opening_log, record_opening

    start = date(2026, 12, 1)
    for offset in range(16):
        record_opening(tmp_path, start + timedelta(days=offset), "no_overflow", None)
    record_opening(tmp_path, date(2026, 12, 16), "held", "Culture")
    record_opening(tmp_path, date(2026, 12, 16), "filled", "History")
    log = load_opening_log(tmp_path)
    assert len(log) == 14 and min(log) == "2026-12-03"
    assert log["2026-12-16"] == ("filled", "History")


@pytest.mark.parametrize("text", ["{", '{"schema_version": 2, "entries": {}}',
                                  '{"schema_version": 1, "entries": {"2026-12-01": {"outcome": "won"}}}'])
def test_damaged_record_reads_as_none(tmp_path: Any, text: str) -> None:
    from digest.adapters.storage.opening_log import load_opening_log

    (tmp_path / "opening_log.json").write_text(text, encoding="utf-8")
    assert load_opening_log(tmp_path) == {}


def test_record_failure_never_raises(tmp_path: Any, caplog: pytest.LogCaptureFixture) -> None:
    from digest.application.opening import record_opening_decision

    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    record_opening_decision(OpeningDecision("held", category="Culture"), blocker / "cache")
    assert "Opening place record not saved" in caplog.text


def test_only_filled_and_held_keep_a_category(tmp_path: Any) -> None:
    from digest.adapters.storage.opening_log import load_opening_log
    from digest.application.opening import record_opening_decision

    now = datetime(2026, 12, 31, 2, tzinfo=UTC)
    record_opening_decision(OpeningDecision("no_overflow", category="Tech"), tmp_path, now=now)
    assert load_opening_log(tmp_path) == {"2026-12-31": ("no_overflow", None)}


def test_bubble_line_counts_taken_and_empty_dates() -> None:
    from datetime import date

    from digest.presentation.bubble import _opening_line

    log = {"2026-12-25": ("filled", "History"), "2026-12-26": ("held", "Culture"),
           "2026-12-27": ("no_overflow", None), "2026-12-30": ("held", "Culture"), "2026-12-18": ("filled", "Old")}
    line = _opening_line(log, date(2026, 12, 31))
    assert line.startswith("Opening place: taken 3 of 7 (filled 1, held 2); categories: Culture, History; empty: ")
    assert "2026-12-27 no overflow" in line and "2026-12-31 no record" in line and "Old" not in line


def test_bubble_report_reads_the_record_from_the_cache(tmp_path: Any) -> None:
    from digest.adapters.storage.opening_log import record_opening
    from digest.application.source_scoring import compute_bubble_report
    from digest.domain.catalog.sources import SourceStateStore
    from digest.domain.feedback.values import FeedbackStore

    record_opening(tmp_path, datetime.now(UTC).date(), "filled", "History")
    text = compute_bubble_report(FeedbackStore(), {}, SourceStateStore(), cache_dir=str(tmp_path))
    assert "Opening place: taken 1 of 7 (filled 1, held 0); categories: History" in text
