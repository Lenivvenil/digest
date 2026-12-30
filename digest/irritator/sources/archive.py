"""Local discovery leads from the reader's own recent feed archive.

No HTTP request starts here and no request budget is consumed. A returned item is a
lead from another publisher, never evidence by itself: the stage may read its address
through the plan's single external document read, and only that document can be ranked.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from digest.adapters.storage.candidate_objects import recent_occurrences
from digest.domain.catalog.occurrences import SourceOccurrence
from digest.domain.investigation.signals import Signal
from digest.irritator.query_contract import lexical_atoms
from digest.irritator.sources import SourceUnavailableError, _register

logger = logging.getLogger(__name__)

ARCHIVE_HOURS = 72
_MAX_RESULTS = 10
_TERM = re.compile(r"\w+")


def _terms(text: str) -> frozenset[str]:
    return frozenset(term for term in _TERM.findall(text.casefold()) if len(term) > 1)


def publisher_key(name: str) -> str:
    """Compare publisher names by case and spacing only, never by inferred aliases."""
    return " ".join(name.casefold().split())


def _usable_url(url: str) -> bool:
    try:
        parsed = urlsplit(url)
    except ValueError:
        return False
    return (len(url) <= 2048 and parsed.scheme in {"http", "https"} and bool(parsed.hostname)
            and parsed.username is None and parsed.password is None)


def _timestamp(published: str | None) -> float:
    try:
        instant = datetime.fromisoformat(published) if published else None
    except ValueError:
        return 0.0
    return instant.timestamp() if instant is not None and instant.tzinfo is not None else 0.0


@dataclass(frozen=True)
class ArchiveEntry:
    occurrence: SourceOccurrence
    terms: frozenset[str]
    timestamp: float


def index_occurrences(occurrences: Iterable[SourceOccurrence]) -> tuple[ArchiveEntry, ...]:
    return tuple(
        ArchiveEntry(item, _terms(f"{item.title} {item.description}"), _timestamp(item.published))
        for item in occurrences
    )


def rank_archive(
    query: str, entries: Iterable[ArchiveEntry], excluded_publishers: frozenset[str], limit: int = _MAX_RESULTS,
) -> list[Signal]:
    """Rank by distinct shared query words, then recency; other publishers only.

    A query of two or more words needs at least two shared words. This is a bounded
    lexical lead heuristic, not a relevance or independence judgment.
    """
    wanted = _terms(" ".join(atom.strip('"') for atom in lexical_atoms(query)))
    if not wanted:
        return []
    threshold = min(2, len(wanted))
    scored: list[tuple[int, float, str, SourceOccurrence]] = []
    for entry in entries:
        item = entry.occurrence
        if publisher_key(item.source) in excluded_publishers or not _usable_url(item.link):
            continue
        overlap = len(wanted & entry.terms)
        if overlap >= threshold:
            scored.append((overlap, entry.timestamp, item.link, item))
    scored.sort(key=lambda row: (-row[0], -row[1], row[2]))
    signals: list[Signal] = []
    seen: set[str] = set()
    for overlap, _, link, item in scored:
        if link in seen:
            continue
        seen.add(link)
        signals.append(Signal(link, item.title, item.description, "archive", item.published or "", float(overlap)))
        if len(signals) == limit:
            break
    return signals


@dataclass
class ArchiveSearch:
    """One run's archive context: loaded once, then shared by every routed query."""

    cache_dir: Path
    publishers: Iterable[str]
    now: datetime
    excluded_publishers: frozenset[str] = field(init=False)
    _entries: tuple[ArchiveEntry, ...] | None = field(default=None, init=False, repr=False)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False, repr=False)

    def __post_init__(self) -> None:
        self.excluded_publishers = frozenset(publisher_key(name) for name in self.publishers if name.strip())

    def load(self) -> tuple[ArchiveEntry, ...]:
        try:
            occurrences, skipped = recent_occurrences(self.cache_dir, self.now - timedelta(hours=ARCHIVE_HOURS))
        except FileNotFoundError:
            raise SourceUnavailableError("Feed archive is unavailable.") from None
        if skipped:
            logger.warning("Skipped %d unreadable or undated feed archive records", skipped)
        return index_occurrences(occurrences)

    async def entries(self) -> tuple[ArchiveEntry, ...]:
        async with self._lock:
            if self._entries is None:
                self._entries = await asyncio.to_thread(self.load)
            return self._entries


@_register("archive")
async def search_archive(
    query: str,
    config: Any,
    client: httpx.AsyncClient,
    *, archive: ArchiveSearch | None = None,
) -> list[Signal]:
    """Search recent feed items of other publishers; the client is never used."""
    lexical_atoms(query)
    if archive is None:
        raise SourceUnavailableError("Archive search requires its run context.")
    return rank_archive(query, await archive.entries(), archive.excluded_publishers)
