"""Render the existing source and feedback snapshot at an observed time."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from digest.domain.catalog.source_rules import recent_source_inclusions, source_inclusion_evenness
from digest.domain.catalog.sources import SourceStateStore, SourceStats
from digest.domain.editorial.exposure import ReviewExposure
from digest.domain.feedback.values import ArticleFeedback, FeedbackStore

REPORT_CHAR_LIMIT = 4096  # Telegram sendMessage text limit.
RATIO_SOURCES = 5
SHARE_SOURCES = 3
NO_VOTE_NAMES = 15


def compute_bubble_report(
    feedback_store: FeedbackStore,
    source_stats: dict[str, SourceStats],
    source_state: SourceStateStore,
    category_map: dict[str, str] | None = None,
    *,
    now: datetime,
    exposure: ReviewExposure | None = None,
    opening: dict[str, tuple[str, str | None]] | None = None,
    limit: int = REPORT_CHAR_LIMIT,
) -> str:
    """Build a single-screen filter bubble snapshot from cached data. No I/O.

    When the text exceeds ``limit``, categories that did publish are dropped from the
    end of the seen-versus-published list; zero-published categories always stay.
    """
    now = now.astimezone(timezone.utc)
    today = now.date()
    lines: list[str] = ["=== Filter Bubble Report ==="]
    lines.append(f"Generated: {now.strftime('%Y-%m-%d %H:%M UTC')}")
    lines.append("")

    if feedback_store.last_digest_time:
        try:
            last_dt = datetime.strptime(feedback_store.last_digest_time, "%Y-%m-%d %H:%M UTC").replace(
                tzinfo=timezone.utc
            )
            age_h = int((now - last_dt).total_seconds() // 3600)
            lines.append(f"Last digest: {feedback_store.last_digest_time} ({age_h}h ago)")
        except ValueError:
            lines.append(f"Last digest: {feedback_store.last_digest_time}")
    else:
        lines.append("Last digest: never")

    recent_sources = recent_source_inclusions(source_stats, today=today)
    score, label = source_inclusion_evenness(recent_sources)
    lines.append(f"Window: {today - timedelta(days=6)} to {today} (7 UTC calendar dates)")
    lines.append(f"Source-inclusion evenness: {label} ({score:.0f}/100)")
    lines.append("Recorded source counts only; missing or invalid dates are unobserved.")
    lines.append("This does not measure publisher independence or viewpoint diversity.")
    lines.append("")

    trimmable: list[str] = []
    after: list[str] = []
    if exposure is not None:
        fixed, trimmable, after = _exposure_lines(exposure)
        lines.extend(fixed)
    if opening is not None:
        after.append(_opening_line(opening, today))
    if after:
        after.append("")

    tail: list[str] = []
    if recent_sources:
        total_recent = sum(recent_sources.values())
        if category_map:
            category_counts: dict[str, int] = {}
            for src, count in recent_sources.items():
                cat = category_map.get(src, "Other")
                category_counts[cat] = category_counts.get(cat, 0) + count
            tail.append("Category inclusions (7 UTC dates):")
            for cat, count in sorted(category_counts.items(), key=lambda x: x[1], reverse=True):
                pct = round(count / total_recent * 100)
                tail.append(f"  {cat}: {count} art ({pct}%)")
        else:
            tail.append("Top sources (7 UTC dates):")
            for name, count in sorted(recent_sources.items(), key=lambda x: x[1], reverse=True)[:5]:
                tail.append(f"  {name}: {count} art")
        tail.append(_top_share_line(recent_sources))
        tail.append("")

    cutoff = now - timedelta(days=14)
    recent_ratings = []
    for r in feedback_store.ratings:
        try:
            ts = datetime.fromisoformat(r.timestamp)
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            if ts >= cutoff:
                recent_ratings.append(r)
        except ValueError:
            pass
    pos = sum(1 for r in recent_ratings if r.rating > 0)
    neg = sum(1 for r in recent_ratings if r.rating < 0)
    tail.append(f"Feedback (14d): {pos + neg} votes — +{pos} / -{neg}")
    no_votes = _no_vote_line(recent_ratings, exposure, category_map, today=today)
    if no_votes:
        tail.append(no_votes)

    graduated = sum(1 for e in source_state.sources.values() if e.graduated)
    demoted = sum(1 for e in source_state.sources.values() if e.demoted)
    trial = sum(1 for e in source_state.sources.values() if e.trial_started and not e.graduated and not e.demoted)
    if graduated or demoted or trial:
        tail.append(f"Sources: {graduated} graduated | {trial} trial | {demoted} demoted")

    return _fit(lines, trimmable, after + tail, limit)


def _ranked(counts: dict[str, int]) -> list[tuple[str, int]]:
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))


def _top_share_line(recent_sources: dict[str, int]) -> str:
    total = sum(recent_sources.values())
    top = _ranked(recent_sources)[:SHARE_SOURCES]
    covered = sum(count for _, count in top)
    names = ", ".join(f"{name} {count}" for name, count in top)
    return (
        f"Top {len(top)} source{'s' if len(top) > 1 else ''} share of inclusions: {round(covered / total * 100)}% "
        f"({covered} of {total}: {names})"
    )


def _category_line(name: str, seen: int, published: int | None) -> str:
    if published is None:
        return f"  {name}: seen {seen}"
    return f"  {name}: seen {seen}, published {published}"


def _exposure_lines(exposure: ReviewExposure) -> tuple[list[str], list[str], list[str]]:
    """Return the fixed head with zero-published categories, trimmable category lines and the rest."""
    head = ["Seen by review vs published, by category (7 UTC dates):"]
    categories = exposure.category_counts()
    if not categories:
        head.append("  No answered review packets in the window.")
    # Zero-published first; then the lowest published share, so trimming drops the best-served.
    ordered = sorted(
        categories.items(),
        key=lambda item: (
            item[1][1] is None or item[1][1] > 0,
            (item[1][1] or 0) / item[1][0],
            -item[1][0],
            item[0],
        ),
    )
    trimmable: list[str] = []
    for name, (seen, published) in ordered:
        line = _category_line(name, seen, published)
        (head if published == 0 else trimmable).append(line)
    rest = [_coverage_line(exposure)]
    if exposure.published is None:
        rest.append("Published counts unavailable: the delivery record is unreadable.")
    if exposure.unreadable_packets:
        rest.append(f"Unreadable saved packets skipped: {exposure.unreadable_packets}")
    rest.extend(_ratio_lines(exposure))
    return head, trimmable, rest


def _opening_line(opening: dict[str, tuple[str, str | None]], today: date) -> str:
    """One line on the opening place over the same seven UTC dates (#333)."""
    window = [today - timedelta(days=offset) for offset in range(6, -1, -1)]
    taken: list[tuple[date, str, str | None]] = []
    empty: list[str] = []
    for day in window:
        outcome, category = opening.get(day.isoformat(), ("no record", None))
        if outcome in {"filled", "held"}:
            taken.append((day, outcome, category))
        else:
            empty.append(f"{day} {outcome.replace('_', ' ')}")
    filled = sum(1 for _, outcome, _ in taken if outcome == "filled")
    line = f"Opening place: taken {len(taken)} of {len(window)} (filled {filled}, held {len(taken) - filled})"
    categories = sorted({category for _, _, category in taken if category})
    if categories:
        line += f"; categories: {', '.join(categories)}"
    if empty:
        line += f"; empty: {', '.join(empty)}"
    return line


def _coverage_line(exposure: ReviewExposure) -> str:
    gaps = [
        f"{day} {'no valid model answer' if day in exposure.unanswered_dates else 'no packet'}"
        for day in exposure.window
        if day not in exposure.reviewed_dates
    ]
    line = f"Reviewed packets on {len(exposure.reviewed_dates)} of {len(exposure.window)} dates"
    return f"{line}; gaps: {', '.join(gaps)}" if gaps else line


def _ratio_lines(exposure: ReviewExposure) -> list[str]:
    if exposure.published is None:
        return []
    sources = {name: (seen, published or 0) for name, (seen, published) in exposure.source_counts().items()}
    if not sources:
        return []
    # With fewer than ten sources, split them so the lowest ratios are not listed as "highest".
    count = min(RATIO_SOURCES, (len(sources) + 1) // 2)
    highest = sorted(sources.items(), key=lambda item: (-item[1][1] / item[1][0], -item[1][0], item[0]))[:count]
    shown = {name for name, _ in highest}
    lowest = sorted(
        (item for item in sources.items() if item[0] not in shown),
        key=lambda item: (item[1][1] / item[1][0], -item[1][0], item[0]),
    )[:RATIO_SOURCES]

    def render(rows: list[tuple[str, tuple[int, int]]]) -> str:
        return ", ".join(f"{name} {published}/{seen}" for name, (seen, published) in rows)

    lines = [f"Published/seen, highest: {render(highest)}"]
    if lowest:
        lines.append(f"Published/seen, lowest: {render(lowest)}")
    return lines


def _no_vote_line(
    ratings: list[ArticleFeedback],
    exposure: ReviewExposure | None,
    category_map: dict[str, str] | None,
    *,
    today: date,
) -> str:
    """Categories the review model was shown this week that got no vote, most shown first.

    A vote belongs to its item's shown category, else to its source's mapped category.
    """
    if exposure is None or not exposure.items:
        return ""
    shown = {name: seen for name, (seen, _) in exposure.category_counts().items()}
    voted: set[str] = set()
    for rating in ratings:
        try:
            ts = datetime.fromisoformat(rating.timestamp)
        except ValueError:
            continue
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        if not today - timedelta(days=6) <= ts.astimezone(timezone.utc).date() <= today:
            continue
        item = exposure.items.get(rating.article_hash)
        category = item.category if item is not None else (category_map or {}).get(rating.source_name)
        if category:
            voted.add(category)
    missing = [name for name, _ in _ranked({k: v for k, v in shown.items() if k not in voted})]
    names = " | ".join(missing[:NO_VOTE_NAMES]) if missing else "none"
    if len(missing) > NO_VOTE_NAMES:
        names += f" | +{len(missing) - NO_VOTE_NAMES} more"
    return f"Shown categories with no votes (7 UTC dates): {names}"


def _fit(head: list[str], trimmable: list[str], tail: list[str], limit: int) -> str:
    """Drop publishing category lines from the end until the text fits."""
    kept = list(trimmable)
    dropped = 0
    while True:
        note = [f"  {dropped} publishing categories omitted for length"] if dropped else []
        text = "\n".join(head + kept + note + tail)
        if len(text) <= limit or not kept:
            return text
        kept.pop()
        dropped += 1
