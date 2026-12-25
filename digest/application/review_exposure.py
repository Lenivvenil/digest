"""Read saved review packets and the delivery record into a review-exposure snapshot."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path

from digest.adapters.storage.candidate_objects import read_packet, report_keys, report_planned_at
from digest.adapters.storage.delivery_state import load_delivery_cache
from digest.domain.editorial.candidates import CandidatePacket
from digest.domain.editorial.exposure import ReviewExposure, build_exposure, exposure_window

logger = logging.getLogger(__name__)


def load_review_exposure(cache_dir: str | Path, *, now: datetime) -> ReviewExposure:
    """Read only packets planned on the window's dates; an unreadable one is skipped and counted."""
    today = now.astimezone(timezone.utc).date()
    window = exposure_window(today)
    packets: list[CandidatePacket] = []
    unreadable = 0
    for key in report_keys(cache_dir):
        try:
            day = datetime.fromisoformat(report_planned_at(key, cache_dir)).astimezone(timezone.utc).date()
            if not window[0] <= day <= window[-1]:
                continue
            packets.append(read_packet(key, cache_dir))
        except Exception as exc:  # One damaged packet must not hide the rest of the report.
            unreadable += 1
            logger.warning("Skipping unreadable candidate report %s (%s)", key[:16], type(exc).__name__)
    try:
        delivered: dict[str, str] | None = load_delivery_cache(Path(cache_dir) / "seen_articles.json")
    except (OSError, ValueError) as exc:
        logger.warning("Delivery record unreadable; published counts unavailable (%s)", type(exc).__name__)
        delivered = None
    return build_exposure(packets, delivered, today=today, unreadable_packets=unreadable)
