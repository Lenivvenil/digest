# Publish and recover an edition

Prepare accepted work, publish its frozen bytes through the managed barriers, and inspect retained evidence if any step is interrupted.

- [Prepare and publish](#ordinary-preparation): acceptance → remote ready proof → claim → remote claim proof → send → persist outcome
- [Inspect an interrupted edition](#inspect-an-interrupted-edition): read-only command, then the complete recovery matrix
- [Resolve a held claim](#resolve-a-held-claim): report, decide from the chat, record the decision once
- [Collect feedback and decide on sources](#feedback-and-source-decisions), or [discover new sources](#source-discovery)
- [Upgrade without losing evidence](#upgrades-and-retained-state)

Run commands from the private runtime working directory that owns `config.yaml`,
`.cache/` and the output archive. New runtime? Start with [configuration](CONFIGURATION.md#runtime-configuration)
and the [safe quick start](../README.md#try-it-safely).

## Choose the scenario

| Task | Entry | Important boundary |
| --- | --- | --- |
| Prepare the ordinary review-led edition | `python -m digest --prepare-edition` with review enabled, review-led-only mode and compact delivery | Does collection/model/presentation work as needed, but does not send. |
| Inspect, claim or send a frozen edition | `python -m digest --edition-phase inspect\|claim\|send` | Sending consumes exact persisted ready/claim hashes and makes no model call. |
| Report or resolve a held claim | `python -m digest --edition-phase held-report\|resolve` | Never contacts Telegram. Resolve records an operator attestation once and never resends. |
| Preview Radar output | `python -m digest --dry-run --radar-only` | Can fetch sources and call models. It is not a no-network check. |
| Run an independent report-only comparison | `python -m digest.review_trial` | Uses independently pinned review slots; it does not publish a primary edition. |
| Resume an admitted supplementary comparison | `python -m digest.review_resume` | Uses a saved checkpoint and a separately persisted attempt marker. |
| Propose sources | `python -m digest --discover` | Saves proposals and requests approval; it does not activate them. |
| Run legacy direct/category delivery | Ordinary non-prepared invocation with its configured mode | Retains different transport, Markdown and guard rules. Do not mix it into the prepared protocol. |

The `--check` command probes feeds. To validate configuration without external calls,
use the disabled example and commands in the quick start. Model routes, credentials,
source activation and schedules belong to the operator's runtime.

## Ordinary preparation

<a id="review-led-delivery-without-legacy-enrichment"></a>

The ordinary mode uses `review.enabled: true`, `review.review_led_only: true` and
`telegram.delivery_mode: compact`. First pin both slots using the
[ordinary review route example](CONFIGURATION.md#ordinary-review-routes).
It does not generate legacy category summaries or wait for an independent comparison
before preparing selected cards.

The managed runtime owns feedback collection, durable persistence and acknowledgement
of the exact saved batch. Pass `--feedback-precollected` whenever that separate stage
owns ingestion, including if its optional collection/persistence/acknowledgement fails,
so preparation cannot consume another uncommitted batch. The flag skips polling; it
does not certify prior success. Without it, preparation uses its normal feedback path.
See the [feedback sequence](#feedback-and-source-decisions); local saving alone is not
a remote persistence guarantee.

```sh
python -m digest --config config.yaml --feedback-precollected --prepare-edition
```

Preparation processes feedback/approved source changes before recovery. It then
prefers an existing ready/claimed edition, or a matching accepted preparation,
before fresh collection. A completed candidate report is a different object: it
is considered after collection and current eligibility reconciliation.

A fresh packet uses one primary attempt and, only if primary output is invalid or
unavailable, at most one configured secondary fallback. A primary that fails with a
single HTTP 500, 502, 503 or 504 is retried once before the fallback, when at least
120 seconds plus the translation timeout remain before `PREPARATION_DEADLINE`;
429, authorization errors, timeouts and invalid output go straight to the fallback. The resulting report can
remain `incomplete` for independent comparison even when its cards are usable.

With [`review.shortlist.enabled`](CONFIGURATION.md#title-shortlist), a fresh packet
is preceded by one title-only request, plus at most one secondary attempt, that only
reorders which unseen items fill the packet. The `Title shortlist:` log line records
its outcome, offered and picked counts, weighted payload size, route and usage.
Candidate status, eligibility and dispositions are unaffected, and any failure plans
today's packet. On a day when every attempt fails, preparation makes at most five
review-stage requests (two shortlist, the primary, its one 5xx retry and the
fallback) plus `translation.max_calls`. A recovered candidate report skips the
shortlist.

| Editorial result | Preparation outcome |
| --- | --- |
| Valid selected cards, including a validated partial result | Save canonical work, then attempt presentation/archive/freeze. Rejected or unresolved items remain visible in review/candidate evidence. |
| Valid primary abstention with complete required disposition evidence | Save an accepted empty preparation; return no ready edition. Repeating the same publication window does not select another packet. Older packets without disposition capture retain their existing compatibility behavior; fresh candidate packets record attempts. |
| Primary invalid/unavailable; secondary supplies valid selected cards | The permitted fallback supplies cards with its actual provenance; independent comparison is still incomplete. |
| Primary invalid/unavailable; secondary only abstains | Remains incomplete. It is not an accepted no-news result. |
| No usable selection, unfinished output or unresolved empty metadata | Retain unfinished evidence; no ready edition. Ordinary candidate validation failure reports `selection_incomplete`. |
| No eligible candidates | No edition is created. This is not evidence that all sources succeeded or every observed item received an editorial judgment. |

`no_ready` is a publication outcome, not a universal no-news verdict. In particular,
the supported category path also retains its existing `no_ready` result for empty
or failed category analysis. Inspect the saved review/checkpoint and logs before
assigning an editorial meaning to that status.

### What preparation preserves

- `.cache/pending_preparation.json` contains accepted canonical work for the intended
  publication day. It is the recovery point after translation, attribution, archive
  or render failure.
- `.cache/prepared_edition.json` contains the final Telegram payloads and their
  evidence/archive bindings. It is the only input the prepared sender may publish.
- The review archive and candidate proof explain which occurrence and response
  support the accepted cards. A source quote cannot validate unrelated generated claims.

The accepted checkpoint is removed after successful readiness freeze. A valid empty
accepted checkpoint remains until its publication day is past. Corrupt or mismatched
active work raises a failure; it is not silently replaced by another selection.

### Intended publication day

Without `--edition-date`, preparation targets today in UTC. Use
`--prepare-edition --edition-date YYYY-MM-DD` to prepare a later day explicitly.
The ready edition remains `pending_window` until that day's 00:00 UTC and expires at
the end of that day. A preparation made just before midnight does not receive another
24 hours merely because it was created late.

A confirmed/applied edition can permit preparation for a later day. An unresolved
claimed edition blocks replacement, including on a later day. There is one active
record set, not a queue of independently sendable editions.

## External editorial candidate

**Explicit engine capability; runtime adoption is a separate deployment decision.** The explicit
`--native-phase export|project|import|release` path is an alternative to ordinary provider
preparation, not an additional step that runs implicitly. It requires the same
compact prepared-delivery ownership and does not set up a schedule or send messages.
See the [draft decision](decisions/0005-optional-presentation-translation.md#draft-source-authoritative-external-editorial-path-55)
and [exact state contract](STATE_AND_EFFECTS.md#external-editorial-candidate).

1. Export the current planned packet before provider dispatch. The source packet
   and full occurrence bindings are private runtime evidence. Supply those exact
   bytes to an authorized external editor, not prior answers or evaluation labels.
2. Project its unchanged response with complete independent per-card source-review
   evidence. The projection fixes the actual reader composition and deterministic
   source/date notices. Versioned optional closing/comparison content needs its own
   exact source-review verdict and current activation/publication eligibility;
   historical unvalidated optional blobs remain withheld. The projection is not ready.
3. Obtain independent machine-readable editorial acceptance of that exact projection.
   This may run autonomously; no human approval of every edition is required by this
   interface. The runtime must authenticate its handoff and retain the expected hashes.
4. Import only those accepted bytes. The engine rechecks current eligibility, writes
   the identical Markdown presentation when enabled, and freezes a gated native-ready
   edition. Then the existing remote ready → claim → remote claim → send barriers
   apply unchanged. No native phase sends or calls an external model API.

Use `python -m digest --help` for the explicit file/hash arguments. Do not combine
native phases with ordinary preparation, legacy dispatch, discovery, preview or
sender flags. Missing acceptance, changed text, mismatched hashes, changed eligibility
or corrupt pending state is a hold, not permission to repair evidence or rerun a model.

Before importing a verdict, verify the runtime's supported transport for retaining
its original result and expected hash anchors. A displayed transcript, manually
transcribed JSON, locally reconstructed file or matching hash alone does not
authenticate the originating result. If required provenance cannot be established,
preserve the attempt and hold before import or send. Do not rewrite output,
normalize bytes or repeat an already-started semantic attempt to manufacture missing
evidence.

| Phase | Required inputs | Result |
| --- | --- | --- |
| `export` | Configuration; optional `--edition-date` | Retained packet path/hash; may fetch configured sources, but calls no model. |
| `project` | `--native-response`, `--native-review`, `--native-packet-sha` | Exact composition path/hash, or a retained no-ready result. |
| `import` | `--native-acceptance`, `--native-projection-sha` | Verified native-ready path/hash after archive/freeze; never a send. |
| `release` | `--native-packet-sha` | Durable release evidence for eligible terminal/expired work only. |

The external producer/reviewer must follow the [native handoff formats](STATE_AND_EFFECTS.md#native-handoff-formats).
Preserve original failures and pending artifacts; do not copy earlier local prototype
ready files into this route or production. A supported `release` phase can end only
an all-rejected or expired handoff, identified by its exact packet hash. It durably
records the release and preserves all evidence/candidate work; it cannot release
active ready/claim/uncertain-delivery state, generate content or send anything.
Scheduling any next attempt is a separate runtime policy, not an implicit retry.

Optional content cannot rescue an edition with no accepted main cards. An approved
closing is separate from every proposed main card, requires exact source approval
and supported credit, and follows the main cards. A comparison uses two retained
main-card sources, is positioned before any closing, and is omitted if disabled,
unaccepted, dependent on excluded work, or unable to preserve existing chunk/credit
obligations. The final acceptance binds the resulting subset, not the original
writer's proposed composition. Archive and Telegram use that same admitted content.

The engine does not select an external vendor, guarantee scheduled agent availability
or prove free entitlement. A runtime adoption must explicitly own the editorial
handoff and its existing account allowance, source acquisition, remote durability and
the disposition of optional existing stages. This candidate does not silently remove
Irritator, feedback or discovery from the product or change their production settings.

## Persist, claim and send

The engine writes local files. The managed runtime must establish remote durability
before the next irreversible step. Use its existing persistence workflow rather than
inventing a resend path around a failed push.

| Boundary | Required remote evidence | Next engine operation |
| --- | --- | --- |
| Readiness | Successfully persisted `.cache/prepared_edition.json` and its referenced archive/evidence, with the exact ready-file SHA-256 verified from the remote revision | Create the claim. |
| Claim | Successfully persisted `.cache/prepared_edition_claim.json`, with ready and claim hashes verified from the same remote revision | First send in the continuing managed attempt. |
| Outcome | Persisted receipts and resulting feedback, delivered cache and accounting, including partial/failure states | Inspect completion; optional work must not discard this evidence. |

The workflow-provided `READY_SHA` and `CLAIM_SHA` below are SHA-256 hashes of whole
file bytes. They are not the edition ID or the manifest's internal content hash.
An existing local Git object or locally calculated hash alone does not prove a
successful remote push.

```sh
python -m digest --config config.yaml --edition-phase claim --ready-sha "$READY_SHA"
# Persist the claim and verify both hashes from the successful remote revision.
python -m digest --config config.yaml --edition-phase send --ready-sha "$READY_SHA" --claim-sha "$CLAIM_SHA"
# Persist receipts and resulting operational state, including on partial failure.
```

Claiming validates the edition window and referenced evidence before creating an
immutable claim. Sending validates the exact ready/claim bindings, owner, bot and
checkpoint bytes. It creates `sending` receipts before POST, records attempted count
before each chunk, and records each known positive matching-chat confirmation afterward.
The prepared transport does not retry or switch to plaintext.

Complete article coverage and complete edition transport are different. Every chunk
covering an article must be confirmed before its identity is attributed. A final
notice can fail after all article cards were delivered. After transport, the prepared sender owns exact-receipt application of known
coverage and the final `applied` marker. Reporting results do not authorize replay;
see the [receipt-owned effect contract](STATE_AND_EFFECTS.md#output-effect-matrix).

## Inspect an interrupted edition

Start with the read-only command below. Then match the retained evidence to the
[recovery matrix](#delivery-states-and-recovery); a status or missing receipt alone
cannot establish what reached Telegram.

### Inspect without publishing

Inspection performs no collection, model request or Telegram POST. The command
publishes `edition_status` and `ready_sha256` through `GITHUB_OUTPUT`; its exit code
alone distinguishes neither all normal states nor all failure causes. Outside a
managed job, capture those outputs in a temporary file:

```sh
digest_inspection_output=$(mktemp)
GITHUB_OUTPUT="$digest_inspection_output" python -m digest --config config.yaml --edition-phase inspect
cat "$digest_inspection_output"
rm -f "$digest_inspection_output"
```

A held inspection returns exit code 1; ordinary `missing`, `ready`, `pending_window`,
`confirmed` and `expired` inspection returns 0. Malformed/binding errors fail rather
than inventing a valid state. In a shell using automatic exit-on-error, retain the
inspection output even when the command reports a hold.

### Inspect a failed translation

Preserve the referenced translation sidecar and exact engine/config revision.
`error_kind: provider_failure` with HTTP 429 records a provider rejection, not a
translation-validation failure. New Groq failures may include the bounded
[`http_rejection.quota` detail](decisions/0020-explicit-model-execution.md#optional-named-groq-quota-facts-55):
one positively parsed quota dimension and numeric limit/used/requested values.
They are provider-reported claims, not a billing/entitlement audit. The separate
body `retry_hint_seconds` is diagnostic only; existing header-based waiting stays
unchanged. Missing detail means unknown, even when remaining-count headers look
full. Unknown message grammar is intentionally omitted instead of saving raw
error text. Never clear a terminal cache or rerun a failure merely to collect
diagnostics. Successful later translation does not explain an earlier rejection.

## Resolve a held claim

A claim has no expiry. After an interrupted send, inspection reports `held` every day
and the managed workflow prepares and claims nothing until the claim is resolved.
The engine cannot know what reached the chat, so the operator decides from evidence
and records that decision once. Resolve never contacts Telegram, never resends and
never changes the ready or claim records.

### See the hold

```sh
python -m digest --config config.yaml --edition-phase held-report
```

It prints one JSON object and exits 0. When the edition is not held the object is
`{"status": "<status>"}`. A held prepared claim adds `publication_date`,
`ready_sha256`, `claim_sha256`, `claim_created_at`, `hours_since_claim`,
`receipt_state` (`absent` without receipts), `attempted`, `confirmed_chunks`
(both `null` without receipts), `total_payloads`, `applied`, `resolution`
(`absent` or `unfinalized`), `resolvable`, `reason`, `max_delivered_chunks` and
`resolve_not_before`. A legacy compact hold reports
`"hold": "legacy_compact_issue"` and is never resolvable here.

### Find the evidence

- The workflow run log of the publication day: whether the send step started, which
  chunk it reached and how it ended.
- The Telegram chat: which messages of that day's edition are visible. Compare them
  with `payloads` in `.cache/prepared_edition.json`, in order.
- `.cache/prepared_edition.json`, `prepared_edition_claim.json` and, when present,
  `prepared_edition_receipts.json` in the runtime revision. `total_payloads` is the
  number of chunks.

Chunks are sent strictly in order and sending stops at the first failure, so the
visible messages are always the first N chunks.

Two limits protect against a wrong reading. Resolve refuses a claim younger than one
hour (`resolve_not_before`), so it can never race a send that is still running. And N
may not exceed `max_delivered_chunks`: any number when no receipts were persisted, 0
after a definite rejection (`failed`), and at most `attempted` for `sending` or
`unknown`. If the chat shows more than that, stop and inspect by hand.

### Decide

| What the chat shows | Command |
| --- | --- |
| No message of that edition | `--outcome not_delivered` |
| Every chunk | `--outcome delivered` |
| Only the first N chunks, 1 ≤ N < total | `--outcome partial --delivered-chunks N` |
| `resolvable` is false: receipts with a confirmed chunk, applied receipts other than a rejected first chunk, or an unfinalized resolution | Inspect by hand as before; see [why an unapplied receipt needs inspection](#why-an-unapplied-receipt-needs-inspection). |

```sh
python -m digest --config config.yaml --edition-phase resolve \
  --ready-sha "$READY_SHA" --claim-sha "$CLAIM_SHA" \
  --outcome partial --delivered-chunks 1 \
  --note "Run log stops after chunk 1; the chat shows the first message only."
```

`READY_SHA` and `CLAIM_SHA` are the hashes from the held report. The note is
required, up to 500 characters; write down what you saw. Then persist `.cache/`
through the runtime as after a send.

Resolve first writes `.cache/edition_resolution.json` exclusively with
`applied: false`. The record binds the ready, claim and receipts bytes and the owner,
and says it is an operator attestation, not transport evidence. Resolve then applies
accounting through the same code as a real send, only for articles whose every chunk
is inside the attested prefix (`not_delivered` applies nothing). A reserved supplement
is consumed when its chunks are inside the prefix and archived otherwise, so it is
never sent again. Finally the record is rewritten with `applied: true`. A crash before
that last write leaves the edition held and refuses a second resolution, so
accounting cannot run twice.

A finalized resolution counts as a finished claim: inspection reports `confirmed`
until the window ends and `expired` after, and the next day's preparation replaces it.
Claim and send still refuse that edition, and it cannot be the origin of a later
investigation because it has no transport receipts.

## Delivery states and recovery

<a id="prepared-editions-and-delivery-recovery-120"></a>

The inspector keeps its conservative status contract and adds a bounded warning for
valid prepared holds. It distinguishes unresolved dispatch, incomplete application,
and an applied marker with incomplete transport. The warning uses already-read
records: state, persisted attempted/confirmed/total chunks, fully covered articles
and existing evidence filenames. Absent receipt counts are unknown, not zero.
Unrecorded transport effects and the accounting write prefix cannot be inferred.
Inspect the retained files, bindings and workflow attempt; never treat missing
receipts or marker presence as permission to resend or reapply. Legacy compact
holds and malformed-binding errors retain their separate existing behavior.

| Observed evidence | Meaning | Safe next action |
| --- | --- | --- |
| No ready file, claim or receipts; no active accepted checkpoint | No recoverable prepared edition is present. | Use the normal preparation path within its existing budget. Inspect collection/review outcomes if it again returns no ready edition. |
| Valid matching `pending_preparation.json`; no active ready/claimed edition | Canonical work was accepted but presentation/freeze is unfinished, or it is an accepted empty result. | Run preparation for the same intended day. It resumes accepted work; empty acceptance remains no-ready for that day. Do not rerun selection to replace it. |
| Missing, replaced or mismatched accepted preparation reference | The active saved work does not match the supplied reference, or its requested publication day is invalid. | Inspect and preserve the checkpoint and failure evidence. Do not clear/rewrite it to bypass verification. No new ready/receipt hold is created; category fetch statistics/map may already have been written before entry verification failed. |
| `selection_incomplete`, without accepted preparation | A usable editorial result was not accepted. | Retain candidate/review evidence and diagnose the recorded failure. A later admitted preparation may continue; [inspect candidate continuation](ADVANCED_OPERATIONS.md#candidate-continuation). The result must not be reported as editorial rejection or accepted no-news. |
| Unclaimed `pending_window` edition | Frozen content targets a future UTC day. | Preserve it and wait for the publication window. Do not claim or send early. |
| Unclaimed eligible `ready` edition | Content is frozen but not yet reserved. | Verify the remote ready/evidence revision, then use the normal claim/persist/send sequence. Claim validation still checks referenced bytes. |
| A new claim created and persisted by the current uninterrupted managed attempt; no receipts yet | The workflow is between its claim barrier and first send. | Continue that same attempt with the verified ready and claim hashes. This is not recovery of an old unknown attempt. |
| A claim rediscovered after interruption; absent receipts | The earlier process may have sent before its local outcome was retained remotely. Inspection reports held. | Preserve the records, check the run log and the chat, then record the decision with [resolve](#resolve-a-held-claim). Do not reclaim, regenerate or treat absent receipts as proof of no delivery. |
| Receipts `sending`, `unknown` or `failed` with no confirmed chunk and `applied: false`, or `failed` with no confirmed chunk and `applied: true` (a rejected first chunk, where accounting counted nothing) | Transport is unfinished or uncertain and nothing was applied. Later automatic publication is held. | Check the run log and the chat, then record the decision with [resolve](#resolve-a-held-claim). Never rerun the sender. |
| Receipts with a confirmed chunk, or `sending`/`unknown` receipts already `applied: true` | Some transport is known and accounting may have run. Later automatic publication is held. | Preserve attempted/confirmed prefixes and matching message IDs. Inspect by hand; resolve refuses these. Never rerun the sender blindly, including for a later day. |
| Unfinalized `.cache/edition_resolution.json` (`applied: false`) | A resolution started but its accounting, supplement or final-marker write did not finish. | Inspect the write prefix as for an unapplied receipt. A second resolution is refused. |
| Finalized resolution (`applied: true`) | The operator attested the chat outcome and its accounting completed. | Same as confirmed and applied receipts: a no-op today, a later day prepares normally. Claim and send still refuse it. |
| Receipts `confirmed` with `applied: false` | Telegram transport completed, but operational-state writes or the final applied marker did not finish. | Preserve receipts and compare current feedback, statistics, lifecycle and delivered-cache records with the saved write order. There is no general automatic reconciliation command; blind reapplication can double-count a persisted prefix. |
| Matching prepared receipts `confirmed` and `applied: true` within the publication window | The edition and its application completed. | Treat inspection as a no-op. Do not send again. Preparation for a later intended day can proceed through the normal guard. |
| Expired unclaimed edition, or expired confirmed/applied edition | It is no longer eligible for sending. | Prepare a later/current permitted day normally. Do not reset unresolved claims: they remain held rather than becoming safe through expiry. |
| Corrupt/unsupported JSON, wrong owner, orphan claim/receipts, or mismatched hashes/references | The saved objects cannot establish a coherent publication attempt. | Retain the files and restore/repair only from verified matching evidence after checking possible external sends. Do not delete a marker or substitute unrelated older state to bypass validation. |
| Legacy `.cache/compact_issue.json` is reserved/sending/partial/unknown, or already confirmed for the relevant day | A legacy direct-compact attempt also constrains publication. | Inspect that legacy attempt. Switching to prepared mode or deleting the old marker is not a recovery procedure. |

A confirmed legacy marker may also produce the inspector's `confirmed` result;
verify which record supplied it before expecting prepared receipts or a manifest.

### Why an unapplied receipt needs inspection

Prepared application writes feedback, source statistics, optional lifecycle state,
and the delivered cache in that order, then marks receipts applied. If the third
write fails, the first two may already be present. A subsequent unconditional repeat
is not a transaction rollback and can count the same delivery again. The held state
exists to make that uncertainty visible.

Use the [current effect matrix](STATE_AND_EFFECTS.md#output-effect-matrix) and
retained Git/run evidence to establish what actually persisted. Recovery requires a
reviewed resolution of that specific prefix; this guide supplies no marker-reset or
blind resend command. The [resolve phase](#resolve-a-held-claim) covers only holds
where nothing was confirmed or applied.

For direct/card runs, read the [legacy delivery caveats](STATE_AND_EFFECTS.md#legacy-delivery-caveats)
before rerunning after an uncertain send or a missing archive.

## Walk through the boundaries

This illustrative walkthrough follows a selected card through the existing contract.
It is a reader aid, not a new live-run or recovery procedure; no receipt or production
success is implied.

1. **Selection is accepted; presentation fails.** Retain `pending_preparation.json`.
   Same-day preparation resumes presentation without selecting again. A missing cache
   may still require the configured presentation route and its request allowance.
2. **Presentation succeeds.** The ready edition freezes exact payloads and their
   evidence/archive references, then clears pending preparation. Local success alone
   does not prove remote durability.
3. **The runtime establishes both barriers.** Persist and prove ready remotely;
   create and persist the claim; prove both whole-file hashes from the same successful
   remote revision. Only that continuing managed attempt proceeds to its one send.
4. **The card spans two chunks; chunk two is uncertain.** The card lacks complete
   delivered coverage. Other completely confirmed cards may have coverage, but the
   edition remains held. Missing receipts are not evidence of zero sends.
5. **Transport confirms; an accounting write fails.** Inspect the retained write
   prefix. Do not reset, resend or blindly reapply. A fully confirmed, complete edition
   with its applied marker is a no-op without collection, generation, rendering,
   transport or repeated accounting. Applied-but-incomplete transport remains held.

**Two empty results have different meanings.** A valid primary abstention with
complete required metadata saves an accepted empty checkpoint; same-window preparation
cannot consume another packet. An abstaining fallback after an invalid/unavailable
primary remains incomplete. See the [preparation outcomes](#ordinary-preparation)
for historical-disposition compatibility and the other no-ready cases.

## Feedback and source decisions

Feedback collection is independent of `adaptive.enabled` and uses no continuously
running bot service. The supported owner is the configured private chat; the sender
must match it. Group and inline callbacks are rejected. Set `telegram.bot_username`
to the plain username of the same bot as the token for 👍/👎 links. Tap a vote and
Telegram's **Start** button; the next eligible run collects the message. Commands
`/vote g <article-code>` and `/vote b <article-code>` also work without a username.
Only recognized vote data and `/status` or `/bubble` tags are retained, not arbitrary
message bodies.

For a managed runtime, keep these three steps in order:

```sh
python -m digest.feedback_poll collect
# Commit/push .cache/feedback.json; verify its SHA256 from the successful remote revision.
python -m digest.feedback_poll ack --expected-sha256 "$FEEDBACK_SHA"
```

`FEEDBACK_SHA` must identify those exact durably persisted file bytes. Pass
`--feedback-precollected` to the digest whenever the managed runtime owns collection,
including if its optional feedback stage fails, so the digest cannot consume another
uncommitted batch. Direct local use saves votes and polling offset together before
acknowledgement; local saving alone does not establish remote durability.

Only `application/feedback.collect_feedback` refreshes `last_successful_poll_at`.
It samples the UTC observation immediately before saving and retains it only if that
local save succeeds, including empty batches. Cursor trust remains separate.
The collect command emits two INFO observations:

- **Previous retained successful local collection**, before polling, shows the
  retained UTC time and age in seconds. It stays historical if this invocation fails.
- **Persisted successful local collection**, after the output-file write, reports
  the observation from the same saved bytes used for the exported SHA-256.

Missing, malformed, naive or future times mean unknown; a skipped invocation emits
nothing. Empty polls count as local success. Recent age proves neither complete vote
capture nor remote persistence/acknowledgement; old age does not count lost votes.
A post-save hash/output failure may leave newer state without the second log line.
Keep these observations private. Stdout stage/counts and `feedback_sha256` output
remain unchanged, but the new field changes saved bytes/hashes: verify the exact
remotely committed bytes before acknowledgement.

See [ADR0021](decisions/0021-catalog-feedback-boundaries.md#retained-successful-local-collection--148-g9-2026-10-10)
for timestamp semantics and older-writer field loss, and preserve the
[full-token rollback floor](decisions/0024-full-article-vote-identity.md#deployment-and-rollback-floor).

Ordinary vote/decision messages remain available for at most 24 hours. Legacy callback
buttons are best effort, with about 150 seconds of server retention. A sleeping or
failed schedule can lose uncollected feedback; see [ADR-0006](decisions/0006-batch-message-voting.md).
Saved votes survive later feed/model/delivery failures. Pending replies are best effort
and can be superseded by later collection. Corrupt state is retained for diagnosis.
Unknown/stale cursor history uses a non-confirming read without an offset before
re-anchoring, not an old high offset that could discard updates.

Only the latest valid vote per exact token is effective within the existing 14-day
feedback window. Repeated taps are not independent evidence. New article tokens use
the full 32-character identity; historical eight-character tokens remain supported
without guessed migration. Mixed old/full tokens may count separately, and old
buttons mean this is not a guaranteed short transition. Raw votes never enter model input.
Even with automatic adaptation disabled, feedback can adjust priorities within existing
bounds; unrated sources retain configured priority. With adaptation enabled, reliability,
productivity, description length and recency also affect source scoring, and trials may
graduate or be demoted. Disabling adaptation also disables automatic trial decisions,
but the configured [active-trial reservation](CONFIGURATION.md#active-trial-admission)
continues to apply to fresh candidate planning.
See the [feedback contract](ARCHITECTURE.md#feedback-loop) and
[retained scoring rules](history/architecture-2026-10-08.md#source-quality-scoring).

New main-only ready editions use schema 2; editions carrying a fragment use schema 3.
Readers accept ready schemas 1, 2 and 3. Claims and receipts remain schema 1.
A known short-prefix collision in an unstarted
schema-1 edition blocks claim/send, while confirmed/applied history remains readable
and is never resent. After any full-token publication, both the sender and feedback
collector must stay on a compatible-reader engine. An old poller can discard full
tokens as malformed while advancing its cursor. Roll back using a compatible-reader
build or backport, not an arbitrary previous pin; see [ADR0024](decisions/0024-full-article-vote-identity.md#deployment-and-rollback-floor).
An allocation change does not guarantee article selection.

Source proposals use Add/Reject links followed by Start, or `/source ok HASH` and
`/source no HASH`. A private owner decision must match the exact saved proposal,
URL hash and age of 0–30 days during collection and application. A batch receipt means
**decisions saved**, not sources added. Approved sources are applied before collection,
even if later work is empty or fails. Configuration/backup failures retain the decision
for retry; unbound historical decisions cannot authorize replacement proposals.
[#48](https://github.com/Lenivvenil/digest/issues/48) tracks operational acceptance.

### Source-inclusion report

The owner-only `/bubble` command keeps its Filter Bubble Report heading, but measures
**recorded source-inclusion evenness**. Its printed window is the seven UTC calendar
dates ending on the report's observed UTC date, inclusive. It scans all retained
snapshots rather than each source's last seven records, excluding older, future,
missing, malformed and noncanonical dates. Missing or unusably dated history is
unobserved evidence; no recorded inclusions does not establish zero coverage.

The score and displayed source/category totals use the same positive per-source
counts. Valid same-date records are added as stored, without deduplication or repair.
Normalized Shannon entropy retains its 70/40 thresholds with labels `Even`,
`Moderate` and `Concentrated`; empty and one-source counts show `No recorded inclusions`
and `Single source`. Category percentages use all eligible counts; without a category
map, the report lists the top five sources. These counts do not establish publisher
independence, viewpoint or disciplinary diversity, usefulness or filter-bubble reduction.

A seen-versus-published section reads the saved review packets in
`.cache/candidate_reports` planned on the same seven UTC dates. An item counts as seen
once per window, under its latest shown category and source, and only from a packet
for which at least one model gave an `ok`, `partial` or `abstained` answer. It counts
as published when `.cache/seen_articles.json` records its delivery on one of those
dates. Categories with nothing published are listed first. A date with no answered
packet is printed as a gap (`no packet` or `no valid model answer`), never as zero.
An unreadable packet is skipped and counted, and an unreadable delivery record leaves
published counts unknown. The section also lists the sources with the highest and
lowest published/seen ratios (five each, split evenly below ten sources) and the shown
categories that got no vote on those dates. The recorded-inclusion block adds the share
of the three most-included sources. When the reply would exceed Telegram's 4096
characters, publishing categories are dropped from the end of the list; categories with
nothing published are kept. Regions and viewpoints are not reported, because feeds
carry no such fields.

The separate `Feedback (14d)` section counts raw vote events, including repeated
votes; effective source allocation still uses the latest valid vote per exact token.
The lifecycle section and command transport are unchanged. See the
[report ownership amendment](decisions/0021-catalog-feedback-boundaries.md#source-inclusion-report-window--132-2026-10-12).

### Opening place

A candidate-review edition keeps one opening place for the category the reader saw
least. It uses the same seen and published counts as the section above, over the
seven UTC dates before today, so today's own packet does not count as shown. Only when the review selected more valid items than `review.max_selections`, the best
overflow selection from the category with the fewest published cards (on a tie, the
category shown more often; within a category, the review's order) replaces the last
main card, and only when its category has strictly fewer published cards than every
category already on the main cards. Otherwise the cards are unchanged: no item outside
the review's own selections is used, no field is added to the model request, and at
most one card moves. When a closing story is taken from the main cards, the place is
decided again over the remaining selections. An unreadable delivery record or packet,
or any error, leaves the cards as they were. Preparation logs an `Opening place:` line
(`Opening place after closing:` for the second decision), `filled` with the two
categories, `held` with the category already present, `no_overflow`, `counts_unknown`
or `unavailable`. The native route is not affected.

## Source discovery

For the explicit provider-free generation seam, see [native discovery prefill](NATIVE_DISCOVERY.md).
It preserves the existing weekly validation/approval/sender loop; it is not activated
by configuration or by the ordinary native-edition pilot.

Discovery is separate from Irritator. `python -m digest --discover` proposes feeds,
validates URLs, saves candidates and requests approval through Telegram when configured.
Configure [exploration areas](CONFIGURATION.md#source-discovery) separately from the
active professional source portfolio. This operation can call models, probe feeds
and send Telegram approval cards; it is not an offline preview.

The default provider-backed generation permits at most two configured routes and
a 2,048-token output limit. Both generation modes share three feed checks/offers. Invalid pending proposals consume the current check
then skip one later eligible preparation before retry; managed retries do not consume
that skip. Confirmed messages, uncertain possible sends, reservations and explicit
API rejections remain distinct. Follow the [discovery state contract](ARCHITECTURE.md#trial-source-lifecycle-and-discovery)
and [ADR-0013](decisions/0013-discovery-exploration-state.md) for persistence and cooldowns.

After interrupted discovery preparation, inspect the existing pending and delivery
files: each validated generated proposal is saved pending first, then its provenance.
A metadata-write failure can leave valid pending work without a new area binding;
do not delete it or invent the missing attribution. Normal preparation revalidates
that same identity and deduplicates its saved final URL. Remaining slots may still
call the model in the provider-backed default; explicit native mode never falls back
to a provider. No new reservation, prepare hashes or send follows the interrupted
prepare. Local recovery depends on the runtime actually preserving both files;
see [validated-prefix recovery and its limits](decisions/0013-discovery-exploration-state.md#validated-prefix-recovery--132-2026-10-12).

Approval adds a priority-3 trial source; configuration and lifecycle state are separate
under [ADR-0003](decisions/0003-source-state-split.md). Discovery does not change engine
source files or install a weekly schedule. After approval, fresh review-led ordinary
and experimental source preparation use the
[bounded active-trial reservation](decisions/0008-candidate-selection-progress.md#bounded-active-trial-reservation-121--132-2026-10-13).
It fills only the configured unmet `adaptive.trial_slots` target within the fixed
packet, using spare fit or one final unprotected ordinary donor per promotion.
Oldest/retry/closing obligations and all already-admitted trials remain protected.
This is not an additional budget, a trial ceiling or a guaranteed professional share.
Graduated trials retain ordinary eligibility but no extra reservation. Recovery of
saved work bypasses fresh planning.

Observe actual trial admissions, displaced ordinary identities, meaningful bound
dispositions and later continuation/delivery in the existing schedule. A professional
trial is not evidence of cross-field novelty; a nontrial is not automatically
professional. Fresh trials or protected trial retries can satisfy the target while
an aging trial remains unseen. [#121](https://github.com/Lenivvenil/digest/issues/121)
and [#132](https://github.com/Lenivvenil/digest/issues/132) retain ordinary quality,
professional/trial and sustainability acceptance. No activation, extra live request
or changed schedule follows from this allocation rule.

## Upgrades and retained state

Use the package version, immutable commit and [changelog](CHANGELOG.md) together.
Keep the previous engine pin and compatible runtime configuration for rollback.
The runtime owns its [cache and archived evidence](STATE_AND_EFFECTS.md#publication-records);
no database or always-on service is required.

Before rollback, verify that the chosen engine and configuration can interpret retained
state. Preserve receipts, deduplication/feedback records, translation records and issue
reservations. Hold publication if compatibility or an earlier delivery is uncertain.
Do not reset state or resend an edition merely because the engine was rolled back.
Optional supplementary failures must remain visible without erasing primary receipts.

Validate a candidate separately from the active runtime before changing its owner
or package binding. Exercise the complete supported handoff through export,
semantic-result capture, final acceptance and prepared-delivery barriers using
isolated evidence and mocked external effects. Record which boundaries were actually
exercised and which still need observation in the target runtime. Preserve the current
schedule and all retained operational state; do not replay held attempts as rollout
tests. Synthetic success, installation and confirmed ordinary delivery are separate
release milestones.

### Reader presentation and detailed reports

New daily Markdown files link to their sibling `.review.json` for the full
blind-review report. The reader edition retains source evidence, material
qualifications and a concise source/translation notice; the compact Telegram
message omits the notice of a successful translation and keeps a failure notice
(#346). Static labels follow the
configured presentation language even when generated prose falls back to
canonical English. A closed vocabulary combines repeated process caveats;
unknown caveats stay verbatim. Search-failure counts, readiness/scope caveats and
the distinction between contextual risk and contradiction remain visible. Full
`.irritator.json` and `.irritator.md` reports retain operator detail.

This changes only newly rendered presentation. Original quotations, canonical
records and translation request/cache identities are unchanged. License credits
keep their complete reviewed text and URL in the archive and ready metadata; the
compact Telegram card shows them as one short line with the licence linked (#346,
ADR-0014). Paragraph/sentence-aware splitting
remains lossless and can still split an oversized sentence at word boundaries.
Existing immutable fragments, ready payloads and receipts are not rewritten.
Inspect already-pending fragments before promising the next edition uses the new
format; never clear them to bypass ordinary publication/recovery rules.

### Retaining optional synthesis across recovery

For the [optional comparison](CONFIGURATION.md#optional-selected-source-comparison),
keep `.cache/synthesis/` with all other retained runtime state. A fresh review may
make one locally reserved attempt. Accepted recovery without a matching valid
capture omits it and never acquires a new call. Existing terminal or malformed
records are not deleted, repaired or moved to unlock generation. Archive/freeze
failure may reuse an exact valid capture; disabled mode always uses baseline.
Frozen editions remain authoritative and need no preparation-sidecar parser.
The draft source-specific v2 contract retains complete excerpts with each source's
canonical and translated observations. Existing v1 attempts, including reserved
or failed records, remain non-replayable across upgrade: incompatible unfrozen
captures are omitted without a new call, and frozen payload bytes stay unchanged.

Rollback retains sidecars, translation caches, accepted work, archives, ready bytes,
claims, receipts, votes and source credit. Old engines can ignore unfrozen sidecars
and render baseline; compatible old senders reuse frozen bytes. Do not restore an
old-engine resume allocation during an edition that already attempted synthesis.
Wait for a new clean coordinated edition or inspect and explicitly approve the
transition. Turning the flag off mid-invocation is not an allowance reset.

Runtime activation is a separately reviewed exact engine pin plus the single
opt-in, after successful CI on that exact merged engine. It authorizes no extra
manual evaluation, scheduler change or provider/account action. Observe later
ordinary output separately: safe omission and structural checks do not satisfy
#55's analytical usefulness or language-fidelity acceptance.

### Temporarily withholding comparison prose

If generated comparison prose has not met source-fidelity acceptance, retain
`synthesis.enabled: true` and explicitly set `synthesis.publish: false` after the
runtime change is approved. New preparation records the normally attempted or
reused result as `withheld` with reason `publication_disabled`, retaining its
private result, evidence bindings and request hash without adding it to the
reader archive or payload. The bounded call allocation and report-only resume
surrender are unchanged; this does not save a provider call.

Inspect the current ready/claim/receipt state first. An already frozen edition
still sends its exact saved payload, irrespective of current publication config.
Do not delete or rewrite ready files, accepted work, sidecars or fragments to
force the new behavior. Restoring comparison publication needs independent
source-specific semantic review, not just valid quotation IDs or green tests.
