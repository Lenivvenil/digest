"""Bounded, technical RSS/Atom validation for source discovery proposals.

Validation says only that an endpoint safely returned a feed, not whether its
articles or publisher are useful. No entries are required for an empty feed.
"""

from __future__ import annotations

import asyncio
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import feedparser
import httpx

from digest.adapters.http.public_fetch import PublicFetchError, UnsafePublicURL, fetch_public

MAX_FEED_BYTES = 2 * 1024 * 1024
MAX_FEED_REDIRECTS = 3
FEED_VALIDATION_SECONDS = 15.0
_ATOM_NAMESPACES = {"http://www.w3.org/2005/Atom", "http://purl.org/atom/ns#"}
_HTML_TYPES = {"text/html", "application/xhtml+xml"}
_FEED_LINK_TYPES = {"application/rss+xml", "application/atom+xml"}
_RSS_NAMESPACES = {"http://purl.org/rss/1.0/", "http://my.netscape.com/rdf/simple/0.9/"}


class FeedValidationError(ValueError):
    """The endpoint could not be technically verified as a safe RSS/Atom feed.

    *page* and *page_url* carry an HTML body the endpoint returned instead of a feed,
    and *missing_at* the final URL that answered 404 or 410, so a caller may look for
    the site's own feed link. Neither is set for any other failure.
    """

    def __init__(
        self, message: str, *, page: bytes | None = None, page_url: str | None = None,
        missing_at: str | None = None,
    ) -> None:
        super().__init__(message)
        self.page = page
        self.page_url = page_url
        self.missing_at = missing_at


class FeedValidationTimeout(FeedValidationError):
    """Feed validation exceeded its time budget; source quality is unknown."""


def _check_feed_bytes(raw: bytes) -> None:
    """Require a real, well-formed feed root, including feeds with zero entries."""
    try:
        root = ET.fromstring(raw)
    except (ET.ParseError, LookupError, ValueError) as exc:
        raise FeedValidationError("Feed response is not well-formed XML.") from exc
    is_rss = root.tag == "rss" and root.find("channel") is not None
    is_atom = root.tag in {f"{{{namespace}}}feed" for namespace in _ATOM_NAMESPACES}
    is_rdf = root.tag == "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}RDF" and any(
        root.find(f"{{{namespace}}}channel") is not None for namespace in _RSS_NAMESPACES
    )
    if not (is_rss or is_atom or is_rdf):
        raise FeedValidationError("Feed response is not an RSS or Atom document.")
    parsed = feedparser.parse(raw)
    if parsed.get("bozo") or not str(parsed.get("version", "")).startswith(("rss", "atom")):
        raise FeedValidationError("Feed response could not be parsed as RSS or Atom.")


async def validate_feed_url(url: str) -> str:
    """Return the final safe feed URL or raise a technical validation exception.

    One aggregate 15-second deadline covers public acquisition and parsing.
    Both raw and decoded bodies are capped at 2 MiB. Timing out cannot stop
    an already running DNS or parser thread. There are no retries.
    """
    try:
        async with asyncio.timeout(FEED_VALIDATION_SECONDS):
            response = await fetch_public(
                url, timeout=FEED_VALIDATION_SECONDS, max_bytes=MAX_FEED_BYTES,
                max_redirects=MAX_FEED_REDIRECTS,
            )
            if response.status_code in {404, 410}:
                raise FeedValidationError("Feed endpoint was not found.", missing_at=response.url)
            response.raise_for_status()
            media_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            if media_type in _HTML_TYPES:
                raise FeedValidationError(
                    "Feed endpoint returned HTML.", page=response.content, page_url=response.url,
                )
            await asyncio.to_thread(_check_feed_bytes, response.content)
            return response.url
    except (TimeoutError, httpx.TimeoutException) as exc:
        raise FeedValidationTimeout("Feed validation timed out.") from exc
    except UnsafePublicURL as exc:
        raise FeedValidationError("Feed URL failed public-address safety validation.") from exc
    except PublicFetchError as exc:
        messages = {
            "oversized_body": "Feed response exceeded the 2 MiB limit.",
            "oversized_or_invalid_content_length": "Feed response has an invalid or oversized 2 MiB Content-Length.",
            "clipped_http_body": "Feed response body is incomplete.",
            "redirect_limit_or_missing_target": "Feed exceeded the redirect limit or has no destination.",
            "unsupported_content_encoding": "Feed response uses an unsupported content encoding.",
            "invalid_content_encoding": "Feed response has an invalid or incomplete content encoding.",
        }
        raise FeedValidationError(messages.get(str(exc), "Feed endpoint could not be fetched safely.")) from exc
    except (httpx.HTTPError, httpx.InvalidURL, OSError, UnicodeError) as exc:
        raise FeedValidationError("Feed endpoint could not be fetched safely.") from exc


class _FeedLinkParser(HTMLParser):
    """Find the first ``<link rel="alternate">`` that announces an RSS or Atom feed."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.href: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.href is not None or tag != "link":
            return
        values = {name: (value or "") for name, value in attrs}
        rel = values.get("rel", "").lower().split()
        kind = values.get("type", "").split(";", 1)[0].strip().lower()
        href = values.get("href", "").strip()
        if "alternate" in rel and kind in _FEED_LINK_TYPES and href:
            self.href = href


def feed_link(page: bytes, page_url: str) -> str | None:
    """The absolute http(s) URL of a page's first announced feed, if any."""
    parser = _FeedLinkParser()
    try:
        parser.feed(page.decode("utf-8", errors="replace"))
        parser.close()
    except (AssertionError, ValueError):
        return None
    if parser.href is None:
        return None
    link = urljoin(page_url, parser.href)
    return link if urlsplit(link).scheme in {"http", "https"} else None


async def _site_page(missing_at: str) -> tuple[bytes, str] | None:
    """The site's home page as HTML, or None when it is not an HTML page."""
    parts = urlsplit(missing_at)
    root = f"{parts.scheme}://{parts.netloc}/"
    if root == missing_at:
        return None
    try:
        async with asyncio.timeout(FEED_VALIDATION_SECONDS):
            response = await fetch_public(
                root, timeout=FEED_VALIDATION_SECONDS, max_bytes=MAX_FEED_BYTES,
                max_redirects=MAX_FEED_REDIRECTS,
            )
    except (TimeoutError, httpx.HTTPError, httpx.InvalidURL, PublicFetchError, OSError, UnicodeError):
        return None
    media_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if response.status_code != 200 or media_type not in _HTML_TYPES:
        return None
    return response.content, response.url


async def discover_feed_url(url: str) -> str:
    """Validate a suggested feed, or the one feed its site announces.

    When the suggested URL is an HTML page, its first RSS/Atom ``<link rel="alternate">``
    is validated instead. When it answers 404 or 410, the site's home page is read for
    that link. There is no recursion: at most two extra public fetches, each under the
    same safety, size and 15-second limits, so a suggestion takes 45 seconds at most.
    The original error stands when no link is found; a found link that fails raises
    its own validation error.
    """
    try:
        return await validate_feed_url(url)
    except FeedValidationError as exc:
        original = exc
    if original.page is not None and original.page_url is not None:
        found: tuple[bytes, str] | None = (original.page, original.page_url)
    elif original.missing_at is not None:
        found = await _site_page(original.missing_at)
    else:
        raise original
    link = None
    if found is not None:
        try:
            # A large malformed page can take seconds to parse, so keep it off the event loop.
            async with asyncio.timeout(FEED_VALIDATION_SECONDS):
                link = await asyncio.to_thread(feed_link, *found)
        except TimeoutError:
            link = None
    if link is None or link == url:
        raise original
    return await validate_feed_url(link)
