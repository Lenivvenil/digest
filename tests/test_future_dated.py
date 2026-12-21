"""Feed dates later than the checking instant are event times, not publication times (#303)."""

from __future__ import annotations

import logging
from datetime import timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from digest.adapters.storage.candidate_progress import load_candidate_progress
from digest.application.candidate_lifecycle import checkpoint_candidates
from digest.application.candidate_review import merge_candidates, plan_packet
from digest.domain.catalog.articles import FUTURE_PUBLICATION_TOLERANCE, is_future_dated
from digest.domain.catalog.sources import SourceConfig
from digest.domain.editorial import candidate_policy
from digest.domain.editorial.candidates import CandidateProgress
from digest.radar.collector import (
    Article,
    CollectionInventory,
    SourceCollectionOutcome,
    _capture_candidates,
    article_hash,
    collect,
)
from tests.test_candidate_review import NOW, population
from tests.test_radar_collector import _make_config, make_source

SECOND = timedelta(seconds=1)


def _article(title: str, published: object) -> Article:
    return Article(title, f"https://a.example/{title.replace(' ', '-')}", "Synthetic evidence", "A", "tech", published)


def _observe(*articles: Article) -> CollectionInventory:
    source = SourceConfig("A", "https://a.example/feed", "tech", True)
    inventory = CollectionInventory(sources=[SourceCollectionOutcome(source.name, source.url, source.category, 3)])
    _capture_candidates(inventory, [source], [list(articles)], {}, NOW, [], None)
    return inventory


def test_tolerance_is_one_inclusive_day_and_undated_is_never_future() -> None:
    assert FUTURE_PUBLICATION_TOLERANCE == timedelta(hours=24)
    assert not is_future_dated(None, NOW)
    assert not is_future_dated(NOW + FUTURE_PUBLICATION_TOLERANCE, NOW)
    assert is_future_dated(NOW + FUTURE_PUBLICATION_TOLERANCE + SECOND, NOW)


def test_fresh_collection_names_future_dates_apart_from_age() -> None:
    inventory = _observe(
        _article("Webinar next month", NOW + timedelta(days=30)),
        _article("At tolerance", NOW + FUTURE_PUBLICATION_TOLERANCE),
        _article("Past tolerance", NOW + FUTURE_PUBLICATION_TOLERANCE + SECOND),
        _article("Too old", NOW - timedelta(days=3)),
        _article("Undated", None),
    )
    assert [item.exclusion_reasons for item in inventory.observations] == [
        ("future",),
        (),
        ("future",),
        ("age",),
        (),
    ]
    assert [item.title for item in inventory.eligible_articles()["tech"]] == ["At tolerance", "Undated"]


def test_announcement_published_today_with_a_later_effective_date_passes_both_checks() -> None:
    article = Article(
        "Regulator sets new capital rule",
        "https://a.example/rule",
        "The rule takes effect next month, the regulator said.",
        "A",
        "tech",
        NOW,
    )
    assert _observe(article).observations[0].eligible
    config, _ = population(0)
    progress = merge_candidates(CandidateProgress(), {"tech": [article]}, config, {}, now=NOW)
    assert progress.candidates[article_hash(article.title, article.link)].eligible


@pytest.mark.parametrize(
    ("offset", "eligible"),
    [(FUTURE_PUBLICATION_TOLERANCE, True), (FUTURE_PUBLICATION_TOLERANCE + SECOND, False)],
)
def test_saved_candidate_reconciliation_uses_the_same_bound(offset: timedelta, eligible: bool) -> None:
    config, _ = population(0)
    article = _article("Boundary", NOW + offset)
    progress = merge_candidates(CandidateProgress(), {"tech": [article]}, config, {}, now=NOW)
    candidate = progress.candidates[article_hash(article.title, article.link)]
    assert candidate.eligible is eligible
    assert candidate.eligibility_reason == ("" if eligible else "future_publication")


def test_saved_future_candidate_stays_out_of_the_packet_and_returns_only_when_the_feed_shows_it_again(
    tmp_path: Path,
) -> None:
    config, articles = population(1)
    webinar = _article("Webinar next month", NOW + timedelta(days=30))
    identity = article_hash(webinar.title, webinar.link)
    progress = merge_candidates(CandidateProgress(), {"tech": [*articles["tech"], webinar]}, config, {}, now=NOW)
    saved = progress.candidates[identity]
    assert not saved.eligible and saved.eligibility_reason == "future_publication"
    packet = plan_packet(progress, config, NOW)
    assert packet is not None and identity not in {item.evidence_id for item in packet.evidence.items}
    first_observed_at = saved.first_observed_at

    checkpoint_candidates(progress, tmp_path)
    assert identity not in load_candidate_progress(tmp_path).candidates
    later = NOW + timedelta(days=30)
    # The passing of time alone does not restore the exclusion.
    quiet = load_candidate_progress(tmp_path)
    merge_candidates(quiet, {}, config, {}, now=later, cache_dir=tmp_path)
    assert identity not in quiet.candidates
    # A new observation of the same entry restores it with its history.
    seen_again = load_candidate_progress(tmp_path)
    merge_candidates(seen_again, {"tech": [webinar]}, config, {}, now=later, cache_dir=tmp_path)
    restored = seen_again.candidates[identity]
    assert restored.eligible and restored.eligibility_reason == ""
    assert restored.first_observed_at == first_observed_at


def test_frozen_recency_instant_anchors_the_upper_bound() -> None:
    config, _ = population(0)
    article = _article("Event in two days", NOW + timedelta(days=2))
    progress = merge_candidates(CandidateProgress(), {"tech": [article]}, config, {}, now=NOW + timedelta(days=2))
    identity = article_hash(article.title, article.link)
    assert progress.candidates[identity].eligible
    sources = {source.name: source for source in config.sources}
    candidate_policy.reconcile_eligibility(
        progress, sources, [], {}, None, NOW + timedelta(days=2), None, recency_instant=NOW
    )
    assert progress.candidates[identity].eligibility_reason == "future_publication"


def test_future_tolerance_is_part_of_the_eligibility_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    sources = [SourceConfig("A", "https://a.example/feed", "tech", True)]
    current = candidate_policy.eligibility_policy(sources, [])
    monkeypatch.setattr(candidate_policy, "FUTURE_PUBLICATION_TOLERANCE", timedelta(hours=12))
    assert candidate_policy.eligibility_policy(sources, []) != current


@pytest.mark.asyncio
async def test_legacy_collection_skips_and_counts_future_dated_entries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from datetime import datetime, timezone

    monkeypatch.chdir(tmp_path)
    now = datetime.now(timezone.utc)
    fresh = Article("Fresh report", "https://example.com/fresh", "Evidence", "Test", "Tech", now)
    webinar = Article("Webinar next month", "https://example.com/webinar", "Register", "Test", "Tech",
                      now + timedelta(days=30))
    caplog.set_level(logging.INFO, logger="digest.radar.collector")
    with (
        patch("digest.radar.collector._load_cache", return_value={}),
        patch("digest.radar.collector._fetch_feed", AsyncMock(return_value=[fresh, webinar])),
    ):
        grouped, cache = await collect(_make_config(sources=[make_source()]))
    assert [item.title for item in grouped["Tech"]] == ["Fresh report"]
    assert article_hash(webinar.title, webinar.link) not in cache
    assert "1 articles dated in the future" in caplog.text
