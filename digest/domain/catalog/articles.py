"""Article identity and feed-independent catalog values."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass
class Article:
    title: str
    link: str
    description: str
    source: str
    category: str
    pub_date: datetime | None


def article_hash(title: str, link: str) -> str:
    return hashlib.md5(f"{title}|{link}".encode(), usedforsecurity=False).hexdigest()


FUTURE_PUBLICATION_TOLERANCE = timedelta(hours=24)
"""How far a feed date may run ahead of the checking instant and still count.

Feed dates without a zone are read as UTC, so a local time can look up to 14 hours
early; a day also covers clock skew. A later date is an event or registration time,
not a publication time.
"""


def is_future_dated(pub_date: datetime | None, instant: datetime) -> bool:
    """True when *pub_date* is later than *instant* plus the tolerance; undated is never future."""
    return pub_date is not None and pub_date > instant + FUTURE_PUBLICATION_TOLERANCE
