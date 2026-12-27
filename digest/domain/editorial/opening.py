"""One opening place per edition for the category the reader saw least (#333).

The place is filled only from the review's own valid selections in this edition. When
the model selected more items than publication capacity, the best overflow selection
from the category with the fewest published cards over the exposure window replaces the
weakest (last) main card, but only when its category has strictly fewer published cards
than every category already on the main cards. Otherwise nothing changes: no weak item is forced
in, no field is added to the model request and never more than one card moves.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class OpeningDecision:
    """What the opening place did in one edition; diagnostics and the card order only."""

    outcome: str  # filled | held | no_overflow | counts_unknown | unavailable
    promote: str | None = None
    category: str | None = None
    displaced_category: str | None = None


def _rank(category: str, counts: Mapping[str, tuple[int, int | None]]) -> tuple[int, int]:
    """Fewer published cards first; on a tie, the category shown more often."""
    seen, published = counts.get(category, (0, 0))
    return (published or 0, -seen)


def decide_opening(
    selections: Sequence[tuple[str, str]],
    counts: Mapping[str, tuple[int, int | None]] | None,
    capacity: int,
) -> OpeningDecision:
    """*selections* are (evidence_id, category) in review priority order."""
    if counts is None or any(published is None for _, published in counts.values()):
        return OpeningDecision("counts_unknown")
    main, overflow = list(selections[:capacity]), list(selections[capacity:])
    if not overflow or not main:
        return OpeningDecision("no_overflow")
    best = min(overflow, key=lambda item: _rank(item[1], counts))
    held = min(main, key=lambda item: _rank(item[1], counts))
    # Only fewer published cards justify a move; the shown-more tie-break picks, never displaces.
    if _rank(best[1], counts)[0] >= _rank(held[1], counts)[0]:
        return OpeningDecision("held", category=held[1])
    return OpeningDecision("filled", best[0], best[1], main[-1][1])
