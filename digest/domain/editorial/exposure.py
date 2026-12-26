"""What the review model was shown over a window of UTC dates, and what was published.

Pure values and counting rules; reading saved packets and the delivery record is the
application's job.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from digest.domain.editorial.candidates import CandidatePacket

EXPOSURE_DAYS = 7
ANSWERED_REVIEW_STATUSES = frozenset({"ok", "partial", "abstained"})


@dataclass(frozen=True)
class ShownItem:
    category: str
    source: str


@dataclass(frozen=True)
class ReviewExposure:
    """Distinct items shown to the review model on the window's UTC dates.

    ``published`` is ``None`` when the delivery record could not be read, so
    published counts are unknown rather than zero.
    """

    window: tuple[date, ...]
    items: Mapping[str, ShownItem]
    published: frozenset[str] | None
    reviewed_dates: frozenset[date]
    unanswered_dates: frozenset[date]
    unreadable_packets: int = 0

    def category_counts(self) -> dict[str, tuple[int, int | None]]:
        return _counts(self, lambda item: item.category)

    def source_counts(self) -> dict[str, tuple[int, int | None]]:
        return _counts(self, lambda item: item.source)


def exposure_window(today: date) -> tuple[date, ...]:
    return tuple(today - timedelta(days=offset) for offset in range(EXPOSURE_DAYS - 1, -1, -1))


def packet_answered(packet: CandidatePacket) -> bool:
    """A packet counts as shown only when at least one model gave a usable answer."""
    return packet.report is not None and any(
        review.status in ANSWERED_REVIEW_STATUSES for review in packet.report.reviews
    )


def packet_date(packet: CandidatePacket) -> date:
    return datetime.fromisoformat(packet.planned_at).astimezone(timezone.utc).date()


def _utc_date(timestamp: str) -> date | None:
    try:
        parsed = datetime.fromisoformat(timestamp)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).date()


def build_exposure(
    packets: Iterable[CandidatePacket],
    delivered: Mapping[str, str] | None,
    *,
    today: date,
    unreadable_packets: int = 0,
) -> ReviewExposure:
    """Count each item once; its latest shown category and source win."""
    window = exposure_window(today)
    in_window = [packet for packet in packets if window[0] <= packet_date(packet) <= window[-1]]
    in_window.sort(key=lambda packet: datetime.fromisoformat(packet.planned_at))
    items: dict[str, ShownItem] = {}
    reviewed: set[date] = set()
    attempted: set[date] = set()
    for packet in in_window:
        day = packet_date(packet)
        attempted.add(day)
        if not packet_answered(packet):
            continue
        reviewed.add(day)
        for item in packet.evidence.items:
            items[item.evidence_id] = ShownItem(category=item.category, source=item.source)
    published: frozenset[str] | None = None
    if delivered is not None:
        published = frozenset(
            identity for identity in items if identity in delivered and _utc_date(delivered[identity]) in window
        )
    return ReviewExposure(
        window=window,
        items=items,
        published=published,
        reviewed_dates=frozenset(reviewed),
        unanswered_dates=frozenset(attempted - reviewed),
        unreadable_packets=unreadable_packets,
    )


def _counts(exposure: ReviewExposure, key: Callable[[ShownItem], str]) -> dict[str, tuple[int, int | None]]:
    seen: dict[str, int] = {}
    published: dict[str, int] = {}
    for identity, item in exposure.items.items():
        name = key(item)
        seen[name] = seen.get(name, 0) + 1
        if exposure.published is not None and identity in exposure.published:
            published[name] = published.get(name, 0) + 1
    return {
        name: (count, None if exposure.published is None else published.get(name, 0)) for name, count in seen.items()
    }
