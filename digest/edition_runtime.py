"""Preparation and sender entrypoints around the immutable edition boundary."""

from __future__ import annotations

import hashlib
import json
import logging
import os
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast

from digest.application.results import RunStats

if TYPE_CHECKING:
    from digest.adapters.models.execution import ModelExecution
    from digest.domain.editorial.attempts import ResolvedReview
    from digest.preparation import AcceptedPreparation, PreparationSnapshot

logger = logging.getLogger(__name__)
EditionStatus = Literal["held", "ready", "pending_window", "confirmed"]


def publish_outputs(**values: str) -> None:
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with Path(output).open("a", encoding="utf-8") as handle:
            for key, value in values.items():
                if "\n" in value or "\r" in value:
                    raise ValueError("Invalid edition output value.")
                handle.write(f"{key}={value}\n")


def _stats(status: str, *, feedback: int = 0, ready_sha: str = "") -> RunStats:
    return RunStats(
        0, 0, 0, False, False, False, "", feedback_collected=feedback, edition_status=status, ready_sha256=ready_sha
    )


@dataclass(frozen=True)
class ExistingEdition:
    """An inspected edition blocks fresh work, including conservative dispatch holds."""

    status: EditionStatus
    ready_sha256: str


class FreshPreparation(Enum):
    REQUIRED = "fresh_work_required"


@dataclass(frozen=True)
class IncompleteSelection:
    review_status: str


@dataclass(frozen=True)
class NoEdition:
    status: Literal["no_ready", "selection_incomplete"]
    review_status: str


@dataclass(frozen=True)
class FrozenPreparation:
    status: Literal["ready", "pending_window"]
    ready_sha256: str
    review_status: str
    digest_length: int
    archive: Path | None
    review_checkpoint: str


def preparation_stats(outcome: ExistingEdition | FrozenPreparation | NoEdition, feedback: int = 0) -> RunStats:
    """Project preparation evidence into the stable public reporting contract."""
    stats = _stats(
        outcome.status, feedback=feedback, ready_sha=outcome.ready_sha256 if not isinstance(outcome, NoEdition) else ""
    )
    if not isinstance(outcome, ExistingEdition):
        stats.review_status = outcome.review_status
    if isinstance(outcome, FrozenPreparation):
        stats.digest_length = outcome.digest_length
        stats.markdown_saved = outcome.archive is not None
        stats.markdown_path = str(outcome.archive) if outcome.archive is not None else ""
        stats.review_checkpoint = outcome.review_checkpoint
    return stats


def inspect_preparation(publication_date: date | None = None) -> ExistingEdition | FreshPreparation:
    from digest.application.prepared_delivery import inspect_edition

    _, digest, status = inspect_edition()
    if status == "confirmed" and publication_date and publication_date > datetime.now(timezone.utc).date():
        return FreshPreparation.REQUIRED
    if status in {"ready", "confirmed", "held", "pending_window"}:
        logger.info("Edition preparation: %s", status)
        return ExistingEdition(cast(EditionStatus, status), digest)
    return FreshPreparation.REQUIRED


def recover_preparation(
    publication_date: date | None = None,
) -> ExistingEdition | AcceptedPreparation | FreshPreparation:
    """Inspect frozen/held work before restoring canonical work; never collect or present."""
    from digest.preparation import load_accepted_preparation

    existing = inspect_preparation(publication_date)
    if isinstance(existing, ExistingEdition):
        return existing
    accepted = load_accepted_preparation(publication_date=publication_date)
    return accepted if accepted is not None else FreshPreparation.REQUIRED


async def present_preparation(
    accepted: AcceptedPreparation,
    config: Any,
    *,
    execution: ModelExecution,
    verbose: bool = False,
    publication_date: date | None = None,
    allow_new_synthesis: bool = False,
) -> FrozenPreparation | NoEdition:
    """Verify the active accepted reference before any presentation or readiness effect."""
    if publication_date is None:
        publication_date = datetime.now(timezone.utc).date()

    from digest.application.prepared_delivery import prepare_edition
    from digest.application.publication import assemble_publication
    from digest.application.supplement import archive_fragment, pending_fragment
    from digest.delivery import write_digest
    from digest.preparation import clear_preparation, load_accepted_preparation
    from digest.presentation.telegram import SupplementPlacement, render_compact_publication

    restored = load_accepted_preparation(".cache", publication_date=publication_date)
    if restored is None or restored != accepted:
        raise ValueError(
            "Accepted preparation reference differs from the current checkpoint; "
            "inspect and preserve canonical work before resuming."
        )
    snapshot = restored.snapshot
    review_status = snapshot.review_report.status if snapshot.review_report is not None else "not_requested"
    if not snapshot.top_articles:
        logger.info("Edition preparation: no selected articles; no ready edition created")
        return NoEdition("no_ready", review_status)
    publication = await assemble_publication(
        snapshot, config, publication_date=publication_date, execution=execution, verbose=verbose
    )
    pending, supplement_reason = pending_fragment(
        config.obsidian.output_dir,
        publication_date,
    )
    placement = None
    if pending is not None and supplement_reason == "eligible":
        placement = SupplementPlacement(
            pending.fragment.fragment_id, pending.fragment.text, len(publication.main_cards)
        )
        try:
            rendered = render_compact_publication(publication.cards, config, publication.combined, placement)
            if (
                publication.closing is not None
                and publication.closing.card is not None
                and len(rendered.articles[-1].covering_chunks) != 1
            ):
                raise ValueError("Supplement would split the closing article's required source credit.")
        except ValueError:
            supplement_reason = "supplement_rendering_failed"
            archive_fragment(pending, supplement_reason)
            pending, placement = None, None
    else:
        pending = None
    # Optional work starts only after the complete otherwise-publishable baseline.
    # The immutable ready metadata embeds admitted evidence; sender replay gains
    # no sidecar parser or required preparation-local file dependency.
    from digest.application.synthesis import prepare_synthesis, synthesis_enabled

    synthesis = None
    synthesis_metadata = None
    if synthesis_enabled(config):
        from digest.presentation.telegram import SynthesisPlacement, synthesis_text

        baseline = render_compact_publication(publication.cards, config, publication.combined, placement)
        card_values = [asdict(card) for card in publication.cards]
        outcome = await prepare_synthesis(
            restored, config, publication_date=publication_date, execution=execution,
            allow_new=allow_new_synthesis,
        )
        synthesis_metadata = outcome.metadata()
        if outcome.result is not None and not config.synthesis.publish:
            # Retain the attempted result and its evidence, without publishing prose.
            # Enabled synthesis still surrenders resume and spends its normal bounded slot.
            synthesis_metadata["status"] = "withheld"
            synthesis_metadata["reason"] = "publication_disabled"
        elif outcome.result is not None:
            try:
                candidate_placement = SynthesisPlacement(
                    synthesis_text(outcome.result, outcome.bindings), len(publication.main_cards),
                )
                candidate = render_compact_publication(
                    publication.cards, config, publication.combined, placement, synthesis=candidate_placement,
                )
                if card_values != [asdict(card) for card in publication.cards] or not _same_synthesis_layout(
                    baseline, candidate,
                ):
                    raise ValueError("Optional comparison changes existing publication coverage.")
                synthesis = candidate_placement
                synthesis_metadata["status"] = "included"
                synthesis_metadata["text"] = synthesis.text
            except (ValueError, TypeError, KeyError):
                synthesis_metadata["status"] = "omitted"
                synthesis_metadata["reason"] = "layout_rejected"
    optional_arguments: dict[str, Any] = {"synthesis": synthesis} if synthesis is not None else {}
    archive = write_digest(
        publication.combined,
        config,
        top_articles=publication.cards,
        ranked_signals=list(publication.ranked_signals) or None,
        review_report=snapshot.review_report,
        irritator_status=publication.irritator_status,
        sources_count=snapshot.source_count,
        articles_count=snapshot.article_count,
        date=datetime.combine(publication_date, datetime.min.time(), timezone.utc),
        supplement=placement,
        **optional_arguments,
    )
    # An enabled but failed archive is a preparation failure, never sender eligibility.
    if config.obsidian.enabled and archive is None:
        raise ValueError("Edition archive persistence failed; canonical preparation remains resumable.")
    references: dict[str, Any] = {}
    current_review = ""
    if archive is not None:
        paths = [archive]
        if snapshot.review_report is not None:
            from digest.adapters.storage.candidate_progress import (
                archive_candidate_accounting,
                candidate_accounting_sources,
            )

            paths.append(archive.with_suffix(".review.json"))
            accounting_path = archive_candidate_accounting(snapshot.review_report, archive)
            if accounting_path is not None:
                paths.append(accounting_path)
                paths.extend(candidate_accounting_sources(snapshot.review_report))
        for path in paths:
            relative = path.resolve().relative_to(Path.cwd().resolve()).as_posix()
            references[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
            if path == archive.with_suffix(".review.json"):
                current_review = relative
    canonical, presentation = publication.metadata()
    if synthesis_metadata is not None:
        presentation["synthesis"] = synthesis_metadata
        if synthesis is not None:
            canonical["synthesis"] = {
                "result": synthesis_metadata["result"],
                "bindings": synthesis_metadata["bindings"],
                "request_sha256": synthesis_metadata["request_sha256"],
            }
    if supplement_reason != "no_pending_fragment":
        presentation["supplement"] = {"status": "included" if pending is not None else supplement_reason}
    _, digest = prepare_edition(
        publication.cards,
        config,
        notice=publication.combined,
        canonical_metadata=canonical,
        presentation_metadata=presentation,
        checkpoint_refs=references,
        producing_engine=_engine_provenance(),
        publication_date=publication_date,
        supplement=pending,
        current_review_checkpoint=current_review,
        **optional_arguments,
    )
    clear_preparation()
    future_window = publication_date > datetime.now(timezone.utc).date()
    return FrozenPreparation(
        "pending_window" if future_window else "ready",
        digest,
        review_status,
        len(publication.combined),
        archive,
        current_review,
    )


def _same_synthesis_layout(baseline: Any, candidate: Any) -> bool:
    """Admit visible interpretation only without changing existing chunk obligations."""
    return bool(
        len(baseline.chunks) == len(candidate.chunks)
        and [(item.full_hash, item.source, item.covering_chunks) for item in baseline.articles]
        == [(item.full_hash, item.source, item.covering_chunks) for item in candidate.articles]
        and baseline.supplement == candidate.supplement
        # Compact votes are links inside card text (#331), so card coverage above is what
        # catches a moved vote; the keyboard comparison remains for any rendered keyboard.
        and [chunk.reply_markup for chunk in baseline.chunks] == [chunk.reply_markup for chunk in candidate.chunks]
        and candidate.synthesis is not None and len(candidate.synthesis) == 1
    )


def _strict_cache(path: Path) -> dict[str, str]:
    from digest.adapters.storage.delivery_state import load_delivery_cache

    return load_delivery_cache(path)


async def delivery_phase(
    phase: str,
    config_path: str,
    ready_sha: str | None,
    claim_sha: str | None,
    *,
    outcome: str | None = None,
    delivered_chunks: int | None = None,
    note: str | None = None,
) -> int:
    from digest.adapters.storage.feedback import load_feedback
    from digest.application.prepared_delivery import (
        claim_edition,
        held_report,
        inspect_edition,
        resolve_held_edition,
        send_prepared_edition,
    )
    from digest.config import load_config

    config = load_config(config_path)
    if phase == "held-report":
        # Read-only diagnostic for the runtime; it decides what a hold means for its schedule.
        print(json.dumps(held_report(), sort_keys=True))
        return 0
    if phase == "resolve":
        if not ready_sha or not claim_sha or outcome is None or note is None:
            raise ValueError("Resolve requires --ready-sha, --claim-sha, --outcome and --note.")
        # Validate writable attribution state before recording the resolution.
        load_feedback(".cache", strict=True)
        _strict_cache(Path(".cache/seen_articles.json"))
        summary = resolve_held_edition(
            ready_sha, claim_sha, outcome=outcome, delivered_chunks=delivered_chunks, note=note, config=config,
        )
        print(json.dumps(summary, sort_keys=True))
        return 0
    manifest, actual_sha, status = inspect_edition(warn_held=phase != "send")
    publish_outputs(edition_status=status, ready_sha256=actual_sha)
    if status == "confirmed":
        return 0
    if phase == "inspect":
        return 1 if status == "held" else 0
    if not config.telegram.enabled:
        raise ValueError("Telegram delivery is disabled; saved edition remains unsent.")
    if not ready_sha or ready_sha != actual_sha or manifest is None:
        raise ValueError("Sender requires the exact remotely persisted ready edition.")
    # Validate writable attribution state before claiming or attempting any POST.
    load_feedback(".cache", strict=True)
    _strict_cache(Path(".cache/seen_articles.json"))
    if phase == "claim":
        _, digest = claim_edition(ready_sha)
        publish_outputs(claim_sha256=digest)
        return 0
    if not claim_sha:
        raise ValueError("Sender requires the exact remotely persisted claim.")
    result = await send_prepared_edition(
        ready_sha,
        claim_sha,
        config=config,
    )
    checkpoint = ""
    if result.complete:
        checkpoint = (
            manifest["current_review_checkpoint"]
            if manifest["schema"] == 3
            else next((name for name in manifest["checkpoint_refs"] if name.endswith(".review.json")), "")
        )
    publish_outputs(edition_status="confirmed" if result.complete else result.outcome, review_checkpoint=checkpoint)
    return 0 if result.complete else 1


def validate_cli(args: Any) -> None:
    native = getattr(args, "native_phase", None)
    native_inputs = ("native_response", "native_review", "native_packet_sha",
                     "native_acceptance", "native_projection_sha")
    supplied = {name for name in native_inputs if getattr(args, name, None)}
    expected = {"export": set(), "project": set(native_inputs[:3]), "import": set(native_inputs[3:]),
                "release": {"native_packet_sha"}}
    if native:
        if supplied != expected[native] or any((args.prepare_edition, args.edition_phase, args.check,
                args.discover, args.dry_run, args.radar_only, args.reserve_issue, args.issue_reservation_sha,
                args.ready_sha, args.claim_sha, args.discovery_phase != "all", args.discovery_pending_sha,
                args.discovery_delivery_sha)):
            raise ValueError("Native phases require only their exact inputs and cannot enter another workflow.")
    elif supplied:
        raise ValueError("Native input paths/hashes require an explicit native phase.")
    if args.edition_date:
        if (not (args.prepare_edition or native == "export")
                or date.fromisoformat(args.edition_date).isoformat() != args.edition_date):
            raise ValueError("An intended UTC edition date requires prepare/native export and YYYY-MM-DD.")
        if date.fromisoformat(args.edition_date) < datetime.now(timezone.utc).date():
            raise ValueError("Cannot prepare an edition for an elapsed UTC publication day.")
    if args.prepare_edition or args.edition_phase:
        if (
            args.check
            or args.discover
            or args.dry_run
            or args.radar_only
            or args.reserve_issue
            or args.issue_reservation_sha
            or args.prepare_edition
            and args.edition_phase
        ):
            raise ValueError("Edition phases cannot be combined with legacy dispatch or preview modes.")
        from digest.config import load_config

        if load_config(args.config).telegram.delivery_mode != "compact":
            raise ValueError("Prepared editions require compact delivery mode.")
    if (args.ready_sha or args.claim_sha) and not args.edition_phase:
        raise ValueError("Edition hashes require an explicit sender phase.")
    resolve_inputs = (getattr(args, "outcome", None), getattr(args, "delivered_chunks", None),
                      getattr(args, "note", None))
    if any(value is not None for value in resolve_inputs) and args.edition_phase != "resolve":
        raise ValueError("Resolution inputs require --edition-phase resolve.")


def _engine_provenance() -> dict[str, Any]:
    from importlib.metadata import PackageNotFoundError, distribution

    from digest import __version__

    provenance: dict[str, Any] = {"version": __version__}
    try:
        raw = distribution("digest").read_text("direct_url.json")
        if raw:
            vcs = json.loads(raw).get("vcs_info", {})
            if isinstance(vcs.get("commit_id"), str):
                provenance["commit"] = vcs["commit_id"]
    except (PackageNotFoundError, ValueError):
        pass
    return provenance


def _acceptance(
    snapshot: PreparationSnapshot,
    result: ResolvedReview,
) -> Literal["selection", "abstention", "selection_incomplete"]:
    """Publication projection and editorial abstention remain distinct gates."""
    if snapshot.top_articles:
        return "selection"
    report = snapshot.review_report
    if report is None:
        return "selection_incomplete"
    return "abstention" if result.outcome == "primary_abstained" else "selection_incomplete"


def accept_preparation(
    snapshot: PreparationSnapshot,
    result: ResolvedReview,
    *,
    cache_dir: str,
    publication_date: date | None = None,
) -> AcceptedPreparation | IncompleteSelection:
    """Decide, save and verify the exact canonical work before any candidate handoff."""
    from digest.preparation import load_accepted_preparation, persist_accepted_preparation

    if snapshot.review_report != result.report:
        raise ValueError("Preparation does not bind the resolved candidate review.")
    decision = _acceptance(snapshot, result)
    if decision == "selection_incomplete":
        review_status = snapshot.review_report.status if snapshot.review_report is not None else "not_requested"
        # Retain the existing validation read and clock boundary before fetch
        # statistics, including incomplete work. Presence never proves acceptance.
        load_accepted_preparation(cache_dir, publication_date=publication_date)
        return IncompleteSelection(review_status)
    return persist_accepted_preparation(snapshot, cache_dir=cache_dir, publication_date=publication_date)
