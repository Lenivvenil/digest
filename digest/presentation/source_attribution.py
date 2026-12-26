"""Reviewed literal source notices applied only to publication copies."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from digest.domain.catalog.occurrences import occurrence_sha256 as _occurrence_sha256

if TYPE_CHECKING:
    from digest.domain.catalog.occurrences import SourceOccurrence
    from digest.domain.editorial.summaries import ArticleSummary


OGL_V3_URL = "https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/"

# Reviewed source-specific presentation notices, not source activation or inferred
# licensing facts. Match the exact feed URL; unfamiliar bindings need review.
SOURCE_CREDITS = {
    "https://www.england.nhs.uk/feed/": f"NHS England RSS feeds. Open Government Licence v3.0: {OGL_V3_URL}",
    "https://www.gov.uk/search/news-and-communications.atom?organisations%5B%5D=environment-agency": (
        f"Contains public sector information licensed under the Open Government Licence v3.0. {OGL_V3_URL}"
    ),
}

# Reviewed publisher and licence for each notice above, used only by the compact Telegram
# card (#346). The archive and frozen card keep the full notice text unchanged.
_SHORT_CREDITS = {
    SOURCE_CREDITS["https://www.england.nhs.uk/feed/"]: ("NHS England", "OGL v3.0", OGL_V3_URL),
    SOURCE_CREDITS[
        "https://www.gov.uk/search/news-and-communications.atom?organisations%5B%5D=environment-agency"
    ]: ("Environment Agency", "OGL v3.0", OGL_V3_URL),
}


@dataclass(frozen=True)
class ShortCredit:
    """A reviewed notice reduced to its publisher and licence name with the licence address."""

    publisher: str
    licence: str
    licence_url: str


def split_short_credit(summary: str) -> tuple[str, ShortCredit | None]:
    """Separate a trailing reviewed notice from a presented card body for compact rendering.

    Only the exact reviewed literals appended by ``attribute_source_card`` are recognized;
    any other text, including an edited notice, stays in the body unchanged.
    """
    for notice, (publisher, licence, url) in _SHORT_CREDITS.items():
        if summary == notice:
            return "", ShortCredit(publisher, licence, url)
        if summary.endswith("\n\n" + notice):
            return summary[: -len(notice) - 2], ShortCredit(publisher, licence, url)
    return summary, None


def supports_source_attribution(source_url: str) -> bool:
    """Whether this exact feed binding has a reviewed presentation notice."""
    return source_url in SOURCE_CREDITS


def attribute_source_card(
    card: ArticleSummary,
    occurrence: SourceOccurrence,
    occurrence_sha256: str,
) -> tuple[ArticleSummary, bool]:
    """Credit a supported exact feed on presentation only; validate frozen identity."""
    if (card.title, card.link, card.source, card.category) != (
        occurrence.title,
        occurrence.link,
        occurrence.source,
        occurrence.category,
    ) or occurrence_sha256 != _occurrence_sha256(occurrence):
        raise ValueError("Source attribution differs from the frozen article occurrence.")
    credit = SOURCE_CREDITS.get(occurrence.source_url)
    if credit is None:
        return card, False  # Other ordinary source presentation is unchanged.
    return replace(card, summary=f"{card.summary}\n\n{credit}"), True
