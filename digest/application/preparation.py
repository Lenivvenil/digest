"""Prepare canonical work and freeze editions without entering a sending workflow.

Recovery precedes new collection. Ordinary editions and experimental source work
share candidate acquisition, then have distinct terminal application operations.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import date
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING

from digest.application import analysis, run_state
from digest.application.results import RunStats

if TYPE_CHECKING:
    from digest.adapters.models.execution import ModelExecution
    from digest.closing import ClosingDecision
    from digest.config import Config
    from digest.domain.catalog.sources import SourceStateStore, SourceStats
    from digest.domain.editorial.attempts import ResolvedReview
    from digest.domain.editorial.candidates import CandidatePacket, CandidateProgress
    from digest.domain.editorial.reviews import BlindReviewReport
    from digest.domain.feedback.values import FeedbackStore
    from digest.edition_runtime import NoEdition
    from digest.preparation import AcceptedPreparation, PreparationSnapshot
    from digest.radar.collector import Article, CollectionInventory, SourceFetchMetrics
    from digest.radar.summarizer import ArticleSummary, CategorySummary


class AnalysisMode(Enum):
    REVIEW_LED = "review_led"
    CATEGORY = "category"


class EmptyWork(Enum):
    NO_CANDIDATES = "no_candidates"
    CATEGORY_ANALYSIS_FAILED = "category_analysis_failed"


@dataclass
class PreparationRun:
    """Feedback/approval effects completed before inspecting recoverable work."""

    config: Config
    execution: ModelExecution
    source_state: SourceStateStore
    source_stats: dict[str, SourceStats]
    feedback_store: FeedbackStore
    feedback_usable: bool
    feedback_collected: int


@dataclass
class CollectedArticles:
    source_config: Config
    articles: dict[str, list[Article]]
    fetch_metrics: dict[str, SourceFetchMetrics]
    collection_failed: bool
    collected_articles: int

    @property
    def article_count(self) -> int:
        return sum(len(items) for items in self.articles.values())


@dataclass
class CandidatePool:
    progress: CandidateProgress
    inventory: CollectionInventory
    delivered: dict[str, str]


@dataclass
class CandidateWork:
    progress: CandidateProgress
    packet: CandidatePacket


@dataclass
class ReviewedCandidates:
    work: CandidateWork
    result: ResolvedReview
    cards: list[ArticleSummary]
    fresh_review: bool = False

    @property
    def report(self) -> BlindReviewReport:
        return self.result.report


@dataclass
class CategoryAnalysis:
    """Supported legacy analysis; an optional review is content, not a mode flag."""

    summaries: list[CategorySummary]
    trends: str | None
    cards: list[ArticleSummary]
    report: BlindReviewReport | None


def _empty_stats(feeds: int, feedback: int, articles: int = 0) -> RunStats:
    return RunStats(feeds, articles, 0, False, False, False, "", feedback_collected=feedback)


def _candidate_setup(cache_dir: str) -> CandidatePool:
    from digest.adapters.storage.candidate_progress import load_candidate_progress
    from digest.edition_runtime import _strict_cache
    from digest.radar.collector import CollectionInventory

    return CandidatePool(
        load_candidate_progress(cache_dir),
        CollectionInventory(),
        _strict_cache(Path(cache_dir) / "seen_articles.json"),
    )


@dataclass
class MergedCandidates:
    """Observations merged into progress; a recoverable report precedes new planning."""

    report: BlindReviewReport | None
    deferred: set[str]


def merge_candidate_inputs(
    pool: CandidatePool,
    run_config: Config,
    config: Config,
    priorities: dict[str, int],
    cache_dir: str,
) -> MergedCandidates:
    """Merge observations and find recoverable selection, without planning a packet."""
    progress, inventory, delivered = pool.progress, pool.inventory, pool.delivered
    from digest.application.candidate_review import merge_candidates
    from digest.domain.editorial.candidate_policy import pending_completed_report
    from digest.radar.collector import _prune_cache

    merge_candidates(
        progress,
        inventory.eligible_articles(),
        run_config,
        _prune_cache(delivered),
        priorities,
        inventory=inventory,
        delivery_history=delivered,
        cache_dir=cache_dir,
    )
    from digest.source_reading.preparation import deferred_source_reports

    deferred = (
        deferred_source_reports(progress, Path(cache_dir), config)
        if getattr(getattr(config, "reading_brief", None), "enabled", False)
        else set()
    )
    return MergedCandidates(pending_completed_report(progress, skip_reports=deferred), deferred)


def plan_candidate_inputs(
    pool: CandidatePool,
    run_config: Config,
    config: Config,
    priorities: dict[str, int],
    cache_dir: str,
    collection_failed: bool,
    *,
    trial_sources: frozenset[tuple[str, str, str]] = frozenset(),
    merged: MergedCandidates | None = None,
    preferred: frozenset[str] = frozenset(),
) -> tuple[CandidateWork | EmptyWork, dict[str, list[Article]], set[str]]:
    """Plan before begin_packet; callers explicitly own dispatch or native export.

    A caller that already merged (to run the title shortlist) passes *merged*;
    *preferred* identities only reorder backfill within a category.
    """
    progress = pool.progress
    from digest.adapters.storage.candidate_progress import MAX_BYTES, progress_size
    from digest.application.candidate_review import plan_packet
    from digest.domain.editorial.candidate_policy import deferred_candidates, packet_articles
    from digest.radar import AllFeedsFailedError

    if merged is None:
        merged = merge_candidate_inputs(pool, run_config, config, priorities, cache_dir)
    report, deferred = merged.report, merged.deferred
    packet = (
        next(item for item in reversed(progress.packets) if item.report == report)
        if report is not None
        else plan_packet(progress, config, trial_sources=trial_sources, preferred=preferred)
    )
    logging.getLogger(__name__).info(
        "Candidate accounting: %d registered, %d eligible, %d never planned, %d technical pending, "
        "%d unselected without editorial reason, %d metadata not-selected, %d duplicates; next packet %d items",
        len(progress.candidates),
        sum(item.eligible for item in progress.candidates.values()),
        sum(item.status == "not_presented" for item in progress.candidates.values()),
        sum(item.status == "technical_pending" for item in progress.candidates.values()),
        sum(item.status == "not_selected_without_editorial_reason" for item in progress.candidates.values()),
        sum(item.status == "not_selected" for item in progress.candidates.values()),
        sum(item.status == "duplicate" for item in progress.candidates.values()),
        len(packet.evidence.items) if packet is not None else 0,
    )
    if report is None and packet is not None:
        left_out = deferred_candidates(progress, packet)
        admitted_categories = {saved.category for saved in packet.articles}
        logging.getLogger(__name__).info(
            "Candidate admission: %d admitted, %d eligible left out by packet limits (%s); "
            "categories with eligible work but none admitted: %s",
            len(packet.articles),
            sum(counts["unseen"] + counts["retry"] for counts in left_out.values()),
            ", ".join(
                f"{category}: {counts['unseen']} unseen, {counts['retry']} retry"
                for category, counts in left_out.items()
            ) or "none",
            ", ".join(sorted(set(left_out) - admitted_categories)) or "none",
        )
    stored_bytes = progress_size(progress, cache_dir)
    logging.getLogger(__name__).info(
        "Candidate storage: %d bytes used; %d bytes remaining", stored_bytes, MAX_BYTES - stored_bytes
    )
    articles = packet_articles(packet) if packet is not None else {}
    if collection_failed and packet is None:
        raise AllFeedsFailedError("All feeds failed and no eligible saved candidate packet is available.")
    return (CandidateWork(progress, packet) if packet is not None else EmptyWork.NO_CANDIDATES), articles, deferred


def _candidate_inputs(
    pool: CandidatePool, run_config: Config, config: Config, priorities: dict[str, int],
    cache_dir: str, collection_failed: bool, *,
    trial_sources: frozenset[tuple[str, str, str]] = frozenset(),
    merged: MergedCandidates | None = None,
    preferred: frozenset[str] = frozenset(),
) -> tuple[CandidateWork | EmptyWork, dict[str, list[Article]]]:
    from digest.adapters.storage.native import block_pending
    from digest.application.candidate_lifecycle import checkpoint_candidates, ensure_report_accounting
    from digest.application.candidate_review import begin_packet

    block_pending(Path(cache_dir))
    work, articles, deferred = plan_candidate_inputs(
        pool, run_config, config, priorities, cache_dir, collection_failed, trial_sources=trial_sources,
        merged=merged, preferred=preferred,
    )
    if isinstance(work, CandidateWork) and work.packet.report is None:
        begin_packet(work.progress, work.packet, cache_dir, skipped_empty_reports=deferred)
    else:
        checkpoint_candidates(pool.progress, cache_dir, skipped_empty_reports=deferred)
        if isinstance(work, CandidateWork) and work.packet.report is not None:
            ensure_report_accounting(work.progress, work.packet.report, cache_dir)
    return work, articles


async def _shortlisted_inputs(
    pool: CandidatePool, run_config: Config, config: Config, priorities: dict[str, int],
    cache_dir: str, execution: ModelExecution,
) -> tuple[MergedCandidates | None, frozenset[str]]:
    """Merge early and run the optional title shortlist and excerpt pre-pass only for a new packet.

    The pre-pass (#338) reads the excerpts at the front of the queue first; the shortlist
    (#324) then offers the titles of everything the pre-pass did not read. Both only add
    preferred identities.
    """
    if not config.review.shortlist.enabled and config.review.prepass.max_batches == 0:
        return None, frozenset()
    from digest.adapters.storage.native import block_pending
    from digest.application.prepass import run_prepass
    from digest.application.shortlist import ShortlistResult, run_shortlist

    block_pending(Path(cache_dir))
    merged = merge_candidate_inputs(pool, run_config, config, priorities, cache_dir)
    if merged.report is not None:
        return merged, frozenset()
    log = logging.getLogger(__name__)
    covered: frozenset[str] = frozenset()
    prepass_marks: frozenset[str] = frozenset()
    if config.review.prepass.max_batches:
        prepass = await run_prepass(pool.progress, config, execution=execution)
        log.info(
            "Excerpt pre-pass: %s; %d batches tried, %d items read, %d marked, %d tokens, route %s",
            prepass.outcome,
            len(prepass.batches),
            len(prepass.covered),
            len(prepass.preferred),
            prepass.tokens,
            f"{prepass.provider}/{prepass.model}" if prepass.provider else "none",
        )
        covered, prepass_marks = prepass.covered, prepass.preferred
    result = (
        await run_shortlist(pool.progress, config, execution=execution, exclude=covered)
        if config.review.shortlist.enabled else ShortlistResult("disabled")
    )
    if config.review.shortlist.enabled:
        log.info(
            "Title shortlist: %s; %d offered, %d picked, %d weighted payload chars, route %s, usage %s",
            result.outcome,
            result.offered,
            len(result.preferred),
            result.payload_chars,
            f"{result.provider}/{result.model}" if result.provider else "none",
            result.usage or "none",
        )
    return merged, prepass_marks | result.preferred


async def _review_candidates(
    work: CandidateWork,
    articles: dict[str, list[Article]],
    config: Config,
    cache_dir: str,
    *,
    execution: ModelExecution,
) -> ReviewedCandidates:
    from digest.application.candidate_review import reconcile_packet
    from digest.application.review import run_primary_review
    from digest.closing import decide_closing, save_closing
    from digest.domain.editorial.attempts import restore_review
    from digest.presentation.review import primary_cards

    progress, packet = work.progress, work.packet
    fresh_review = packet.report is None
    if packet.report is not None:
        result = restore_review(packet.report, packet.disposition_attempts)
    else:
        result = await run_primary_review(articles, config, execution=execution)
        reconcile_packet(progress, packet, result, config, cache_dir)
        if getattr(getattr(config, "closing", None), "enabled", False):
            try:
                decision = decide_closing(result, packet, config.closing, config.sources)
                save_closing(decision, result.report, cache_dir)
            except (OSError, ValueError, TypeError, KeyError):
                logging.getLogger(__name__).warning(
                    "Optional closing capture unavailable; main review remains accepted."
                )
    from digest.application.opening import choose_opening, log_opening, record_opening_decision

    opening = choose_opening(result, config.review.max_selections, cache_dir)
    log_opening(opening)
    record_opening_decision(opening, cache_dir)
    cards = primary_cards(
        result,
        articles,
        config.radar.language,
        max_cards=config.review.max_selections,
        include_attribution=config.telegram.delivery_mode != "compact",
        promote=opening.promote,
    )
    return ReviewedCandidates(work, result, cards, fresh_review)


def _save_prepared_fetch_stats(
    source_stats: dict[str, SourceStats],
    fetch_metrics: dict[str, SourceFetchMetrics],
    articles: dict[str, list[Article]],
    config: Config,
    cache_dir: str,
    already_failed: bool,
) -> None:
    from digest.adapters.storage.sources import save_stats

    if not already_failed:
        run_state.record_source_stats(source_stats, fetch_metrics, articles, set())
        save_stats(source_stats, cache_dir, active_sources={source.name for source in config.enabled_sources})


def _preparation_closing(
    cards: list[ArticleSummary],
    result: ResolvedReview | None,
    articles: dict[str, list[Article]],
    config: Config,
    cache_dir: str,
) -> tuple[list[ArticleSummary], ClosingDecision | None]:
    from digest.application.review_request import eligible_ids
    from digest.closing import ClosingDecision, load_closing
    from digest.presentation.review import primary_cards

    if not getattr(getattr(config, "closing", None), "enabled", False):
        return cards, None
    report = result.report if result is not None else None
    decision = (
        load_closing(report, cache_dir)
        if report is not None
        else ClosingDecision("incomplete", "missing_delivery_review")
    )
    if decision.provenance is not None and report is not None and result is not None:
        occurrence = decision.provenance.occurrence
        if decision.provenance.evidence_id not in eligible_ids(
            report.evidence, config.closing, config.sources
        ) or not any(
            (binding.name, binding.url, binding.category)
            == (occurrence.source, occurrence.source_url, occurrence.category)
            for binding in config.closing.approved_sources
        ):
            return cards, ClosingDecision("unavailable", "source_no_longer_eligible_for_closing")
        from digest.application.opening import choose_opening, log_opening, record_opening_decision

        closing_ids = frozenset({decision.provenance.evidence_id})
        # The closer leaves the main list, so the opening is decided again over what remains (#333).
        opening = choose_opening(result, config.review.max_selections, cache_dir, exclude_ids=closing_ids)
        log_opening(opening, "after closing")
        record_opening_decision(opening, cache_dir)
        main_cards = primary_cards(
            result,
            articles,
            config.radar.language,
            max_cards=config.review.max_selections,
            include_attribution=False,
            exclude_ids=closing_ids,
            promote=opening.promote,
        )
        if not main_cards:
            return cards, ClosingDecision("unavailable", "closing_would_empty_main_selection")
        cards = main_cards
    return cards, decision


def _handoff_candidate(work: ReviewedCandidates, accepted: AcceptedPreparation, cache_dir: str) -> None:
    from digest.application.candidate_review import mark_prepared

    if accepted.snapshot.review_report != work.report:
        raise ValueError("Accepted preparation does not bind this candidate review; handoff blocked.")
    mark_prepared(work.work.progress, work.work.packet.evidence.bundle_id, cache_dir)


async def _start_preparation(
    config: Config,
    config_path: str,
    *,
    execution: ModelExecution,
    feedback_precollected: bool,
) -> PreparationRun:
    from digest._util import cleanup_stale_tmp
    from digest.adapters.storage.native import block_pending
    from digest.adapters.storage.sources import load_source_state, load_stats

    cache_dir = ".cache"
    block_pending(Path(cache_dir))
    source_state = load_source_state(cache_dir)
    cleanup_stale_tmp(Path(cache_dir))
    source_stats = load_stats(cache_dir)
    feedback_store, feedback_usable, feedback_collected = await run_state.collect_run_feedback(
        config,
        cache_dir,
        False,
        feedback_precollected,
    )
    run_state.require_attribution_store(config.telegram.delivery_mode == "compact", feedback_usable)
    config, execution = run_state.apply_pending_approvals(
        config,
        config_path,
        cache_dir,
        feedback_store,
        enabled=feedback_usable,
        execution=execution,
    )
    return PreparationRun(
        config, execution, source_state, source_stats, feedback_store, feedback_usable, feedback_collected
    )


async def _collect_and_review(
    run: PreparationRun,
    mode: AnalysisMode,
    config_path: str,
    started_at: float,
) -> tuple[CollectedArticles, ReviewedCandidates | CategoryAnalysis | EmptyWork]:
    """Collect before candidate-report replay; keep mode-specific work concrete."""
    from digest.adapters.storage.feedback import save_feedback
    from digest.adapters.storage.sources import save_stats
    from digest.application.source_scoring import prepare_collection_portfolio
    from digest.radar import AllFeedsFailedError, collect
    from digest.source_reading.preparation import reading_deadline, setup_reading_budget

    config, execution, cache_dir = run.config, run.execution, ".cache"
    setup_reading_budget(config, execution=execution)
    source_config, priorities = prepare_collection_portfolio(
        config, run.source_state, run.source_stats, run.feedback_store
    )
    fetch_metrics: dict[str, SourceFetchMetrics] = {}
    pool = _candidate_setup(cache_dir) if mode is not AnalysisMode.CATEGORY else None
    collection_failed = False
    try:
        articles, _cache = await collect(
            source_config,
            effective_priorities=priorities,
            fetch_metrics=fetch_metrics,
            **({"inventory": pool.inventory} if pool is not None else {}),
        )
    except AllFeedsFailedError:
        run_state.save_failed_run_stats(
            run.source_stats,
            fetch_metrics,
            cache_dir,
            {source.name for source in config.enabled_sources},
            dry_run=False,
        )
        if mode is AnalysisMode.CATEGORY:
            raise
        collection_failed = True
        articles = {}
    collected_articles = sum(len(items) for items in articles.values())
    work: CandidateWork | EmptyWork = EmptyWork.NO_CANDIDATES
    if pool is not None:
        merged, preferred = await _shortlisted_inputs(pool, source_config, config, priorities, cache_dir, execution)
        work, articles = _candidate_inputs(
            pool,
            source_config,
            config,
            priorities,
            cache_dir,
            collection_failed,
            trial_sources=frozenset(
                (source.name, source.url, source.category)
                for source in source_config.enabled_sources
                if source.trial
                and not run.source_state.is_graduated(source.name)
                and not run.source_state.is_demoted(source.name)
            ),
            merged=merged,
            preferred=preferred,
        )
    collected = CollectedArticles(source_config, articles, fetch_metrics, collection_failed, collected_articles)
    if not articles:
        from digest.source_reading.checkpoint import prepare_current_batch

        await prepare_current_batch(
            pool.progress if pool is not None else None,
            source_config,
            config_path,
            started_at,
            execution=execution,
        )
        logging.getLogger(__name__).info("No eligible articles in this processing packet. Nothing to summarize.")
        run_state.record_source_stats(run.source_stats, fetch_metrics, articles, set())
        save_stats(run.source_stats, cache_dir, active_sources={source.name for source in config.enabled_sources})
        if run.feedback_usable:
            save_feedback(run.feedback_store, cache_dir)
        return collected, EmptyWork.NO_CANDIDATES

    deadline = reading_deadline(config, started_at) if config.reading_brief.enabled else None
    async with asyncio.timeout_at(deadline):
        if isinstance(work, CandidateWork):
            return collected, await _review_candidates(work, articles, config, cache_dir, execution=execution)
        summaries, trends, cards, report = await analysis.analyze_articles(articles, config, execution=execution)
    if not summaries and not cards and report is None:
        logging.getLogger(__name__).error("All category summarizations failed.")
        run_state.save_failed_run_stats(
            run.source_stats,
            fetch_metrics,
            cache_dir,
            {source.name for source in config.enabled_sources},
            dry_run=False,
        )
        # Legacy failure and no candidates retain the same public no_ready projection.
        return collected, EmptyWork.CATEGORY_ANALYSIS_FAILED
    return collected, CategoryAnalysis(summaries, trends, cards, report)


def _snapshot(
    work: ReviewedCandidates | CategoryAnalysis,
    collected: CollectedArticles,
    config: Config,
) -> PreparationSnapshot:
    from digest.application.presentation import combined_summary, publication_intro
    from digest.domain.editorial.attempts import restore_review
    from digest.preparation import PreparationSnapshot

    result = (
        work.result
        if isinstance(work, ReviewedCandidates)
        else restore_review(work.report)
        if work.report is not None
        else None
    )
    cards, closing = _preparation_closing(work.cards, result, collected.articles, config, ".cache")
    summaries = work.summaries if isinstance(work, CategoryAnalysis) else []
    trends = work.trends if isinstance(work, CategoryAnalysis) else None
    combined = combined_summary(
        summaries, trends, isinstance(work, ReviewedCandidates), config.radar.language,
        **({"synthesis_enabled": True} if getattr(getattr(config, "synthesis", None), "enabled", False) else {}),
    )
    combined = publication_intro(combined, result, config)
    return PreparationSnapshot(
        top_articles=cards,
        summaries=summaries,
        combined=combined,
        review_report=work.report,
        source_count=len(collected.articles),
        article_count=collected.article_count,
        contributing_sources=sorted({article.source for items in collected.articles.values() for article in items}),
        closing=closing,
    )


def _empty_work_stats(work: EmptyWork, run: PreparationRun, collected: CollectedArticles) -> RunStats:
    articles = collected.article_count if work is EmptyWork.CATEGORY_ANALYSIS_FAILED else 0
    return _empty_stats(len(run.config.enabled_sources), run.feedback_collected, articles)


def _accept_category_preparation(
    snapshot: PreparationSnapshot,
    *,
    cache_dir: str,
    publication_date: date | None,
) -> AcceptedPreparation | NoEdition:
    """Keep category/report-order completion separate from candidate dispositions."""
    from digest.domain.editorial.attempts import restore_review
    from digest.edition_runtime import NoEdition
    from digest.preparation import persist_accepted_preparation

    if not snapshot.top_articles:
        report = snapshot.review_report
        if report is None:
            return NoEdition("no_ready", "not_requested")
        if restore_review(report).chosen.review.status != "abstained":
            return NoEdition("selection_incomplete", report.status)
        if not any(review.slot == "primary" and review.status == "abstained" for review in report.reviews):
            return NoEdition("no_ready", report.status)
    return persist_accepted_preparation(snapshot, cache_dir=cache_dir, publication_date=publication_date)


async def _prepare_category_edition(
    work: CategoryAnalysis,
    collected: CollectedArticles,
    run: PreparationRun,
    *,
    verbose: bool,
    publication_date: date | None,
) -> RunStats:
    """Admit category work, record fetch effects, then present its verified reference."""
    from digest.adapters.storage.sources import save_source_category_map
    from digest.edition_runtime import NoEdition, preparation_stats, present_preparation

    snapshot = _snapshot(work, collected, run.config)
    accepted = _accept_category_preparation(snapshot, cache_dir=".cache", publication_date=publication_date)
    _save_prepared_fetch_stats(
        run.source_stats,
        collected.fetch_metrics,
        collected.articles,
        run.config,
        ".cache",
        collected.collection_failed,
    )
    save_source_category_map(run.config.enabled_sources, ".cache")
    if isinstance(accepted, NoEdition):
        if accepted.status == "selection_incomplete":
            logging.getLogger(__name__).error(
                "Selection did not complete; candidate evidence remains pending and no edition is ready."
            )
        else:
            logging.getLogger(__name__).info("Edition preparation: no selected articles; no ready edition created")
        return preparation_stats(accepted, run.feedback_collected)
    presented = await present_preparation(
        accepted,
        run.config,
        verbose=verbose,
        publication_date=publication_date,
        execution=run.execution,
    )
    return preparation_stats(presented, run.feedback_collected)


async def prepare_edition(
    config: Config,
    config_path: str,
    *,
    execution: ModelExecution,
    verbose: bool,
    feedback_precollected: bool,
    publication_date: date | None,
    started_at: float,
) -> RunStats:
    """Feedback/approvals → recovery → review → verified acceptance → presentation/freeze."""
    from digest.adapters.storage.sources import save_source_category_map
    from digest.edition_runtime import (
        ExistingEdition,
        IncompleteSelection,
        NoEdition,
        accept_preparation,
        preparation_stats,
        present_preparation,
        recover_preparation,
    )
    from digest.preparation import AcceptedPreparation

    run = await _start_preparation(
        config,
        config_path,
        execution=execution,
        feedback_precollected=feedback_precollected,
    )
    recovered = recover_preparation(publication_date)
    if isinstance(recovered, ExistingEdition):
        return preparation_stats(recovered, run.feedback_collected)
    if isinstance(recovered, AcceptedPreparation):
        presented = await present_preparation(
            recovered,
            run.config,
            execution=run.execution,
            verbose=verbose,
            publication_date=publication_date,
        )
        return preparation_stats(presented, run.feedback_collected)

    mode = (
        AnalysisMode.REVIEW_LED
        if run.config.review.enabled and run.config.review.review_led_only
        else AnalysisMode.CATEGORY
    )
    collected, work = await _collect_and_review(run, mode, config_path, started_at)
    if isinstance(work, EmptyWork):
        return _empty_work_stats(work, run, collected)
    if isinstance(work, CategoryAnalysis):
        stats = await _prepare_category_edition(
            work,
            collected,
            run,
            verbose=verbose,
            publication_date=publication_date,
        )
    else:
        accepted = accept_preparation(
            _snapshot(work, collected, run.config),
            work.result,
            cache_dir=".cache",
            publication_date=publication_date,
        )
        if isinstance(accepted, AcceptedPreparation):
            _handoff_candidate(work, accepted, ".cache")
        _save_prepared_fetch_stats(
            run.source_stats,
            collected.fetch_metrics,
            collected.articles,
            run.config,
            ".cache",
            collected.collection_failed,
        )
        save_source_category_map(run.config.enabled_sources, ".cache")
        if isinstance(accepted, IncompleteSelection):
            logging.getLogger(__name__).error(
                "Selection did not complete; candidate evidence remains pending and no edition is ready."
            )
            presented = NoEdition("selection_incomplete", accepted.review_status)
        else:
            presented = await present_preparation(
                accepted,
                run.config,
                execution=run.execution,
                verbose=verbose,
                publication_date=publication_date,
                **({"allow_new_synthesis": True} if work.fresh_review and getattr(
                    getattr(run.config, "synthesis", None), "enabled", False
                ) else {}),
            )
        stats = preparation_stats(presented, run.feedback_collected)
    stats.feeds_fetched = len(collected.fetch_metrics)
    stats.new_articles = collected.collected_articles
    stats.duration_seconds = time.monotonic() - started_at
    return stats


async def prepare_sources(
    config: Config,
    config_path: str,
    *,
    execution: ModelExecution,
    verbose: bool,
    feedback_precollected: bool,
    publication_date: date | None,
    started_at: float,
) -> RunStats:
    """Experimental compatibility path ends in a technical handoff, not an edition."""
    from digest.edition_runtime import ExistingEdition, preparation_stats, present_preparation, recover_preparation
    from digest.preparation import AcceptedPreparation
    from digest.source_reading.checkpoint import prepare_current_batch
    from digest.source_reading.preparation import prepare_selected_sources, reading_deadline

    run = await _start_preparation(
        config,
        config_path,
        execution=execution,
        feedback_precollected=feedback_precollected,
    )
    recovered = recover_preparation(publication_date)
    if isinstance(recovered, ExistingEdition):
        return preparation_stats(recovered, run.feedback_collected)
    if isinstance(recovered, AcceptedPreparation):
        presented = await present_preparation(
            recovered,
            run.config,
            execution=run.execution,
            verbose=verbose,
            publication_date=publication_date,
        )
        return preparation_stats(presented, run.feedback_collected)
    mode = (
        AnalysisMode.REVIEW_LED
        if run.config.review.enabled and run.config.review.review_led_only
        else AnalysisMode.CATEGORY
    )
    collected, work = await _collect_and_review(run, mode, config_path, started_at)
    if isinstance(work, EmptyWork):
        return _empty_work_stats(work, run, collected)
    deadline = reading_deadline(run.config, started_at)
    if not isinstance(work, ReviewedCandidates):
        raise ValueError("Source reading requires candidate-bound --prepare-edition mode.")
    result = await prepare_selected_sources(
        work.work.progress,
        work.work.packet,
        work.report,
        collected.source_config,
        Path(".cache"),
        deadline,
        prepare_only=True,
        execution=run.execution,
    )
    await prepare_current_batch(
        work.work.progress,
        collected.source_config,
        config_path,
        started_at,
        execution=run.execution,
    )
    _save_prepared_fetch_stats(
        run.source_stats,
        collected.fetch_metrics,
        collected.articles,
        run.config,
        ".cache",
        collected.collection_failed,
    )
    logging.getLogger(__name__).info(
        "Source preparation: %d selected, %d technically complete, %d pending; %s",
        result.selected,
        result.technical_complete,
        result.pending,
        result.status,
    )
    stats = _empty_stats(len(run.config.enabled_sources), run.feedback_collected, collected.article_count)
    stats.edition_status = result.status
    return stats
