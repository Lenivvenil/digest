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


def _exposure(published: frozenset[str] | None) -> ReviewExposure:
    return ReviewExposure(window=(), items={}, published=published, reviewed_dates=frozenset(),
                          unanswered_dates=frozenset())


def test_choose_opening_reads_exposure_and_promotes(monkeypatch: pytest.MonkeyPatch) -> None:
    result, ids = _result(SPEC)
    exposure = _exposure(frozenset())
    monkeypatch.setattr(ReviewExposure, "category_counts", lambda self: COUNTS)
    monkeypatch.setattr("digest.application.review_exposure.load_review_exposure", lambda *_a, **_k: exposure)
    decision = choose_opening(result, 3, "cache", now=NOW)
    assert decision == OpeningDecision("filled", ids[3], "History", "Engineering")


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
        log_opening(OpeningDecision("no_overflow"))
    lines = [record.getMessage() for record in caplog.records]
    assert lines == ["Opening place: filled; History replaces Engineering",
                     "Opening place: held; World already on the main cards", "Opening place: no_overflow"]
