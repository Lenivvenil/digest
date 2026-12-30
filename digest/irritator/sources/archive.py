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

from digest._sanitize import sanitize_article
from digest.adapters.storage.candidate_objects import recent_occurrences
from digest.domain.catalog.occurrences import SourceOccurrence
from digest.domain.investigation.signals import Signal
from digest.irritator.query_contract import lexical_atoms
from digest.irritator.sources import SourceUnavailableError, _register

logger = logging.getLogger(__name__)

ARCHIVE_HOURS = 72
_MAX_RESULTS = 10
_TERM = re.compile(r"\w+")
# Function words never count towards a match, so "the" and "of" cannot pair two unrelated items.
_STOPWORDS = frozenset(
    "a an and are as at be been but by for from has have how in into is it its new not of on or over "
    "says than that the their this to was were what when which who why will with after about more "
    "и в во не что он на я с со как а то все она так его но да ты к у же вы за бы по только ее мне "
    "было вот от меня еще нет о из ему теперь когда даже ну вдруг ли если уже или ни быть был него до "
    "вас нибудь опять уж вам ведь там потом себя ничего ей может они тут где есть надо ней для мы тебя "
    "их чем была сам чтоб без будто чего раз тоже себе под будет ж тогда кто этот того потому этого "
    "какой совсем ним здесь этом один почти мой тем чтобы нее сейчас были куда зачем всех никогда "
    "можно при наконец два об другой хоть после над больше тот через эти нас про всего них какая "
    "много разве три эту моя впрочем хорошо свою этой перед иногда лучше чуть том нельзя такой им "
    "более всегда конечно всю между".split()
)


def _terms(text: str) -> frozenset[str]:
    return frozenset(
        term for term in _TERM.findall(text.casefold().replace("ё", "е")) if len(term) > 1 and term not in _STOPWORDS
    )


def publisher_key(name: str) -> str:
    """Compare publisher names after the evidence sanitizer, by case and spacing only, never by aliases."""
    return " ".join(sanitize_article("", "", name)[2].casefold().split())


def host_key(url: str) -> str:
    """The link's host without a leading www., or empty when the URL has none."""
    try:
        host = (urlsplit(url).hostname or "").casefold()
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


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
    query: str,
    entries: Iterable[ArchiveEntry],
    excluded_publishers: frozenset[str],
    limit: int = _MAX_RESULTS,
    excluded_hosts: frozenset[str] = frozenset(),
) -> list[Signal]:
    """Rank by distinct shared content words, then recency; other publishers and hosts only.

    Stopwords never count. A query needs at least half of its content words, and at least
    two when it has two or more. This is a bounded lexical lead heuristic, not a relevance
    or independence judgment.
    """
    wanted = _terms(" ".join(atom.strip('"') for atom in lexical_atoms(query)))
    if not wanted:
        return []
    threshold = min(len(wanted), max(2, (len(wanted) + 1) // 2))
    scored: list[tuple[int, float, str, SourceOccurrence]] = []
    for entry in entries:
        item = entry.occurrence
        if (publisher_key(item.source) in excluded_publishers or not _usable_url(item.link)
                or host_key(item.link) in excluded_hosts):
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
        title, description, _ = sanitize_article(item.title, item.description, item.source)
        signals.append(Signal(link, title, description, "archive", item.published or "", float(overlap)))
        if len(signals) == limit:
            break
    return signals


@dataclass
class ArchiveSearch:
    """One run's archive context: loaded once, then shared by every routed query."""

    cache_dir: Path
    publishers: Iterable[str]
    now: datetime
    cited_urls: Iterable[str] = ()
    excluded_publishers: frozenset[str] = field(init=False)
    excluded_hosts: frozenset[str] = field(init=False)
    _entries: tuple[ArchiveEntry, ...] | None = field(default=None, init=False, repr=False)
    _unavailable: bool = field(default=False, init=False, repr=False)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False, repr=False)

    def __post_init__(self) -> None:
        self.excluded_publishers = frozenset(publisher_key(name) for name in self.publishers if name.strip())
        self.excluded_hosts = frozenset(host for host in map(host_key, self.cited_urls) if host)

    def load(self) -> tuple[ArchiveEntry, ...]:
        try:
            occurrences, skipped = recent_occurrences(self.cache_dir, self.now - timedelta(hours=ARCHIVE_HOURS))
        except (OSError, ValueError):
            raise SourceUnavailableError("Feed archive is unavailable.") from None
        if skipped:
            logger.warning("Skipped %d unreadable or undated feed archive records", skipped)
        return index_occurrences(occurrences)

    async def entries(self) -> tuple[ArchiveEntry, ...]:
        async with self._lock:
            if self._unavailable:
                raise SourceUnavailableError("Feed archive is unavailable.")
            if self._entries is None:
                try:
                    self._entries = await asyncio.to_thread(self.load)
                except SourceUnavailableError:
                    self._unavailable = True  # One failed load per run, not one per routed query.
                    raise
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
    return rank_archive(query, await archive.entries(), archive.excluded_publishers,
                        excluded_hosts=archive.excluded_hosts)
