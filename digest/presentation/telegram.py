"""Pure Telegram copy, Markdown encoding, keyboards and lossless chunk coverage."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Any

from digest.domain.catalog.articles import article_hash
from digest.domain.delivery.outcomes import article_vote_token
from digest.domain.delivery.supplement import SupplementCoverage
from digest.presentation import publication_language, translated_overview_basis
from digest.presentation.source_attribution import split_short_credit
from digest.presentation.supplement import signal_text, split_supplement

if TYPE_CHECKING:
    from digest.domain.editorial.summaries import ArticleSummary
    from digest.domain.editorial.synthesis import EvidenceBinding, SynthesisResult
    from digest.irritator import IrritatorStatus
    from digest.irritator.evidence_stage import EvidenceIrritatorResult

# Static copy follows the configured presentation language, including canonical fallback.
_LABELS = {
    "en": {
        "feedback": (
            "Tap a vote button, then Start to send it. Processed on the next digest run; private owner chat only."
        ),
        "feedback_plain": "Votes are processed on digest runs; private owner chat only.",
        "fallback": "Or send /vote g {hash} (good) or /vote b {hash} (bad).",
        "feedback_links": "After voting, press Start; the vote counts in the next edition.",
        "credit": "Source: {publisher}, licence ",
        "vote_g": "👍 Useful",
        "vote_b": "👎 Not useful",
        "irritator": "Irritator",
    },
    "ru": {
        "feedback": (
            "Нажмите оценку, затем Start (Запустить), чтобы отправить голос. "
            "Учтём при следующем выпуске; только личный чат владельца."
        ),
        "feedback_plain": "Оценки обрабатываются при запусках дайджеста; только личный чат владельца.",
        "fallback": "Или отправьте /vote g {hash} (полезно) либо /vote b {hash} (неполезно).",
        "feedback_links": "После оценки нажмите Start, и голос учтётся в следующем выпуске.",
        "credit": "Источник: {publisher}, лицензия ",
        "vote_g": "👍 Полезно",
        "vote_b": "👎 Мимо",
        "irritator": "Раздражатор",
    },
}
_SPLIT_LIMIT = 3800
_BLOCK_SEPARATOR = "\n\n"
_VOTE_GAP = "\u00a0" * 3
_LINKABLE_URL = re.compile(r"https?://[^\s/?#\x00-\x1f\x7f]+[^\s\x00-\x1f\x7f]*")

# Private Use Area sentinels for safe markdown conversion
_BOLD_OPEN = "\ue000"
_BOLD_CLOSE = "\ue001"
_LINK_PH_OPEN = "\ue002"
_LINK_PH_CLOSE = "\ue003"


@dataclass
class _IssueArticleRange:
    start: int
    end: int
    full_hash: str
    source: str
    covering_chunks: tuple[int, ...] = ()


@dataclass
class _IssueChunk:
    text: str
    reply_markup: dict[str, Any] | None = None


@dataclass(frozen=True)
class SupplementPlacement:
    fragment_id: str
    text: str
    before_article: int


@dataclass(frozen=True)
class SynthesisPlacement:
    """Admitted optional text; no article, vote or supplementary identity."""

    text: str
    before_article: int


@dataclass(frozen=True)
class CompactPublication:
    chunks: list[_IssueChunk]
    articles: list[_IssueArticleRange]
    supplement: SupplementCoverage | None
    synthesis: tuple[int, ...] | None = None


def _labels(config: Any) -> dict[str, str]:
    language = publication_language(config)
    return _LABELS.get(language, _LABELS["en"])


def escape_markdownv2(text: str) -> str:
    """Escape special characters for Telegram MarkdownV2."""
    return re.sub(r"([\\_*\[\]()~`>#\+\-=|{}.!])", r"\\\1", text)


def escape_markdownv2_url(url: str) -> str:
    """Escape the destination of an inline MarkdownV2 link: only backslash and closing parenthesis."""
    return url.replace("\\", "\\\\").replace(")", "\\)")


def to_markdownv2(text: str) -> str:
    """Convert standard Markdown to Telegram MarkdownV2 format."""
    # 1. Protect links: [text](url) → sentinel placeholders
    links: list[tuple[str, str]] = []

    def _protect_link(m: re.Match[str]) -> str:
        link_text = escape_markdownv2(m.group(1))
        url = escape_markdownv2_url(m.group(2))
        links.append((link_text, url))
        return f"{_LINK_PH_OPEN}{len(links) - 1}{_LINK_PH_CLOSE}"

    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", _protect_link, text)

    # 2. Headings: ## Heading → *Heading* (bold)
    text = re.sub(
        r"^#{1,6}\s+(.+)$",
        lambda m: f"{_BOLD_OPEN}{m.group(1)}{_BOLD_CLOSE}",
        text,
        flags=re.MULTILINE,
    )

    # 3. Bold: **text** → sentinel bold
    text = re.sub(
        r"\*\*(.+?)\*\*",
        lambda m: f"{_BOLD_OPEN}{m.group(1)}{_BOLD_CLOSE}",
        text,
    )

    # 4. Escape remaining special chars
    text = escape_markdownv2(text)

    # 5. Restore bold sentinels → MarkdownV2 bold
    text = text.replace(escape_markdownv2(_BOLD_OPEN), "*")
    text = text.replace(escape_markdownv2(_BOLD_CLOSE), "*")
    text = text.replace(_BOLD_OPEN, "*")
    text = text.replace(_BOLD_CLOSE, "*")

    # 6. Restore link sentinels
    def _restore_link(m: re.Match[str]) -> str:
        idx = int(m.group(1))
        lt, url = links[idx]
        return f"[{lt}]({url})"

    # Clean escaped sentinels first
    text = text.replace(escape_markdownv2(_LINK_PH_OPEN), _LINK_PH_OPEN)
    text = text.replace(escape_markdownv2(_LINK_PH_CLOSE), _LINK_PH_CLOSE)
    text = re.sub(
        f"{re.escape(_LINK_PH_OPEN)}(\\d+){re.escape(_LINK_PH_CLOSE)}",
        _restore_link,
        text,
    )

    return text


def split_message(text: str, max_len: int = _SPLIT_LIMIT) -> list[str]:
    """Split text into chunks at paragraph boundaries."""
    if len(text) <= max_len:
        return [text]

    chunks: list[str] = []
    current = ""

    for paragraph in text.split("\n\n"):
        candidate = f"{current}\n\n{paragraph}" if current else paragraph
        if len(candidate) <= max_len:
            current = candidate
        else:
            if current:
                chunks.append(current)
                current = ""
            # If single paragraph too long, split by newlines
            if len(paragraph) > max_len:
                for line in paragraph.split("\n"):
                    if current and len(current) + len(line) + 1 <= max_len:
                        current = f"{current}\n{line}"
                    else:
                        if current:
                            chunks.append(current)
                        # Hard split if single line too long
                        while len(line) > max_len:
                            split_at = max_len
                            while split_at > 0 and line[split_at - 1] == "\\":
                                split_at -= 1
                            if split_at == 0:
                                split_at = max_len
                            chunks.append(line[:split_at])
                            line = line[split_at:]
                        current = line
            else:
                current = paragraph

    if current:
        chunks.append(current)

    return chunks or [text]


def render_article_card(
    title: str,
    link: str,
    source: str,
    category: str,
    summary: str,
    config: Any,
) -> _IssueChunk:
    """Render the existing card copy and optional deep-link vote keyboard."""
    vote_token = article_vote_token(article_hash(title, link), "full32")
    title_esc = escape_markdownv2(title)
    url_esc = escape_markdownv2_url(link)
    source_esc = escape_markdownv2(source)
    cat_esc = escape_markdownv2(category)
    summary_esc = escape_markdownv2(summary)

    labels = _labels(config)
    username = getattr(config.telegram, "bot_username", "")
    notice = labels["feedback"] if username else labels["feedback_plain"]
    async_note = escape_markdownv2(notice + "\n" + labels["fallback"].format(hash=vote_token))
    text = f"[{title_esc}]({url_esc})\n\n{summary_esc}\n\n*{source_esc}* \u00b7 _{cat_esc}_\n_{async_note}_"

    keyboard: dict[str, Any] | None = (
        {
            "inline_keyboard": [
                [
                    {"text": "\U0001f44d", "url": f"https://t.me/{username}?start=vote_g_{vote_token}"},
                    {"text": "\U0001f44e", "url": f"https://t.me/{username}?start=vote_b_{vote_token}"},
                ]
            ]
        }
        if username
        else None
    )

    return _IssueChunk(text, keyboard)


def render_compact_issue(
    articles: list[ArticleSummary],
    config: Any,
    notice: str,
) -> tuple[list[_IssueChunk], list[_IssueArticleRange]]:
    publication = render_compact_publication(articles, config, notice)
    return publication.chunks, publication.articles


@dataclass(frozen=True)
class _CompactBlock:
    """One delivery unit: plain ``body`` text between encoded ``head`` and ``tail`` markup.

    Only the body may be cut; the head stays in the first message and the tail in the last.
    """

    body: str
    head: str = ""
    tail: str = ""


def _units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def _card_block(article: ArticleSummary, full_hash: str, username: str, labels: dict[str, str]) -> _CompactBlock:
    """Bold linked title, italic category/source line, plain body, then the card's own votes."""
    visible = article.title if article.title.strip() else article.link
    if not visible:
        raise ValueError("Compact card has neither a title nor a link.")
    title = escape_markdownv2(visible)
    head = [f"*[{title}]({escape_markdownv2_url(article.link)})*"]
    if not _LINKABLE_URL.fullmatch(article.link):
        # Telegram may reject an inline link to an unusual address; keep it visible as plain text.
        head = [f"*{title}*"] + ([escape_markdownv2(article.link)] if article.link and visible != article.link else [])
    byline = " \u00b7 ".join(part for part in (article.category, article.source) if part.strip())
    if byline:
        head.append(f"_{escape_markdownv2(byline)}_")
    token = article_vote_token(full_hash, "full32")
    body, credit = split_short_credit(article.summary)
    # A reviewed licence notice becomes one short line with the licence as a link (#346);
    # it sits with the votes, so it is never cut away from the card's last message.
    credit_line = (
        escape_markdownv2(labels["credit"].format(publisher=credit.publisher))
        + f"[{escape_markdownv2(credit.licence)}]({escape_markdownv2_url(credit.licence_url)})\n"
        if credit is not None
        else ""
    )
    if username:
        votes = _VOTE_GAP.join(
            f"[{escape_markdownv2(labels['vote_' + kind])}]"
            f"({escape_markdownv2_url(f'https://t.me/{username}?start=vote_{kind}_{token}')})"
            for kind in ("g", "b")
        )
    else:
        votes = escape_markdownv2(f"[{token}]")
    heading = "\n".join(head)
    return _CompactBlock(body, heading + "\n" if body else heading, "\n" + credit_line + votes)


def _compact_reader_notice(notice: str, config: Any) -> str:
    """Leave the successful machine-translation notice to the archive (#346).

    Only the exact fixed copy of a ``translated`` result is removed, with the lead that
    accompanies it alone; the failure notice and any other text stay in the message.
    """
    if not notice or not getattr(getattr(config, "translation", None), "enabled", False):
        return notice
    from digest.translation import TranslationResult

    language = publication_language(config)
    translated = TranslationResult({}, "translated").notice_for(language)
    if notice in (translated, translated_overview_basis(language) + translated):
        return ""
    if notice.endswith(_BLOCK_SEPARATOR + translated):
        return notice[: -len(_BLOCK_SEPARATOR + translated)]
    return notice


def _pack_blocks(
    blocks: Sequence[_CompactBlock], limit: int,
) -> tuple[list[str], list[tuple[int, ...]], list[tuple[int, int]]]:
    """Fill messages with whole blocks; only an oversize block's body is cut.

    Separators trail the preceding message, so joining all messages reproduces the
    whole encoded issue exactly. Each message reserves room for that separator.
    Returns the messages, each block's covering message indices and its encoded span.
    """
    capacity = limit - len(_BLOCK_SEPARATOR)
    messages: list[str] = []
    coverage: list[tuple[int, ...]] = []
    spans: list[tuple[int, int]] = []
    joined = 0
    for block in blocks:
        whole = block.head + escape_markdownv2(block.body) + block.tail
        if messages:
            joined += len(_BLOCK_SEPARATOR)
        if messages and _units(messages[-1] + _BLOCK_SEPARATOR + whole) <= capacity:
            messages[-1] += _BLOCK_SEPARATOR + whole
            coverage.append((len(messages) - 1,))
        else:
            if messages:
                messages[-1] += _BLOCK_SEPARATOR
            if _units(whole) <= capacity:
                pieces = [whole]
            else:
                budget = capacity - _units(block.head) - _units(block.tail)
                if budget < 4:
                    raise ValueError("Compact card title or URL exceeds the Telegram message budget with its votes.")
                pieces = split_supplement(block.body, escape_markdownv2, budget)
                pieces[0] = block.head + pieces[0]
                pieces[-1] += block.tail
            first = len(messages)
            messages.extend(pieces)
            coverage.append(tuple(range(first, len(messages))))
        spans.append((joined, joined + len(whole)))
        joined += len(whole)
    return messages, coverage, spans


def render_compact_publication(
    articles: list[ArticleSummary],
    config: Any,
    notice: str,
    supplement: SupplementPlacement | None = None,
    *,
    synthesis: SynthesisPlacement | None = None,
) -> CompactPublication:
    """Prepare every message and map each card, comparison and supplement to its messages before dispatch.

    Cards are MarkdownV2 blocks with their vote links inside the text; there is no
    reply keyboard. Comparison, supplement and footer stay plain escaped text.
    """
    username = getattr(config.telegram, "bot_username", "")
    labels = _labels(config)
    blocks: list[_CompactBlock] = []
    ranges: list[_IssueArticleRange] = []
    card_blocks: list[int] = []
    supplement_block = synthesis_block = None

    if supplement is not None and not 0 <= supplement.before_article <= len(articles):
        raise ValueError("Invalid supplement publication position.")
    if synthesis is not None and not 0 <= synthesis.before_article <= len(articles):
        raise ValueError("Invalid synthesis publication position.")
    for index in range(len(articles) + 1):
        if synthesis is not None and synthesis.before_article == index:
            synthesis_block = len(blocks)
            blocks.append(_CompactBlock(synthesis.text))
        if supplement is not None and supplement.before_article == index:
            supplement_block = len(blocks)
            blocks.append(_CompactBlock(supplement.text))
        if index == len(articles):
            break
        article = articles[index]
        full_hash = article_hash(article.title, article.link)
        card_blocks.append(len(blocks))
        blocks.append(_card_block(article, full_hash, username, labels))
        ranges.append(_IssueArticleRange(0, 0, full_hash, article.source))

    notice = _compact_reader_notice(notice, config)
    footer = [notice] if notice else []
    if articles:
        if username:
            footer.append(labels["feedback_links"])
        else:
            footer.extend([labels["feedback_plain"], labels["fallback"].format(hash="HASH")])
    if footer:
        blocks.append(_CompactBlock("\n".join(footer)))
    messages, coverage, spans = _pack_blocks(blocks, _SPLIT_LIMIT)
    chunks = [_IssueChunk(text) for text in messages]
    for article_range, block_index in zip(ranges, card_blocks, strict=True):
        article_range.start, article_range.end = spans[block_index]
        article_range.covering_chunks = coverage[block_index]
    supplement_coverage = None
    if supplement is not None:
        assert supplement_block is not None
        supplement_coverage = SupplementCoverage(supplement.fragment_id, coverage[supplement_block])
    synthesis_coverage = coverage[synthesis_block] if synthesis_block is not None else None
    return CompactPublication(chunks, ranges, supplement_coverage, synthesis_coverage)


def synthesis_text(result: SynthesisResult, bindings: Sequence[EvidenceBinding]) -> str:
    """Show source-attributed observations; retain complete source evidence in reports.

    Revalidate result IDs/hashes, excerpts and order against caller-supplied bindings.
    The caller still owns provenance of source names/URLs in those retained bindings;
    this does not establish factual entailment or faithful Russian prose.
    """
    from digest.domain.editorial.synthesis import validate_result
    from digest.translation import protected_content_equal

    validate_result(
        result, result.publication_language, tuple(bindings),
        partial(protected_content_equal, target_language=result.publication_language),
    )
    comparison = result.comparison
    if comparison is None:
        raise ValueError("Synthesis presentation requires a comparison.")
    russian = result.publication_language == "ru"
    prose = comparison.presentation if russian else comparison.canonical
    if prose is None:
        raise ValueError("Synthesis presentation is missing its selected language.")
    by_id = {binding.evidence.evidence_id: binding for binding in bindings}
    observations = []
    for support in comparison.supports:
        binding = by_id[support.evidence_id]
        observation = support.presentation_observation if russian else support.canonical_observation
        if observation is None:
            raise ValueError("Synthesis observation is missing its selected language.")
        observations.append((binding.source, binding.evidence.url, observation))
    return comparison_text(result.publication_language, observations, prose.interpretation, prose.qualification)


def comparison_text(
    language: str,
    observations: Sequence[tuple[str, str, str]],
    interpretation: str,
    qualification: str | None,
) -> str:
    """Format already admitted native/provider prose without inventing provenance."""
    russian = language == "ru"
    lines = ["Сопоставление выбранных материалов" if russian else "Comparison of selected items"]
    for source, url, observation in observations:
        lines.extend([f"{source}: {observation}", url])
    label = "Сопоставление" if russian else "Interpretation"
    lines.append(f"{label}: {interpretation}")
    if qualification is not None:
        lines.append(qualification)
    text = "\n".join(lines)
    if len(escape_markdownv2(text).encode("utf-16-le")) // 2 > 1000:
        raise ValueError("Synthesis block exceeds the 1000-unit Telegram presentation budget.")
    return text


def render_counter_signals(
    ranked_signals: list[Any],
    config: Any,
    irritator_status: IrritatorStatus | None = None,
) -> tuple[list[str], bool]:
    """Render a legacy supplement and its existing notification policy."""
    if not ranked_signals:
        if irritator_status is None:
            return [], False
        prefix = f"💢 {_labels(config)['irritator']}: "
        return (split_supplement(prefix + irritator_status.text, escape_markdownv2), irritator_status.level != "error")

    labels = _labels(config)
    language = publication_language(config)
    text = "\n\n".join(
        [
            f"💢🔥 {labels['irritator'].upper()} 🔥💢",
            *(signal_text(ranked, language) for ranked in ranked_signals),
        ]
    )
    if irritator_status is not None:
        text += f"\n\nIrritator status: {irritator_status.level} — {irritator_status.text}"
    return split_supplement(text, escape_markdownv2), False


def _coverage_notice(full_source: bool, russian: bool) -> str:
    if full_source:
        return (
            "Охват ограничен выбранными отрывками полных статей; это не независимая проверка всех утверждений."
            if russian
            else "Limited coverage; selected full-source passages, not verification of every claim."
        )
    return (
        "Охват ограничен; RSS-выдержки, не полные статьи."
        if russian
        else "Limited coverage; RSS excerpts, not full articles."
    )


def render_post_delivery_supplement(
    result: EvidenceIrritatorResult,
    config: Any,
    *,
    full_source: bool,
    notice: str = "",
) -> list[str]:
    """Render the bounded post-delivery supplement without transport or state access."""
    russian = publication_language(config) == "ru"
    header = (
        "Ирритатор: отдельная проверка одного нарратива" if russian else "Irritator: separate check of one narrative"
    )
    outcome = {
        "complete": "проверка выполнена",
        "empty": "проверка выполнена, контрсигналов не найдено",
        "incomplete": "проверка неполная",
        "error": "проверка не выполнена",
    }
    status = outcome.get(result.status, "проверка неполная") if russian else result.status
    lines = [header, status, _coverage_notice(full_source, russian)]
    if result.narratives:
        label = "Проверяем: " if russian else "Narrative checked: "
        lines.extend(label + narrative.claim for narrative in result.narratives)
    lines.extend(signal_text(ranked, publication_language(config)) for ranked in result.ranked_signals)
    if notice:
        lines.append(notice)
    return split_supplement("\n\n".join(lines), escape_markdownv2)
