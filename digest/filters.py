"""Blocklist filtering for articles and content."""

from __future__ import annotations

import re
from functools import lru_cache

BLOCKLIST_MATCH_RULE = "whole-word-v1"
"""Version of the keyword matching rule; part of the candidate eligibility policy."""

_PREFIX_MARK = "*"


def is_blocked(text: str, blocklist: list[str]) -> bool:
    """Return True if *text* contains any keyword from *blocklist*.

    A keyword matches case-insensitively as a whole word or phrase, so
    ``sports`` blocks "Sports results" but not "esports". A keyword ending in
    ``*`` matches as a word prefix, so ``sport*`` also blocks "sportsman".
    Blank keywords are ignored. Returns False for an empty blocklist.
    """
    if not blocklist or not text:
        return False
    pattern = _pattern(tuple(blocklist))
    return pattern is not None and pattern.search(text) is not None


@lru_cache(maxsize=32)
def _pattern(blocklist: tuple[str, ...]) -> re.Pattern[str] | None:
    alternatives: list[str] = []
    for raw in blocklist:
        keyword = raw.strip()
        prefix = keyword.endswith(_PREFIX_MARK)
        keyword = keyword.rstrip(_PREFIX_MARK).strip()
        if not keyword:
            continue
        alternatives.append(rf"(?<!\w){re.escape(keyword)}" + ("" if prefix else r"(?!\w)"))
    if not alternatives:
        return None
    return re.compile("|".join(alternatives), re.IGNORECASE)
