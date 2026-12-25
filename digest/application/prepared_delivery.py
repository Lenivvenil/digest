"""Freeze, claim, send, inspect and apply a prepared edition in the existing effect order.

Ready and claim hashes require external durable publication before sending. Local
atomic files neither provide that barrier nor make interrupted application a transaction.
"""

from __future__ import annotations

import asyncio
import logging
import os
import uuid
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx

from digest.adapters.storage import edition as storage
from digest.adapters.storage.edition import CLAIM_FILE, READY_FILE, RECEIPTS_FILE, RESOLUTION_FILE
from digest.adapters.storage.issue_paths import safe_issue_path
from digest.adapters.telegram.prepared import send_prepared_chunk
from digest.domain.delivery.edition import (
    READY_SCHEMA_VERSION,
    RESOLUTION_KIND,
    SCHEMA_VERSION,
    ChunkReceipt,
    Claim,
    Edition,
    NativeEdition,
    NativeSupplementEdition,
    PreparedArticle,
    Receipts,
    Resolution,
    SupplementEdition,
    parse_instant,
    project_resolution,
    project_result,
    resolution_prefix,
    validate_dispatch_identity,
    validate_owner,
    validate_resolution_note,
)
from digest.domain.delivery.outcomes import IssueDeliveryResult
from digest.domain.delivery.supplement import PendingSupplement, PreparedSupplement
from digest.domain.editorial.summaries import ArticleSummary
from digest.presentation.telegram import SupplementPlacement, SynthesisPlacement, render_compact_publication

if TYPE_CHECKING:
    from digest.config import Config

_DISPATCH_SECONDS = 30.0
# A live sender finishes within the dispatch timeout plus the runtime's persist steps; resolve
# waits far beyond that so an operator can never race a send still in progress.
RESOLVE_MIN_CLAIM_AGE = timedelta(hours=1)
logger = logging.getLogger(__name__)


def _finished(receipts: Receipts | None, resolution: Resolution | None) -> bool:
    """Confirmed+applied receipts or a finalized operator resolution end a claim's hold."""
    return (receipts is not None and receipts.applied and receipts.state == "confirmed") or (
        resolution is not None and resolution.applied
    )


def _instant(now: datetime | None) -> datetime:
    value = now or datetime.now(timezone.utc)
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Prepared editions require a timezone-aware time.")
    return value.astimezone(timezone.utc)


def _owner() -> tuple[str, str]:
    owner = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    validate_owner(owner)
    return owner, storage.content_sha256(owner.encode())


def _legacy_guard(cache: Path, now: datetime) -> None:
    record = storage.load_legacy(cache)
    if record is not None:
        if record.state in {"reserved", "sending", "partial", "unknown"} or (
            record.state == "confirmed" and record.date >= now.date().isoformat()
        ):
            raise ValueError("Legacy compact issue is held or already confirmed today; inspect before publishing.")


def prepare_edition(
    articles: list[ArticleSummary],
    config: Any,
    *,
    cache_dir: str | Path = ".cache",
    notice: str = "",
    canonical_metadata: dict[str, Any] | None = None,
    presentation_metadata: dict[str, Any] | None = None,
    checkpoint_refs: dict[str, Any] | None = None,
    producing_engine: dict[str, Any] | None = None,
    now: datetime | None = None,
    expires_at: datetime | None = None,
    publication_date: date | None = None,
    supplement: PendingSupplement | None = None,
    current_review_checkpoint: str = "",
    synthesis: SynthesisPlacement | None = None,
    native_binding: tuple[dict[str, str], dict[str, str]] | None = None,
) -> tuple[Path, str]:
    """Freeze an edition once; return the file and hash the runtime must persist."""
    instant = _instant(now)
    intended_day = publication_date if publication_date is not None else instant.date()
    if type(intended_day) is not date or intended_day < instant.date():
        raise ValueError("Publication date must be today or a future UTC date.")
    start = datetime.combine(intended_day, datetime.min.time(), tzinfo=timezone.utc)
    owner, owner_sha = _owner()
    cache = safe_issue_path(Path(cache_dir))
    _legacy_guard(cache, start)
    path = cache / READY_FILE
    if storage.exists(path):
        previous, previous_sha = storage.load_edition(path, owner, instant)
        claim_path = cache / CLAIM_FILE
        if storage.exists(claim_path):
            claim, claim_sha = storage.load_claim(claim_path, previous_sha, owner_sha)
            receipt = storage.load_receipts(cache, claim.ready_sha256, claim_sha, len(previous.payloads), owner_sha)
            resolution = storage.load_resolution(cache, previous_sha, claim_sha, len(previous.payloads), owner_sha)
            if not _finished(receipt, resolution) or start <= parse_instant(previous.window_start):
                raise ValueError("Existing claimed edition is held or confirmed today; publishing blocked.")
        elif (
            storage.exists(cache / RECEIPTS_FILE)
            or storage.exists(cache / RESOLUTION_FILE)
            or instant < parse_instant(previous.expires_at)
        ):
            raise ValueError("An eligible ready edition already exists; publishing blocked.")
        elif isinstance(previous, (SupplementEdition, NativeSupplementEdition)):
            from digest.application.supplement import release_replaced_fragment

            release_replaced_fragment(previous, previous_sha, instant, cache)
    elif any(storage.exists(cache / name) for name in (CLAIM_FILE, RECEIPTS_FILE, RESOLUTION_FILE)):
        raise ValueError("Orphaned edition claim or receipts; publishing blocked.")
    placement = (
        SupplementPlacement(
            supplement.fragment.fragment_id, supplement.fragment.text,
            (canonical_metadata or {}).get("main_count", len((canonical_metadata or {})["cards"]))
            if native_binding is not None else len((canonical_metadata or {})["cards"]),
        )
        if supplement is not None
        else None
    )
    rendered = render_compact_publication(
        articles, config, notice, placement, **({"synthesis": synthesis} if synthesis is not None else {}),
    )
    chunks, ranges = rendered.chunks, rendered.articles
    end = start + timedelta(days=1)
    payloads = []
    for chunk in chunks:
        payload: dict[str, Any] = {
            "chat_id": owner,
            "text": chunk.text,
            "parse_mode": "MarkdownV2",
            "disable_notification": False,
        }
        if chunk.reply_markup is not None:
            payload["reply_markup"] = chunk.reply_markup
        payloads.append(payload)
    data = Edition(
        schema=READY_SCHEMA_VERSION,
        edition_id=uuid.uuid4().hex,
        owner_sha256=owner_sha,
        bot_username=getattr(config.telegram, "bot_username", ""),
        created_at=instant.isoformat(),
        window_start=start.isoformat(),
        window_end=end.isoformat(),
        expires_at=_instant(expires_at).isoformat() if expires_at else end.isoformat(),
        canonical_metadata=canonical_metadata or {},
        presentation_metadata=presentation_metadata or {},
        checkpoint_refs=checkpoint_refs or {},
        producing_engine=producing_engine or {},
        payloads=payloads,
        articles=[
            PreparedArticle(item.full_hash, item.source, list(item.covering_chunks), card)
            for item, card in zip(ranges, articles, strict=True)
        ],
    )
    if supplement is not None:
        assert rendered.supplement is not None
        from dataclasses import replace

        frozen_supplement = PreparedSupplement(
            supplement.fragment, supplement.projection, supplement.projection_sha256,
            supplement.attempt, rendered.supplement,
        )
        if native_binding is None:
            data = SupplementEdition(
                **{**asdict(data), "schema": 3, "articles": data.articles},
                supplement=frozen_supplement, current_review_checkpoint=current_review_checkpoint,
            )
        else:
            data = NativeSupplementEdition(
                **{**asdict(data), "schema": 5, "articles": data.articles},
                native_projection=native_binding[0], native_acceptance=native_binding[1],
                supplement=frozen_supplement,
            )
        data = replace(data, checkpoint_refs={
            **data.checkpoint_refs,
            supplement.projection: supplement.projection_sha256,
            supplement.fragment.result: supplement.fragment.result_sha256,
            supplement.fragment.checkpoint: supplement.fragment.origin.checkpoint_sha256,
        })
    elif native_binding is not None:
        data = NativeEdition(
            **{**asdict(data), "schema": 4, "articles": data.articles},
            native_projection=native_binding[0], native_acceptance=native_binding[1],
        )
    if native_binding is not None:
        from digest.adapters.storage.native import validate_native_ready

        validate_native_ready(asdict(data))
    data = storage.freeze_hashes(data)
    storage.validate_manifest_record(asdict(data), owner, instant, fresh=False)
    digest = storage.write_record(path, asdict(data))
    if supplement is not None:
        from digest.application.supplement import reserve_fragment

        reserve_fragment(supplement, digest)
    # Publish new ready first: interruption during cleanup then fails closed on old bindings.
    storage.remove_previous_dispatch(cache)
    return path, digest


def claim_edition(
    expected_ready_sha256: str,
    *,
    cache_dir: str | Path = ".cache",
    now: datetime | None = None,
) -> tuple[Path, str]:
    """Create a single immutable claim after the ready hash was durably published."""
    instant = _instant(now)
    cache = safe_issue_path(Path(cache_dir))
    owner, owner_sha = _owner()
    _legacy_guard(cache, instant)
    data, digest = storage.load_edition(cache / READY_FILE, owner, instant, expected_ready_sha256, fresh=True)
    storage.verify_checkpoints(data.checkpoint_refs, verify_bytes=True)
    if isinstance(data, (SupplementEdition, NativeSupplementEdition)):
        from digest.application.supplement import verify_fragment_reservation

        verify_fragment_reservation(data, digest)
    if storage.exists(cache / RECEIPTS_FILE):
        raise ValueError("Edition receipts already exist; automatic replay is blocked.")
    if storage.exists(cache / RESOLUTION_FILE):
        raise ValueError("Edition resolution already exists; automatic replay is blocked.")
    validate_dispatch_identity(data)
    path = cache / CLAIM_FILE
    claim = Claim(SCHEMA_VERSION, digest, owner_sha, uuid.uuid4().hex, instant.isoformat())
    return path, storage.write_record(path, asdict(claim), exclusive=True)


async def send_prepared_edition(
    expected_ready_sha256: str,
    expected_claim_sha256: str,
    *,
    config: Config,
    cache_dir: str | Path = ".cache",
    now: datetime | None = None,
) -> IssueDeliveryResult:
    """Dispatch once, then apply only this invocation's exactly verified receipts."""
    if not config.telegram.enabled:
        raise ValueError("Telegram delivery is disabled; prepared edition publishing blocked.")
    instant = _instant(now)
    owner, owner_sha = _owner()
    cache = safe_issue_path(Path(cache_dir))
    data, ready_sha = storage.load_edition(cache / READY_FILE, owner, instant, expected_ready_sha256)
    if config.telegram.bot_username != data.bot_username:
        raise ValueError("Prepared edition bot identity changed; publishing blocked.")
    claim, claim_sha = storage.load_claim(cache / CLAIM_FILE, ready_sha, owner_sha, expected_claim_sha256)
    if storage.exists(cache / RESOLUTION_FILE):
        raise ValueError("Edition was resolved by operator attestation; automatic replay is blocked.")
    existing = storage.load_receipts(cache, claim.ready_sha256, claim_sha, len(data.payloads), owner_sha)
    if existing is not None:
        if existing.state == "confirmed" and existing.applied:
            return project_result(data, existing)
        _warn_dispatch_hold(data, existing)
        raise ValueError("Edition dispatch is held; automatic replay is blocked.")
    storage.validate_manifest_record(asdict(data), owner, instant)
    validate_dispatch_identity(data)
    storage.verify_checkpoints(data.checkpoint_refs, verify_bytes=True)
    if isinstance(data, (SupplementEdition, NativeSupplementEdition)):
        from digest.application.supplement import verify_fragment_reservation

        verify_fragment_reservation(data, ready_sha)
    _legacy_guard(cache, instant)
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    if not token:
        raise ValueError("TELEGRAM_BOT_TOKEN is required to send a prepared edition.")
    receipts = Receipts(SCHEMA_VERSION, ready_sha, claim_sha, "sending", 0, [], False)
    path = cache / RECEIPTS_FILE
    storage.write_record(path, asdict(receipts), exclusive=True)
    _refuse_resolved(cache)
    async with httpx.AsyncClient(follow_redirects=False) as client:
        try:
            async with asyncio.timeout(_DISPATCH_SECONDS):
                for index, payload in enumerate(data.payloads):
                    receipts.attempted = index + 1
                    storage.write_record(path, asdict(receipts))
                    outcome, message_id = await send_prepared_chunk(
                        client,
                        token,
                        payload,
                        owner,
                        timeout_seconds=_DISPATCH_SECONDS,
                    )
                    if outcome == "failed":
                        receipts.state = "partial" if receipts.confirmed else "failed"
                        break
                    if message_id is None:
                        receipts.state = "unknown"
                        break
                    receipts.confirmed.append(ChunkReceipt(index, message_id, owner_sha))
                    storage.write_record(path, asdict(receipts))
                else:
                    receipts.state = "confirmed"
        except (httpx.HTTPError, TimeoutError, ValueError):
            receipts.state = "unknown"
    terminal_sha = storage.content_sha256(storage.canonical_bytes(asdict(receipts)))
    if storage.write_record(path, asdict(receipts)) != terminal_sha:
        raise ValueError("Terminal receipt readback differs from intended transport evidence; application blocked.")
    restored = storage.load_receipts(cache, ready_sha, claim_sha, len(data.payloads), owner_sha, expected=terminal_sha)
    if restored is None:
        raise ValueError("Terminal receipt is missing; application blocked.")
    data, _ = storage.load_edition(cache / READY_FILE, owner, instant, expected_ready_sha256)
    storage.load_claim(cache / CLAIM_FILE, ready_sha, owner_sha, expected_claim_sha256)
    _refuse_resolved(cache)
    _apply_receipt(data, restored, config, cache)

    # Accounting is not replayable. Recheck original bindings before finalization.
    data, _ = storage.load_edition(cache / READY_FILE, owner, _instant(None), expected_ready_sha256)
    storage.load_claim(cache / CLAIM_FILE, ready_sha, owner_sha, expected_claim_sha256)
    restored = storage.load_receipts(cache, ready_sha, claim_sha, len(data.payloads), owner_sha, expected=terminal_sha)
    if restored is None:
        raise ValueError("Terminal receipt is missing; finalization blocked.")
    if isinstance(data, (SupplementEdition, NativeSupplementEdition)):
        from digest.application.supplement import consume_fragment

        consume_fragment(data, ready_sha, restored)
    _refuse_resolved(cache)
    restored.applied = True
    applied_sha = storage.content_sha256(storage.canonical_bytes(asdict(restored)))
    if storage.write_record(path, asdict(restored)) != applied_sha:
        raise ValueError("Applied receipt readback differs from intended bytes; inspect retained state.")
    return project_result(data, restored)


def _refuse_resolved(cache: Path) -> None:
    if storage.exists(cache / RESOLUTION_FILE):
        raise ValueError("Edition was resolved by operator attestation; automatic replay is blocked.")


def _apply_receipt(data: Edition, receipts: Receipts, config: Config, cache: Path) -> None:
    _apply_outcome(data, project_result(data, receipts), config, cache)


def _apply_outcome(data: Edition, outcome: IssueDeliveryResult, config: Config, cache: Path) -> None:
    """Apply one projected delivery result; callers own replay protection and final markers."""
    from digest.adapters.storage import delivery_state
    from digest.adapters.storage.feedback import load_feedback, save_feedback
    from digest.adapters.storage.sources import load_source_state, load_stats
    from digest.application.source_scoring import evaluate_trial_sources
    from digest.domain.catalog.source_rules import apply_trial_decisions_to_cache, record_delivered_articles
    from digest.domain.feedback.rules import apply_delivery_attribution

    cache_dir = str(cache)
    if not outcome.delivered_hashes:
        return
    store = load_feedback(cache_dir, strict=True)
    delivered = delivery_state.load_delivery_cache(cache / "seen_articles.json")
    # Validate every applicable current input before the first accounting write.
    # Transport may already be confirmed; failures retain unapplied, held receipts.
    stats = load_stats(cache_dir, strict=True)
    state = load_source_state(cache_dir, strict=True) if config.adaptive.enabled else None
    now = datetime.now(timezone.utc)
    new_hashes = outcome.delivered_hashes - delivered.keys()
    for identity in outcome.delivered_hashes:
        delivered.setdefault(identity, now.isoformat())
    apply_delivery_attribution(
        store,
        outcome.article_source_map,
        complete=outcome.complete,
        contributing_sources=data.canonical_metadata["contributing_sources"],
        delivered_at=now,
    )

    # Preserve current votes/cursors/decisions; every write failure propagates.
    # Order is feedback -> stats -> optional adaptive state -> seen articles.
    save_feedback(store, cache_dir, strict=True)
    record_delivered_articles(stats, new_hashes, outcome.article_source_map, parse_instant(data.window_start).date())
    delivery_state.save_delivery_source_stats(stats, cache_dir)
    if state is not None:
        today = now.date().isoformat()
        promote, demote, start = evaluate_trial_sources(config.enabled_sources, stats, today, state)
        apply_trial_decisions_to_cache(state, promote, demote, today, start)
        delivery_state.save_delivery_source_state(state, cache_dir)
    delivery_state.save_delivery_cache(delivered, cache_dir)


def _warn_dispatch_hold(data: Edition, receipts: Receipts | None, resolution: Resolution | None = None) -> None:
    """Explain existing evidence; never infer an unsaved effect or recovery right."""
    if resolution is not None:
        logger.warning(
            "Prepared edition held (operator resolution incomplete): outcome=%s, delivered_chunks=%s/%s. "
            "Accounting/supplement/final-marker write prefix is unknown; inspect retained operational "
            "records. Evidence: %s. No automatic resend, reapplication or second resolution.",
            resolution.outcome, resolution.delivered_chunks, resolution.total_chunks, RESOLUTION_FILE,
        )
        return
    if receipts is None or receipts.state == "sending":
        group = "dispatch unresolved"
        guidance = "Unsaved transport effects are unknown; inspect workflow, remote persistence and transport evidence."
    elif not receipts.applied:
        group = "application incomplete"
        guidance = "Accounting/supplement/final-marker write prefix is unknown; inspect retained operational records."
    else:
        group = "applied marker present, transport incomplete"
        guidance = ("Inspect unresolved transport coverage; "
                    "marker presence alone proves neither accounting nor replay safety.")
    logger.warning(
        "Prepared edition held (%s): receipt_state=%s, applied_marker=%s, "
        "persisted_attempted=%s, confirmed_chunks=%s/%s, fully_covered_articles=%s. "
        "%s Evidence: %s, %s, %s. No automatic resend or reapplication.",
        group,
        receipts.state if receipts is not None else "absent",
        receipts.applied if receipts is not None else "unknown",
        receipts.attempted if receipts is not None else "unknown",
        len(receipts.confirmed) if receipts is not None else "unknown",
        len(data.payloads),
        len(project_result(data, receipts).delivered_hashes) if receipts is not None else "unknown",
        guidance, READY_FILE, CLAIM_FILE, RECEIPTS_FILE,
    )


def inspect_edition(
    *,
    cache_dir: str | Path = ".cache",
    now: datetime | None = None,
    warn_held: bool = True,
) -> tuple[dict[str, Any] | None, str, str]:
    """Inspect persisted selection without rendering, fetching or generation.

    Status is ready, pending_window, confirmed, held, expired or missing. A claim is held until
    its sender proves completion or a finalized operator resolution records the chat outcome;
    callers never regenerate or reclaim it.
    The send phase defers warnings to the sender's actual refusal boundary.
    """
    instant = _instant(now)
    cache = safe_issue_path(Path(cache_dir))
    legacy_status = ""
    legacy_day = ""
    legacy = storage.load_legacy(cache)
    if legacy is not None:
        legacy_day = legacy.date
        if legacy.state in {"reserved", "sending", "partial", "unknown"}:
            legacy_status = "held"
        elif legacy.state == "confirmed" and legacy.date >= instant.date().isoformat():
            legacy_status = "confirmed"
    path = cache / READY_FILE
    if not storage.exists(path):
        if any(storage.exists(cache / name) for name in (CLAIM_FILE, RECEIPTS_FILE, RESOLUTION_FILE)):
            raise ValueError("Orphaned edition claim or receipts; publishing blocked.")
        return None, "", legacy_status or "missing"
    owner, owner_sha = _owner()
    data, ready_sha = storage.load_edition(path, owner, instant)
    if legacy_status == "held" or (
        legacy_status == "confirmed" and legacy_day >= parse_instant(data.window_start).date().isoformat()
    ):
        return asdict(data), ready_sha, legacy_status
    claim_path = cache / CLAIM_FILE
    if storage.exists(claim_path):
        claim, claim_sha = storage.load_claim(claim_path, ready_sha, owner_sha)
        receipts = storage.load_receipts(cache, claim.ready_sha256, claim_sha, len(data.payloads), owner_sha)
        resolution = storage.load_resolution(cache, ready_sha, claim_sha, len(data.payloads), owner_sha)
        if _finished(receipts, resolution):
            return asdict(data), ready_sha, "confirmed" if instant < parse_instant(data.window_end) else "expired"
        if warn_held:
            _warn_dispatch_hold(data, receipts, resolution)
        return asdict(data), ready_sha, "held"
    if storage.exists(cache / RECEIPTS_FILE) or storage.exists(cache / RESOLUTION_FILE):
        raise ValueError("Orphaned edition receipts or resolution; publishing blocked.")
    if instant < parse_instant(data.created_at):
        raise ValueError("Prepared edition is from the future; publishing blocked.")
    if instant < parse_instant(data.window_start):
        return asdict(data), ready_sha, "pending_window"
    return asdict(data), ready_sha, "ready" if instant < parse_instant(data.expires_at) else "expired"


_LEGACY_HELD = {"reserved", "sending", "partial", "unknown"}


def _attestable_prefix(receipts: Receipts | None, total: int) -> int:
    """Largest delivered prefix the persisted transport evidence still allows.

    Absent receipts may mean the runner died before persisting them, so any prefix is possible.
    Persisted receipts record one sender: a definite rejection (`failed`) stopped it with nothing
    delivered, and `sending`/`unknown` cannot have gone past the attempted chunk.
    """
    if receipts is None:
        return total
    if receipts.state == "failed":
        return 0
    return min(receipts.attempted, total)


def _preload_accounting_state(config: Config, cache: Path) -> None:
    """Strictly read every accounting input before the resolution's first write."""
    from digest.adapters.storage.sources import load_source_state, load_stats

    load_stats(str(cache), strict=True)
    if config.adaptive.enabled:
        load_source_state(str(cache), strict=True)


def _resolution_refusal(
    data: Edition, ready_sha: str, receipts: Receipts | None, resolution: Resolution | None,
) -> str:
    """Return why resolve cannot handle this prepared hold, or an empty string."""
    if resolution is not None:
        return "an operator resolution already exists"
    if receipts is not None and receipts.confirmed:
        return "receipts hold confirmed chunks; inspect accounting manually"
    # A definite rejection of the first chunk (`failed`, nothing confirmed) is applied with empty
    # coverage: the sender's accounting returns before any read or write, so nothing was counted.
    if receipts is not None and receipts.applied and receipts.state != "failed":
        return "receipts are already applied"
    if isinstance(data, (SupplementEdition, NativeSupplementEdition)):
        from digest.application.supplement import verify_fragment_reservation

        try:
            verify_fragment_reservation(data, ready_sha)
        except (OSError, KeyError, TypeError, ValueError):
            return "the supplement reservation does not match this edition"
    return ""


def _held_records(
    cache: Path, now: datetime,
) -> tuple[Edition, str, Claim, str, Receipts | None, Resolution | None]:
    owner, owner_sha = _owner()
    data, ready_sha = storage.load_edition(cache / READY_FILE, owner, now)
    claim, claim_sha = storage.load_claim(cache / CLAIM_FILE, ready_sha, owner_sha)
    total = len(data.payloads)
    receipts = storage.load_receipts(cache, ready_sha, claim_sha, total, owner_sha)
    resolution = storage.load_resolution(cache, ready_sha, claim_sha, total, owner_sha)
    return data, ready_sha, claim, claim_sha, receipts, resolution


def held_report(*, cache_dir: str | Path = ".cache", now: datetime | None = None) -> dict[str, Any]:
    """Describe a held edition from persisted records only; no network and no writes."""
    instant = _instant(now)
    cache = safe_issue_path(Path(cache_dir))
    _, _, status = inspect_edition(cache_dir=cache, now=instant, warn_held=False)
    if status != "held":
        return {"status": status}
    legacy = storage.load_legacy(cache)
    if legacy is not None and legacy.state in _LEGACY_HELD:
        return {
            "status": "held", "hold": "legacy_compact_issue", "resolvable": False,
            "reason": "legacy compact issue holds are inspected separately",
        }
    data, ready_sha, claim, claim_sha, receipts, resolution = _held_records(cache, instant)
    refusal = _resolution_refusal(data, ready_sha, receipts, resolution)
    return {
        "status": "held",
        "hold": "prepared_claim",
        "publication_date": parse_instant(data.window_start).date().isoformat(),
        "ready_sha256": ready_sha,
        "claim_sha256": claim_sha,
        "claim_created_at": claim.claimed_at,
        "hours_since_claim": round((instant - parse_instant(claim.claimed_at)).total_seconds() / 3600, 2),
        "receipt_state": receipts.state if receipts is not None else "absent",
        "attempted": receipts.attempted if receipts is not None else None,
        "confirmed_chunks": len(receipts.confirmed) if receipts is not None else None,
        "total_payloads": len(data.payloads),
        "applied": receipts.applied if receipts is not None else None,
        "resolution": "unfinalized" if resolution is not None else "absent",
        "resolvable": not refusal,
        "reason": refusal,
        "max_delivered_chunks": _attestable_prefix(receipts, len(data.payloads)),
        "resolve_not_before": (parse_instant(claim.claimed_at) + RESOLVE_MIN_CLAIM_AGE).isoformat(),
    }


def resolve_held_edition(
    expected_ready_sha256: str,
    expected_claim_sha256: str,
    *,
    outcome: str,
    delivered_chunks: int | None,
    note: str,
    config: Config,
    cache_dir: str | Path = ".cache",
    now: datetime | None = None,
) -> dict[str, Any]:
    """Record an operator attestation for an unsent-or-unknown held claim and apply it once.

    Write order: exclusive unapplied resolution, accounting for fully covered articles,
    supplement disposition, then the intended-byte-verified applied marker. Any crash
    leaves an unfinalized resolution that keeps the edition held and refuses a second
    resolution, so accounting can never run twice. Transport is never contacted.
    """
    instant = _instant(now)
    cache = safe_issue_path(Path(cache_dir))
    owner, owner_sha = _owner()
    validate_resolution_note(note)
    legacy = storage.load_legacy(cache)
    if legacy is not None and legacy.state in _LEGACY_HELD:
        raise ValueError("Legacy compact issue hold cannot be resolved here; publishing blocked.")
    _, _, status = inspect_edition(cache_dir=cache, now=instant, warn_held=False)
    if status != "held":
        raise ValueError(f"Only a held edition can be resolved (status {status}); publishing blocked.")
    data, ready_sha = storage.load_edition(cache / READY_FILE, owner, instant, expected_ready_sha256)
    claim, claim_sha = storage.load_claim(cache / CLAIM_FILE, ready_sha, owner_sha, expected_claim_sha256)
    if instant - parse_instant(claim.claimed_at) < RESOLVE_MIN_CLAIM_AGE:
        raise ValueError(
            "Claim is younger than the resolve floor; a sender may still be running; publishing blocked."
        )
    total = len(data.payloads)
    receipts = storage.load_receipts(cache, ready_sha, claim_sha, total, owner_sha)
    resolution = storage.load_resolution(cache, ready_sha, claim_sha, total, owner_sha)
    refusal = _resolution_refusal(data, ready_sha, receipts, resolution)
    if refusal:
        raise ValueError(f"Held edition cannot be resolved: {refusal}; publishing blocked.")
    prefix = resolution_prefix(outcome, delivered_chunks, total)
    bound = _attestable_prefix(receipts, total)
    if prefix > bound:
        raise ValueError(
            f"Attested {prefix} chunks exceed what the persisted receipts allow ({bound}); publishing blocked."
        )
    _preload_accounting_state(config, cache)
    record = Resolution(
        SCHEMA_VERSION, RESOLUTION_KIND, False, ready_sha, claim_sha,
        storage.file_sha256(cache / RECEIPTS_FILE), owner_sha, outcome, prefix, total, note,
        instant.isoformat(), False,
    )
    path = cache / RESOLUTION_FILE
    intended = storage.content_sha256(storage.canonical_bytes(asdict(record)))
    if storage.write_record(path, asdict(record), exclusive=True) != intended:
        raise ValueError("Resolution readback differs from intended bytes; application blocked.")

    # Recheck every binding from disk before the first non-replayable accounting write.
    data, _ = storage.load_edition(cache / READY_FILE, owner, instant, expected_ready_sha256)
    storage.load_claim(cache / CLAIM_FILE, ready_sha, owner_sha, expected_claim_sha256)
    storage.load_resolution(cache, ready_sha, claim_sha, total, owner_sha, expected=intended)
    result = project_resolution(data, prefix)
    _apply_outcome(data, result, config, cache)
    if isinstance(data, (SupplementEdition, NativeSupplementEdition)):
        from digest.application.supplement import resolve_fragment

        binding = {"ready_sha256": ready_sha, "claim_sha256": claim_sha, "resolution_sha256": intended,
                   "outcome": outcome, "delivered_chunks": prefix}
        resolve_fragment(data, ready_sha, binding)
    storage.load_resolution(cache, ready_sha, claim_sha, total, owner_sha, expected=intended)
    finished = asdict(record) | {"applied": True}
    applied_sha = storage.content_sha256(storage.canonical_bytes(finished))
    if storage.write_record(path, finished) != applied_sha:
        raise ValueError("Applied resolution readback differs from intended bytes; inspect retained state.")
    _, _, status = inspect_edition(cache_dir=cache, now=instant, warn_held=False)
    return {
        "status": status,
        "outcome": outcome,
        "delivered_chunks": prefix,
        "total_payloads": total,
        "applied_articles": len(result.delivered_hashes),
        "resolution_sha256": applied_sha,
    }
