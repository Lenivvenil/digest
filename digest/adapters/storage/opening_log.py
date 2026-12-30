"""Per-edition record of the opening place, read only by /bubble (#333).

Optional diagnostics: a write failure never blocks preparation, and an absent or damaged
file reads as no record. One entry per UTC publication date; a later decision on the
same date replaces the earlier one, so the record holds the final decision.
"""

from __future__ import annotations

import json
import logging
from datetime import date
from pathlib import Path

logger = logging.getLogger(__name__)

OPENING_LOG = "opening_log.json"
KEEP_DATES = 14
OUTCOMES = frozenset({"filled", "held", "no_overflow", "counts_unknown", "unavailable"})


def load_opening_log(cache_dir: str | Path) -> dict[str, tuple[str, str | None]]:
    """Return ``{iso_date: (outcome, category)}``; empty when absent or unreadable."""
    path = Path(cache_dir) / OPENING_LOG
    try:
        if not path.exists():
            return {}
        raw = json.loads(path.read_text(encoding="utf-8"))
        entries = raw.get("entries") if isinstance(raw, dict) and raw.get("schema_version") == 1 else None
        if not isinstance(entries, dict):
            raise ValueError("unexpected shape")
        result: dict[str, tuple[str, str | None]] = {}
        for day, entry in entries.items():
            date.fromisoformat(day)
            outcome, category = entry.get("outcome"), entry.get("category")
            if outcome not in OUTCOMES or not (category is None or isinstance(category, str)):
                raise ValueError("unexpected entry")
            result[day] = (outcome, category)
        return result
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        logger.warning("Opening place record unreadable (%s)", type(exc).__name__)
        return {}


def record_opening(cache_dir: str | Path, day: date, outcome: str, category: str | None) -> None:
    """Store one date's final decision and keep the latest ``KEEP_DATES`` dates."""
    from digest._util import atomic_json_write

    if outcome not in OUTCOMES:
        raise ValueError(f"Unknown opening outcome: {outcome}")
    entries = {d: {"outcome": o, "category": c} for d, (o, c) in load_opening_log(cache_dir).items()}
    entries[day.isoformat()] = {"outcome": outcome, "category": category[:200] if category else None}
    kept = dict(sorted(entries.items())[-KEEP_DATES:])
    path = Path(cache_dir) / OPENING_LOG
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_json_write(path, {"schema_version": 1, "entries": kept})
