"""Pure RSS review attribution, publication cards and Markdown rendering."""

from __future__ import annotations

import string
from dataclasses import replace
from datetime import date, datetime, timezone

from digest.domain.catalog.articles import Article, article_hash
from digest.domain.editorial.attempts import ResolvedReview
from digest.domain.editorial.evidence import ordered_unique_articles
from digest.domain.editorial.reviews import BlindReviewReport
from digest.domain.editorial.summaries import ArticleSummary
from digest.presentation.supplement import reader_date


def literal_article_title(title: str) -> str:
    """Represent a source title as one literal Markdown link label."""
    return "".join("\\" + char if char in string.punctuation else char for char in " ".join(title.split()))


def primary_notice(result: ResolvedReview, language: str) -> str:
    """Deterministic attribution, usable once for an entire compact issue."""
    primary = result.chosen.review
    label = "Мнение модели" if language == "ru" else "Model view"
    label += f" ({primary.provider}/{primary.model})"
    if result.report.status != "complete":
        label += "; независимое сравнение не завершено" if language == "ru" else "; independent comparison incomplete"
    return label


def primary_cards(
    result: ResolvedReview, articles_by_category: dict[str, list[Article]], language: str,
    *, include_attribution: bool = True, max_cards: int | None = None, exclude_ids: frozenset[str] = frozenset(),
    promote: str | None = None,
) -> list[ArticleSummary]:
    """Apply publication capacity in review order without trimming the saved review.

    *promote* is an overflow selection that takes the last place within capacity (#333);
    an ID already within capacity, excluded or unknown changes nothing.
    """
    if max_cards is not None and (type(max_cards) is not int or max_cards < 1):
        raise ValueError("Publication card limit must be a positive integer.")
    originals = ordered_unique_articles(articles_by_category)
    if result.outcome != "selected":
        return []
    label = primary_notice(result, language)
    cards = []
    selections = [selection for selection in result.selections if selection.evidence_id not in exclude_ids]
    shown = selections[:max_cards]
    if max_cards is not None and promote is not None and promote not in {item.evidence_id for item in shown}:
        overflow = [item for item in selections[max_cards:] if item.evidence_id == promote]
        if overflow and shown:
            shown = shown[:-1] + overflow[:1]
    for selection in shown:
        article = originals[selection.evidence_id]
        summary = f"{label}: {selection.reason}" if include_attribution else selection.reason
        cards.append(ArticleSummary(article.title, article.link, article.source, article.category, summary))
    return cards


def future_feed_date_cards(
    cards: list[ArticleSummary],
    report: BlindReviewReport | None,
    publication_date: date,
    language: str,
) -> list[ArticleSummary]:
    """Copy presented main cards with known future feed times, never infer event dates."""
    evidence = {item.evidence_id: item for item in report.evidence.items} if report is not None else {}
    presented = [replace(card) for card in cards]
    for card in presented:
        item = evidence.get(article_hash(card.title, card.link))
        if item is None or item.published is None:
            continue
        try:
            published = datetime.fromisoformat(item.published)
            if published.tzinfo is None:
                continue
            published = published.astimezone(timezone.utc)
        except (ValueError, OverflowError):
            continue
        if published.date() <= publication_date:
            continue
        notice = (
            f"Дата в ленте источника (UTC): {reader_date(published.isoformat(), language)}; "
            f"позже даты выпуска ({reader_date(publication_date.isoformat(), language)})."
            if language == "ru"
            else f"Source feed date (UTC): {reader_date(published.isoformat(), language)}; "
            f"later than this edition’s date ({reader_date(publication_date.isoformat(), language)})."
        )
        card.summary = f"{notice} {card.summary}"
    return presented


def render_review(report: BlindReviewReport) -> str:
    evidence = {item.evidence_id: item for item in report.evidence.items}
    lines = ["\n\n## Independent Blind Review", f"Status: {report.status}",
             "Same RSS excerpts; model opinions, not verified full-article conclusions.",
             f"Evidence: {report.evidence.bundle_id}; omitted articles: {report.evidence.omitted_articles}"]
    if report.selection_overlap is not None:
        lines.append(f"Selection overlap: {report.selection_overlap:.0%} (not factual agreement)")
    lines.append(f"Third-model decision: {report.third_model_reason}")
    for review in report.reviews:
        allowance_exhausted = review.error == "new_slot_allowance_exhausted" and review.attempted_at is None
        lines.append(f"\n### {review.slot}: {review.provider}/{review.model} — {review.status}")
        resolved_model = "not requested" if allowance_exhausted else review.resolved_model or "not reported by provider"
        lines.append(f"Resolved model: {resolved_model}")
        provenance = "reused checkpoint" if review.reused_from_checkpoint else "new attempt"
        if review.error == "pending_independent_review" and review.attempted_at is None:
            provenance = "pending independent review (not attempted)"
        elif allowance_exhausted:
            provenance = "request allowance exhausted (not attempted)"
        lines.append(f"Provenance: {provenance}; attempted: {review.attempted_at or 'not recorded'}; "
                     f"generated: {review.generated_at or 'not recorded'}")
        for selection in review.selections:
            item = evidence[selection.evidence_id]
            lines.append(
                f"- [{literal_article_title(item.title)}]({item.url}): {selection.reason} "
                f"(confidence: {selection.confidence})"
            )
            lines.append(f"  Evidence excerpt: {selection.quote}")
            if selection.typography_normalized:
                lines.append("  Quote provenance: hyphen/space typography aligned to exact supplied source text.")
        lines.extend(f"- Limitation: {limitation}" for limitation in review.limitations)
        for rejected in review.rejected_items:
            lines.append(f"- Rejected selection {rejected.index}: {rejected.reason}")
        if review.error:
            label = "Partial review validation" if review.status == "partial" else "Review unavailable"
            if allowance_exhausted:
                label = "Review not attempted"
            lines.append(f"- {label}: {review.error}")
    return "\n".join(lines)
