"""Decide the edition's opening place from saved exposure; never fails preparation (#333)."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

from digest.domain.editorial.attempts import ResolvedReview
from digest.domain.editorial.opening import OpeningDecision, decide_opening

logger = logging.getLogger(__name__)


def choose_opening(
    result: ResolvedReview,
    capacity: int,
    cache_dir: str | Path,
    *,
    exclude_ids: frozenset[str] = frozenset(),
    now: datetime | None = None,
) -> OpeningDecision:
    """Rank this edition's selections by the last seven days' published counts per category."""
    try:
        if result.outcome != "selected":
            return OpeningDecision("no_overflow")
        categories = {item.evidence_id: item.category for item in result.report.evidence.items}
        selections = [
            (selection.evidence_id, categories[selection.evidence_id])
            for selection in result.selections
            if selection.evidence_id not in exclude_ids and selection.evidence_id in categories
        ]
        if len(selections) <= capacity:
            return OpeningDecision("no_overflow")
        from digest.application.review_exposure import load_review_exposure

        # The seven days before today: today's own packet must not tilt the shown-more tie-break.
        instant = (now or datetime.now(timezone.utc)) - timedelta(days=1)
        exposure = load_review_exposure(cache_dir, now=instant)
        if exposure.published is None or exposure.unreadable_packets:
            return OpeningDecision("counts_unknown")
        counts = exposure.category_counts()
        return decide_opening(selections, counts, capacity)
    except Exception as exc:  # An optional reorder must never block the edition.
        logger.warning("Opening place unavailable: %s", type(exc).__name__)
        return OpeningDecision("unavailable")


def log_opening(decision: OpeningDecision, stage: str = "") -> None:
    logger.info(
        "Opening place%s: %s%s",
        f" {stage}" if stage else "",
        decision.outcome,
        f"; {decision.category} replaces {decision.displaced_category}" if decision.outcome == "filled"
        else (f"; {decision.category} already on the main cards" if decision.category else ""),
    )


def record_opening_decision(decision: OpeningDecision, cache_dir: str | Path, *, now: datetime | None = None) -> None:
    """Keep the date's final decision for /bubble; a failure only loses that line."""
    try:
        from digest.adapters.storage.opening_log import record_opening

        day = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).date()
        category = decision.category if decision.outcome in {"filled", "held"} else None
        record_opening(cache_dir, day, decision.outcome, category)
    except Exception as exc:  # Diagnostics must never block the edition.
        logger.warning("Opening place record not saved: %s", type(exc).__name__)
