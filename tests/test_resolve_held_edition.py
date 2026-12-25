"""Operator resolution of a held prepared edition: report, attest once, never resend."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest

from digest.adapters.storage import edition as edition_storage
from digest.application import prepared_delivery
from digest.delivery import edition
from digest.radar.summarizer import ArticleSummary
from tests.test_prepared_edition import NOW, prepare, sender_config

RESOLUTION = edition_storage.RESOLUTION_FILE


@pytest.fixture(autouse=True)
def credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "123")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "token")


@pytest.fixture(autouse=True)
def no_transport(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    stub = AsyncMock(side_effect=AssertionError("resolution must never contact Telegram"))
    monkeypatch.setattr(prepared_delivery, "send_prepared_chunk", stub)
    return stub


def receipts(tmp_path: Path, ready: str, claim: str, state: str, *, confirmed: int = 0,
             applied: bool = False, attempted: int = 1) -> str:
    value = {
        "schema": 1, "ready_sha256": ready, "claim_sha256": claim, "state": state, "attempted": attempted,
        "confirmed": [{"chunk": index, "message_id": index + 1, "owner_sha256": owner_sha()}
                      for index in range(confirmed)],
        "applied": applied,
    }
    return edition_storage.write_record(tmp_path / edition.RECEIPTS_FILE, value)


def owner_sha() -> str:
    return edition_storage.content_sha256(b"123")


def resolve(tmp_path: Path, ready: str, claim: str, outcome: str, chunks: int | None = None,
            note: str = "Checked the chat by hand.", **kwargs: Any) -> dict[str, Any]:
    return prepared_delivery.resolve_held_edition(
        ready, claim, outcome=outcome, delivered_chunks=chunks, note=note,
        config=sender_config(), cache_dir=tmp_path, now=kwargs.pop("now", NOW + timedelta(hours=2)), **kwargs,
    )


def seen(tmp_path: Path) -> dict[str, str]:
    path = tmp_path / "seen_articles.json"
    return json.loads(path.read_text()) if path.exists() else {}


def snapshot(tmp_path: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in tmp_path.iterdir() if path.is_file()}


def test_held_report_for_claim_without_receipts(tmp_path: Path) -> None:
    manifest, ready, claim = prepare(tmp_path, long=True)
    before = snapshot(tmp_path)
    report = prepared_delivery.held_report(cache_dir=tmp_path, now=NOW + timedelta(hours=30))
    assert report == {
        "status": "held", "hold": "prepared_claim", "publication_date": "2026-10-04",
        "ready_sha256": ready, "claim_sha256": claim, "claim_created_at": NOW.isoformat(),
        "hours_since_claim": 30.0, "receipt_state": "absent", "attempted": None, "confirmed_chunks": None,
        "total_payloads": len(manifest["payloads"]), "applied": None, "resolution": "absent",
        "resolvable": True, "reason": "", "max_delivered_chunks": len(manifest["payloads"]),
        "resolve_not_before": (NOW + timedelta(hours=1)).isoformat(),
    }
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize("state", ["sending", "failed", "unknown"])
def test_held_report_for_unconfirmed_unapplied_receipts(tmp_path: Path, state: str) -> None:
    _, ready, claim = prepare(tmp_path, long=True)
    receipts(tmp_path, ready, claim, state)
    report = prepared_delivery.held_report(cache_dir=tmp_path, now=NOW)
    assert (report["receipt_state"], report["attempted"], report["confirmed_chunks"], report["applied"]) == (
        state, 1, 0, False,
    )
    assert report["resolvable"] is True and report["hours_since_claim"] == 0.0


@pytest.mark.parametrize(
    ("state", "confirmed", "applied", "reason"),
    [("partial", 1, False, "confirmed chunks"), ("unknown", 0, True, "already applied"),
     ("sending", 0, True, "already applied")],
)
def test_held_report_names_holds_resolve_refuses(
    tmp_path: Path, state: str, confirmed: int, applied: bool, reason: str,
) -> None:
    _, ready, claim = prepare(tmp_path, long=True)
    receipts(tmp_path, ready, claim, state, confirmed=confirmed, applied=applied, attempted=2)
    report = prepared_delivery.held_report(cache_dir=tmp_path, now=NOW)
    assert report["resolvable"] is False and reason in report["reason"]
    with pytest.raises(ValueError, match=reason):
        resolve(tmp_path, ready, claim, "not_delivered")


def test_held_report_for_states_that_are_not_held(tmp_path: Path) -> None:
    assert prepared_delivery.held_report(cache_dir=tmp_path, now=NOW) == {"status": "missing"}
    config = SimpleNamespace(telegram=SimpleNamespace(bot_username="mybot"), radar=SimpleNamespace(language="en"))
    articles = [ArticleSummary("Title", "https://example.com/1", "Source", "AI", "Summary")]
    edition.prepare_edition(articles, config, cache_dir=tmp_path, now=NOW,
                            canonical_metadata={"contributing_sources": ["Source"]})
    assert prepared_delivery.held_report(cache_dir=tmp_path, now=NOW) == {"status": "ready"}


def test_legacy_hold_is_reported_and_never_resolved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, ready, claim = prepare(tmp_path)
    monkeypatch.setattr(edition_storage, "load_legacy", lambda cache: SimpleNamespace(state="sending", date="x"))
    report = prepared_delivery.held_report(cache_dir=tmp_path, now=NOW)
    assert report["hold"] == "legacy_compact_issue" and report["resolvable"] is False
    with pytest.raises(ValueError, match="Legacy compact issue"):
        resolve(tmp_path, ready, claim, "not_delivered")
    assert not (tmp_path / RESOLUTION).exists()


@pytest.mark.parametrize("state", [None, "sending", "failed", "unknown"])
def test_not_delivered_applies_nothing_and_finishes_the_claim(
    tmp_path: Path, no_transport: AsyncMock, state: str | None,
) -> None:
    manifest, ready, claim = prepare(tmp_path, long=True)
    receipts_sha = receipts(tmp_path, ready, claim, state) if state else None
    summary = resolve(tmp_path, ready, claim, "not_delivered")
    assert summary["status"] == "confirmed" and summary["applied_articles"] == 0
    assert summary["delivered_chunks"] == 0 and summary["total_payloads"] == len(manifest["payloads"])
    record = json.loads((tmp_path / RESOLUTION).read_text())
    assert record == {
        "schema": 1, "kind": "operator_attestation", "transport_evidence": False,
        "ready_sha256": ready, "claim_sha256": claim, "receipts_sha256": receipts_sha,
        "owner_sha256": owner_sha(), "outcome": "not_delivered", "delivered_chunks": 0,
        "total_chunks": len(manifest["payloads"]), "note": "Checked the chat by hand.",
        "resolved_at": (NOW + timedelta(hours=2)).isoformat(), "applied": True,
    }
    assert summary["resolution_sha256"] == edition_storage.content_sha256((tmp_path / RESOLUTION).read_bytes())
    assert not (tmp_path / "seen_articles.json").exists() and not (tmp_path / "feedback.json").exists()
    no_transport.assert_not_called()


def test_delivered_applies_every_article_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    manifest, ready, claim = prepare(tmp_path, long=True)
    spy = Mock(wraps=prepared_delivery._apply_outcome)
    monkeypatch.setattr(prepared_delivery, "_apply_outcome", spy)
    summary = resolve(tmp_path, ready, claim, "delivered")
    assert summary["applied_articles"] == 2 and summary["delivered_chunks"] == len(manifest["payloads"])
    assert set(seen(tmp_path)) == {item["full_hash"] for item in manifest["articles"]}
    assert spy.call_count == 1 and spy.call_args.args[1].complete
    before = snapshot(tmp_path)
    with pytest.raises(ValueError, match="(Only a held edition|already exists)"):
        resolve(tmp_path, ready, claim, "delivered")
    assert snapshot(tmp_path) == before and spy.call_count == 1


def test_partial_applies_only_articles_fully_inside_the_prefix(tmp_path: Path) -> None:
    manifest, ready, claim = prepare(tmp_path, long=True)
    total = len(manifest["payloads"])
    assert total >= 2
    expected = {item["full_hash"] for item in manifest["articles"] if max(item["covering_chunks"]) < 1}
    assert expected and expected != {item["full_hash"] for item in manifest["articles"]}
    summary = resolve(tmp_path, ready, claim, "partial", 1)
    assert summary["applied_articles"] == len(expected)
    assert set(seen(tmp_path)) == expected
    from digest.adapters.storage.feedback import load_feedback

    assert set(load_feedback(str(tmp_path), strict=True).article_source_map) == expected


@pytest.mark.parametrize(
    ("outcome", "chunks", "message"),
    [
        ("partial", None, "partial with"), ("partial", 0, "partial with"), ("partial", 99, "partial with"),
        ("delivered", 1, "delivered"), ("not_delivered", 1, "not_delivered"), ("sent", None, "outcome"),
    ],
)
def test_invalid_outcomes_write_nothing(tmp_path: Path, outcome: str, chunks: int | None, message: str) -> None:
    _, ready, claim = prepare(tmp_path, long=True)
    before = snapshot(tmp_path)
    with pytest.raises(ValueError, match=message):
        resolve(tmp_path, ready, claim, outcome, chunks)
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize("note", ["", "   ", "x" * 501])
def test_note_is_required_and_bounded(tmp_path: Path, note: str) -> None:
    _, ready, claim = prepare(tmp_path)
    with pytest.raises(ValueError, match="note"):
        resolve(tmp_path, ready, claim, "not_delivered", note=note)
    assert not (tmp_path / RESOLUTION).exists()


def test_mismatched_bindings_and_unheld_editions_are_refused(tmp_path: Path) -> None:
    _, ready, claim = prepare(tmp_path)
    with pytest.raises(ValueError, match="hash mismatch"):
        resolve(tmp_path, "0" * 64, claim, "not_delivered")
    with pytest.raises(ValueError, match="hash mismatch"):
        resolve(tmp_path, ready, "0" * 64, "not_delivered")
    assert not (tmp_path / RESOLUTION).exists()
    (tmp_path / edition.CLAIM_FILE).unlink()
    with pytest.raises(ValueError, match="Only a held edition"):
        resolve(tmp_path, ready, claim, "not_delivered")


def test_resolution_bound_to_receipts_bytes(tmp_path: Path) -> None:
    _, ready, claim = prepare(tmp_path)
    resolve(tmp_path, ready, claim, "not_delivered")
    receipts(tmp_path, ready, claim, "sending")
    with pytest.raises(ValueError, match="Invalid edition resolution"):
        edition.inspect_edition(cache_dir=tmp_path, now=NOW)


async def test_resolved_edition_is_finished_but_never_resent(tmp_path: Path) -> None:
    _, ready, claim = prepare(tmp_path)
    resolve(tmp_path, ready, claim, "delivered")
    assert edition.inspect_edition(cache_dir=tmp_path, now=NOW + timedelta(hours=3))[2] == "confirmed"
    assert edition.inspect_edition(cache_dir=tmp_path, now=NOW + timedelta(days=1))[2] == "expired"
    assert prepared_delivery.held_report(cache_dir=tmp_path, now=NOW) == {"status": "confirmed"}
    with pytest.raises(ValueError, match="resolution already exists"):
        edition.claim_edition(ready, cache_dir=tmp_path, now=NOW)
    with pytest.raises(ValueError, match="resolved by operator attestation"):
        await edition.send_prepared_edition(ready, claim, cache_dir=tmp_path, config=sender_config(), now=NOW)
    config = SimpleNamespace(telegram=SimpleNamespace(bot_username="mybot"), radar=SimpleNamespace(language="en"))
    articles = [ArticleSummary("Next", "https://example.com/next", "Source", "AI", "Next day")]
    with pytest.raises(ValueError, match="held or confirmed today"):
        edition.prepare_edition(articles, config, cache_dir=tmp_path, now=NOW,
                                canonical_metadata={"contributing_sources": ["Source"]})
    _, next_ready = edition.prepare_edition(
        articles, config, cache_dir=tmp_path, now=NOW + timedelta(days=1),
        canonical_metadata={"contributing_sources": ["Source"]},
    )
    assert not (tmp_path / RESOLUTION).exists() and not (tmp_path / edition.CLAIM_FILE).exists()
    assert edition.inspect_edition(cache_dir=tmp_path, now=NOW + timedelta(days=1))[1:] == (next_ready, "ready")


def test_orphaned_resolution_fails_closed(tmp_path: Path) -> None:
    _, ready, claim = prepare(tmp_path)
    resolve(tmp_path, ready, claim, "not_delivered")
    (tmp_path / edition.CLAIM_FILE).unlink()
    with pytest.raises(ValueError, match="Orphaned"):
        edition.inspect_edition(cache_dir=tmp_path, now=NOW)
    (tmp_path / edition.READY_FILE).unlink()
    with pytest.raises(ValueError, match="Orphaned"):
        edition.inspect_edition(cache_dir=tmp_path, now=NOW)


@pytest.mark.parametrize("crash", ["accounting", "finalize"])
def test_crash_before_finalize_stays_held_and_refuses_second_resolution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, crash: str,
) -> None:
    manifest, ready, claim = prepare(tmp_path, long=True)
    original_write = edition_storage.write_record

    def fail_finalize(path: Path, value: dict[str, Any], *, exclusive: bool = False) -> str:
        if value.get("kind") == "operator_attestation" and value.get("applied") is True:
            raise OSError("disk lost")
        return original_write(path, value, exclusive=exclusive)

    with monkeypatch.context() as patched, pytest.raises(OSError):
        if crash == "accounting":
            patched.setattr(prepared_delivery, "_apply_outcome", Mock(side_effect=OSError("disk lost")))
        else:
            patched.setattr(edition_storage, "write_record", fail_finalize)
        resolve(tmp_path, ready, claim, "delivered")
    assert json.loads((tmp_path / RESOLUTION).read_text())["applied"] is False
    if crash == "finalize":
        assert set(seen(tmp_path)) == {item["full_hash"] for item in manifest["articles"]}
    applied = snapshot(tmp_path)
    assert edition.inspect_edition(cache_dir=tmp_path, now=NOW)[2] == "held"
    assert "operator resolution incomplete" in caplog.text
    report = prepared_delivery.held_report(cache_dir=tmp_path, now=NOW)
    assert report["resolution"] == "unfinalized" and report["resolvable"] is False
    with pytest.raises(ValueError, match="already exists"):
        resolve(tmp_path, ready, claim, "delivered")
    config = SimpleNamespace(telegram=SimpleNamespace(bot_username="mybot"), radar=SimpleNamespace(language="en"))
    articles = [ArticleSummary("Next", "https://example.com/next", "Source", "AI", "Next day")]
    with pytest.raises(ValueError, match="held"):
        edition.prepare_edition(articles, config, cache_dir=tmp_path, now=NOW + timedelta(days=1),
                                canonical_metadata={"contributing_sources": ["Source"]})
    assert snapshot(tmp_path) == applied


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["delivered", "not_delivered", "partial_before", "partial_after"])
async def test_supplement_slot_is_closed_without_fabricated_proof(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, outcome: str,
) -> None:
    from tests.test_prepared_edition import supplement_edition

    pending, manifest, ready, now = await supplement_edition(tmp_path, monkeypatch)
    _, claim = edition.claim_edition(ready, now=now)
    coverage = manifest["supplement"]["coverage"]["covering_chunks"]
    total = len(manifest["payloads"])
    chunks = {"delivered": None, "not_delivered": None,
              "partial_before": coverage[-1] + 1, "partial_after": coverage[-1]}[outcome]
    assert chunks is None or 1 <= chunks < total
    prepared_delivery.resolve_held_edition(
        ready, claim, outcome=outcome.split("_")[0] if chunks else outcome, delivered_chunks=chunks,
        note="Compared the chat with the ready payloads.", config=sender_config(), now=now + timedelta(hours=2),
    )
    saved = json.loads(Path(pending.attempt).read_text())
    if outcome in {"delivered", "partial_before"}:
        assert saved["supplement_status"] == "consumed"
        assert "consumed_chunks" not in saved["fragment"]
        assert saved["fragment"]["consumed_resolution"]["claim_sha256"] == claim
    else:
        assert saved["supplement_status"] == "archive_only"
        assert saved["supplement_reason"] == "held_edition_resolved_undelivered"
    assert edition.inspect_edition(now=now + timedelta(hours=2))[2] == "confirmed"
    from digest.application.supplement import pending_fragment

    assert pending_fragment("digests", now.date() + timedelta(days=1), now=now)[1] == "no_pending_fragment"


@pytest.mark.asyncio
async def test_supplement_reservation_mismatch_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_prepared_edition import supplement_edition

    pending, _, ready, now = await supplement_edition(tmp_path, monkeypatch)
    _, claim = edition.claim_edition(ready, now=now)
    record = json.loads(Path(pending.attempt).read_text())
    record["fragment"]["included_ready"] = "f" * 64
    Path(pending.attempt).write_text(json.dumps(record))
    assert prepared_delivery.held_report(now=now)["resolvable"] is False
    with pytest.raises(ValueError, match="supplement reservation"):
        prepared_delivery.resolve_held_edition(
            ready, claim, outcome="not_delivered", delivered_chunks=None, note="n", config=sender_config(),
            now=now + timedelta(hours=2),
        )
    assert not Path(".cache", RESOLUTION).exists()


@pytest.mark.asyncio
async def test_cli_phases_report_and_resolve(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    from digest.edition_runtime import delivery_phase

    monkeypatch.chdir(tmp_path)
    _, ready, claim = prepare(tmp_path / ".cache")
    config = sender_config()
    monkeypatch.setattr("digest.config.load_config", lambda path: config)
    monkeypatch.setattr(prepared_delivery, "_instant", lambda now: NOW + timedelta(hours=1))
    assert await delivery_phase("held-report", "config.yaml", None, None) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "held" and report["resolvable"] is True
    with pytest.raises(ValueError, match="Resolve requires"):
        await delivery_phase("resolve", "config.yaml", ready, claim, outcome="delivered")
    assert await delivery_phase(
        "resolve", "config.yaml", ready, claim, outcome="delivered", note="Saw the issue in the chat.",
    ) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "confirmed"
    assert await delivery_phase("held-report", "config.yaml", None, None) == 0
    assert json.loads(capsys.readouterr().out) == {"status": "confirmed"}


def test_resolution_inputs_require_the_resolve_phase() -> None:
    from digest.cli.arguments import parse_args
    from digest.edition_runtime import validate_cli

    with pytest.raises(ValueError, match="require --edition-phase resolve"):
        validate_cli(parse_args(["--outcome", "delivered"]))


def test_rejected_first_chunk_applied_with_empty_coverage_is_resolvable(
    tmp_path: Path, no_transport: AsyncMock,
) -> None:
    # A 4xx on the first chunk of a main-only edition leaves `failed`, nothing confirmed and
    # `applied: true`; the sender's accounting counted nothing and stopped, so only 0 is true.
    _, ready, claim = prepare(tmp_path, long=True)
    receipts(tmp_path, ready, claim, "failed", applied=True)
    report = prepared_delivery.held_report(cache_dir=tmp_path, now=NOW)
    assert report["resolvable"] is True and report["applied"] is True and report["max_delivered_chunks"] == 0
    before = snapshot(tmp_path)
    with pytest.raises(ValueError, match="exceed what the persisted receipts allow"):
        resolve(tmp_path, ready, claim, "delivered")
    assert snapshot(tmp_path) == before
    summary = resolve(tmp_path, ready, claim, "not_delivered")
    assert summary["status"] == "confirmed" and summary["applied_articles"] == 0 and not seen(tmp_path)
    no_transport.assert_not_called()


def test_unknown_receipts_bound_the_prefix_to_the_attempted_chunk(tmp_path: Path) -> None:
    manifest, ready, claim = prepare(tmp_path, long=True)
    assert len(manifest["payloads"]) > 2
    receipts(tmp_path, ready, claim, "unknown", attempted=1)
    before = snapshot(tmp_path)
    with pytest.raises(ValueError, match="exceed what the persisted receipts allow"):
        resolve(tmp_path, ready, claim, "partial", 2)
    assert snapshot(tmp_path) == before
    assert resolve(tmp_path, ready, claim, "partial", 1)["delivered_chunks"] == 1


def test_young_claim_is_refused_so_a_live_sender_cannot_be_raced(tmp_path: Path) -> None:
    _, ready, claim = prepare(tmp_path, long=True)
    before = snapshot(tmp_path)
    with pytest.raises(ValueError, match="younger than the resolve floor"):
        resolve(tmp_path, ready, claim, "not_delivered", now=NOW + timedelta(minutes=59))
    assert snapshot(tmp_path) == before
    assert resolve(tmp_path, ready, claim, "not_delivered", now=NOW + timedelta(hours=1))["status"] == "confirmed"


def test_corrupt_stats_refuse_before_any_resolution_write(tmp_path: Path) -> None:
    _, ready, claim = prepare(tmp_path, long=True)
    (tmp_path / "source_stats.json").write_text("{not json")
    with pytest.raises(ValueError):
        resolve(tmp_path, ready, claim, "delivered")
    assert not (tmp_path / RESOLUTION).exists()


@pytest.mark.asyncio
async def test_sender_stops_before_accounting_when_a_resolution_appears(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    manifest, ready, claim = prepare(tmp_path, long=True)
    calls = 0

    async def send_and_race(*args: Any, **kwargs: Any) -> tuple[str, int]:
        nonlocal calls
        calls += 1
        if calls == 1:
            (tmp_path / RESOLUTION).write_text("{}")
        return "sent", calls

    monkeypatch.setattr(prepared_delivery, "send_prepared_chunk", send_and_race)
    with pytest.raises(ValueError, match="resolved by operator attestation"):
        await prepared_delivery.send_prepared_edition(ready, claim, config=sender_config(), cache_dir=tmp_path,
                                                      now=NOW)
    assert not seen(tmp_path)
    stored = json.loads((tmp_path / edition.RECEIPTS_FILE).read_text())
    assert stored["applied"] is False
