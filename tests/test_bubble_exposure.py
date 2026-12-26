"""Seen-by-review versus published counts in the /bubble report; synthetic data only."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Literal

import pytest

from digest.adapters.storage.candidate_objects import freeze_packet, report_keys, report_planned_at
from digest.application import feedback as feedback_application
from digest.application.candidate_review import merge_candidates, plan_packet
from digest.application.review_exposure import load_review_exposure
from digest.config import SourceConfig
from digest.domain.catalog.articles import article_hash
from digest.domain.catalog.sources import DailySnapshot, SourceStateStore, SourceStats
from digest.domain.editorial.candidates import CandidatePacket, CandidateProgress
from digest.domain.editorial.exposure import ReviewExposure, ShownItem, exposure_window, packet_answered
from digest.domain.feedback.values import ArticleFeedback, FeedbackStore
from digest.presentation.bubble import compute_bubble_report
from digest.radar.collector import Article
from scripts.review_fixture import fixture_config
from tests.test_candidate_review import report_for

NOW = datetime(2026, 4, 28, 10, tzinfo=UTC)
SOURCES = {"Alpha": "Tech", "Beta": "Culture", "Gamma": "Science", "Delta": "Tech"}
Status = Literal["ok", "partial", "abstained", "invalid", "unavailable"]


def _article(source: str, key: str, when: datetime) -> Article:
    return Article(f"Story {key}", f"https://{source.lower()}.example/{key}", "Evidence excerpt", source,
                   SOURCES[source], when)


def _freeze(cache: Path, day: date, items: list[tuple[str, str]], status: Status = "ok") -> CandidatePacket:
    config = fixture_config()
    config.sources = [SourceConfig(name, f"https://{name.lower()}.example/feed", cat, True)
                      for name, cat in SOURCES.items()]
    when = datetime(day.year, day.month, day.day, 6, tzinfo=UTC)
    articles: dict[str, list[Article]] = {}
    for source, key in items:
        articles.setdefault(SOURCES[source], []).append(_article(source, key, when))
    progress = merge_candidates(CandidateProgress(), articles, config, {}, now=when)
    packet = plan_packet(progress, config, when)
    assert packet is not None and len(packet.evidence.items) == len(items)
    packet.report = report_for(packet, config, status=status)
    freeze_packet(packet, {}, cache)
    return packet


def _id(source: str, key: str) -> str:
    article = _article(source, key, NOW)
    return article_hash(article.title, article.link)


def _three_packets(cache: Path) -> None:
    _freeze(cache, date(2026, 4, 26), [("Alpha", "t1"), ("Beta", "c1"), ("Gamma", "s1")])
    # The repeat of t1 counts once; an abstention is still a valid answer.
    _freeze(cache, date(2026, 4, 27), [("Alpha", "t1"), ("Beta", "c2"), ("Delta", "d1")], status="abstained")
    _freeze(cache, date(2026, 4, 28), [("Beta", "c3"), ("Gamma", "s2")])
    # Not shown: no model answered, or planned before the window.
    _freeze(cache, date(2026, 4, 25), [("Gamma", "x1")], status="unavailable")
    _freeze(cache, date(2026, 4, 10), [("Beta", "old")])
    delivered = {
        _id("Alpha", "t1"): "2026-04-26T06:05:00+00:00",
        _id("Gamma", "s1"): "2026-04-26T06:05:00+00:00",
        _id("Delta", "d1"): "2026-04-27T06:05:00+00:00",
        _id("Gamma", "x1"): "2026-04-25T06:05:00+00:00",
        _id("Beta", "c1"): "2026-03-01T06:05:00+00:00",  # Published before the window.
        _id("Beta", "c2"): "not-a-time",
    }
    (cache / "seen_articles.json").write_text(json.dumps(delivered), encoding="utf-8")


def _report(cache: Path, **kwargs: object) -> str:
    exposure = load_review_exposure(cache, now=NOW)
    return compute_bubble_report(FeedbackStore(), {}, SourceStateStore(), now=NOW, exposure=exposure, **kwargs)


def test_three_saved_packets_give_precomputed_counts(tmp_path: Path) -> None:
    _three_packets(tmp_path)
    exposure = load_review_exposure(tmp_path, now=NOW)
    assert exposure.category_counts() == {"Tech": (2, 2), "Culture": (3, 0), "Science": (2, 1)}
    assert exposure.source_counts() == {"Alpha": (1, 1), "Beta": (3, 0), "Gamma": (2, 1), "Delta": (1, 1)}
    assert exposure.unreadable_packets == 0
    report = _report(tmp_path)
    assert (
        "Seen by review vs published, by category (7 UTC dates):\n"
        "  Culture: seen 3, published 0\n"
        "  Science: seen 2, published 1\n"
        "  Tech: seen 2, published 2\n"
        "Reviewed packets on 3 of 7 dates; gaps: 2026-04-22 no packet, 2026-04-23 no packet, "
        "2026-04-24 no packet, 2026-04-25 no valid model answer\n"
        "Published/seen, highest: Alpha 1/1, Delta 1/1\n"
        "Published/seen, lowest: Beta 0/3, Gamma 1/2\n"
    ) in report
    # Existing source and vote sections remain.
    assert "Source-inclusion evenness" in report
    assert "Feedback (14d): 0 votes" in report


def test_corrupt_packet_is_skipped_and_counted(tmp_path: Path) -> None:
    _three_packets(tmp_path)
    reports = tmp_path / "candidate_reports"
    (reports / ("f" * 64 + ".json")).write_text("{not json", encoding="utf-8")
    (reports / "not-a-key.json").write_text("{}", encoding="utf-8")
    victim = next(key for key in report_keys(tmp_path) if report_planned_at(key, tmp_path).startswith("2026-04-28"))
    damaged = json.loads((reports / f"{victim}.json").read_text())
    damaged["summary"] = {"tampered": True}
    (reports / f"{victim}.json").write_text(json.dumps(damaged), encoding="utf-8")
    exposure = load_review_exposure(tmp_path, now=NOW)
    assert exposure.unreadable_packets == 3
    assert exposure.category_counts() == {"Tech": (2, 2), "Culture": (2, 0), "Science": (1, 1)}
    report = _report(tmp_path)
    assert "2026-04-28 no packet" in report
    assert "Unreadable saved packets skipped: 3" in report


def test_missing_reports_and_unreadable_delivery_record(tmp_path: Path) -> None:
    report = _report(tmp_path)
    assert "  No answered review packets in the window." in report
    assert "Reviewed packets on 0 of 7 dates; gaps: 2026-04-22 no packet," in report
    assert "Published/seen" not in report
    _three_packets(tmp_path)
    (tmp_path / "seen_articles.json").write_text("[]", encoding="utf-8")
    exposure = load_review_exposure(tmp_path, now=NOW)
    assert exposure.published is None
    assert exposure.category_counts()["Culture"] == (3, None)
    report = _report(tmp_path)
    assert "  Culture: seen 3\n" in report
    assert "Published counts unavailable: the delivery record is unreadable." in report
    assert "Published/seen" not in report


def _wide_exposure(zero: int, publishing: int) -> ReviewExposure:
    items: dict[str, ShownItem] = {}
    published: set[str] = set()
    for index in range(zero):
        items[f"z{index}"] = ShownItem(f"Never published category number {index:02d}", "Z")
    for index in range(publishing):
        items[f"p{index}"] = ShownItem(f"Published category number {index:02d}", "P")
        items[f"q{index}"] = ShownItem(f"Published category number {index:02d}", "P")
        published.add(f"p{index}")
        if index % 2:
            published.add(f"q{index}")
    window = exposure_window(NOW.date())
    return ReviewExposure(window, items, frozenset(published), frozenset(window), frozenset())


def test_long_report_trims_publishing_categories_and_keeps_zeros() -> None:
    exposure = _wide_exposure(zero=40, publishing=80)
    full = compute_bubble_report(FeedbackStore(), {}, SourceStateStore(), now=NOW, exposure=exposure, limit=100_000)
    assert len(full) > 4096
    report = compute_bubble_report(FeedbackStore(), {}, SourceStateStore(), now=NOW, exposure=exposure)
    assert len(report) <= 4096
    assert report.count("\n  Never published category") == 40
    assert report.endswith("number 14 | +105 more") or "number 14 | +105 more\n" in report
    kept = report.count("  Published category")
    assert 0 < kept < 80
    assert f"  {80 - kept} publishing categories omitted for length" in report
    # Half-published categories sort before fully published ones and survive trimming first.
    assert "number 00: seen 2, published 1" in report
    assert "number 01: seen 2, published 2" not in report
    assert "Feedback (14d)" in report


def test_zero_published_lines_are_never_trimmed() -> None:
    exposure = _wide_exposure(zero=5, publishing=3)
    report = compute_bubble_report(FeedbackStore(), {}, SourceStateStore(), now=NOW, exposure=exposure, limit=10)
    assert report.count("\n  Never published category") == 5
    assert "\n  Published category" not in report
    assert "  3 publishing categories omitted for length" in report


def _stats(name: str, count: int) -> SourceStats:
    return SourceStats(name=name, history=[DailySnapshot(NOW.date().isoformat(), count, count, True)])


def test_top_share_and_no_vote_lines(tmp_path: Path) -> None:
    _three_packets(tmp_path)
    exposure = load_review_exposure(tmp_path, now=NOW)
    stats = {name: _stats(name, count) for name, count in {"Alpha": 5, "Beta": 3, "Gamma": 1, "Delta": 1}.items()}
    ratings = [
        ArticleFeedback(_id("Alpha", "t1"), "Alpha", 1, (NOW - timedelta(days=1)).isoformat()),
        ArticleFeedback("unknown", "Gamma", -1, (NOW - timedelta(days=9)).isoformat()),  # Outside 7 dates.
        ArticleFeedback("unknown", "Omega", 1, "not-a-time"),
    ]
    report = compute_bubble_report(
        FeedbackStore(ratings=ratings), stats, SourceStateStore(), SOURCES, now=NOW, exposure=exposure
    )
    assert "Top 3 sources share of inclusions: 90% (9 of 10: Alpha 5, Beta 3, Delta 1)" in report
    assert (
        "Feedback (14d): 2 votes — +1 / -1\n"
        "Shown categories with no votes (7 UTC dates): Culture | Science"
    ) in report
    # A vote on an item not shown this week falls back to its source's category.
    ratings.append(ArticleFeedback("elsewhere", "Gamma", 1, NOW.replace(tzinfo=None).isoformat()))
    report = compute_bubble_report(
        FeedbackStore(ratings=ratings), {}, SourceStateStore(), SOURCES, now=NOW, exposure=exposure
    )
    assert report.endswith("Shown categories with no votes (7 UTC dates): Culture")
    ratings.append(ArticleFeedback(_id("Beta", "c3"), "Beta", -1, NOW.isoformat()))
    report = compute_bubble_report(
        FeedbackStore(ratings=ratings), {}, SourceStateStore(), SOURCES, now=NOW, exposure=exposure
    )
    assert "Shown categories with no votes (7 UTC dates): none" in report
    # Without review exposure there is no vote line; one source reads singular.
    alone = compute_bubble_report(
        FeedbackStore(), {"Alpha": _stats("Alpha", 2)}, SourceStateStore(), {"Alpha": "Tech"}, now=NOW
    )
    assert "Top 1 source share of inclusions: 100% (2 of 2: Alpha 2)" in alone
    assert "with no votes" not in alone
    assert "Seen by review" not in alone


def test_packet_without_report_is_not_shown(tmp_path: Path) -> None:
    packet = _freeze(tmp_path, date(2026, 4, 27), [("Alpha", "t9")])
    assert packet_answered(packet)
    packet.report = None
    assert not packet_answered(packet)


def test_bubble_command_reply_reads_saved_packets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _three_packets(tmp_path)

    class Clock(datetime):
        @classmethod
        def now(cls, tz: object = None) -> Clock:  # type: ignore[override]
            return cls.fromtimestamp(NOW.timestamp(), tz=UTC)

    from digest.application import source_scoring

    monkeypatch.setattr(source_scoring, "datetime", Clock)
    reply = feedback_application._command_reply("/bubble", FeedbackStore(), str(tmp_path))
    assert "  Culture: seen 3, published 0" in reply
    assert len(reply) <= feedback_application.TELEGRAM_TEXT_LIMIT
