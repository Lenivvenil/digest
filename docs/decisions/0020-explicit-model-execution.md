# 0020. Separate model execution ownership from configuration

Status: implementation record for the scoped #147-B migration on 2026-10-07.
Primary-review ownership amended on 2026-10-09 by #215, as recorded below.
Merge and runtime rollout evidence are tracked in #147; editorial acceptance is separate.

Refs [the staged architecture](../ARCHITECTURE.md#stage-5-b-explicit-model-execution),
[ADR0019](0019-remaining-application-scenarios.md),
[ADR0005](0005-optional-presentation-translation.md) and
[ADR0009](0009-selected-source-admission.md).

## Context and decision

`LLMConfig._runtime` mixed provider settings with mutable loop-bound execution.
Dataclass replacement dropped that field while shallow copies retained it, making
request-sharing policy an implicit consequence of the copying operation.

`adapters/models/execution.py` now owns `ModelExecution` and `RequestState`.
The holder is concrete and lazy: construction reads neither the event loop nor
the durable budget/environment. `request_state(settings)` initializes one loop's
semaphore, spacing lock, next/last request times, provider cooldowns, local limit
and attempt count. A loop change replaces only that holder's state slot.
`share_initialized(settings)` initializes the caller and creates a separate
holder referencing its current state. It does not couple their future slot resets.

`Config` and `LLMConfig` contain settings only. No registry keyed by configuration,
context variable, global current execution or optional fresh-execution fallback
substitutes for explicit ownership. `llm.py` continues to own wire protocols,
provider routing, pacing, retry and reservation behavior; this is not a wholesale
provider adapter rewrite or a new dependency-injection framework.

## Entrypoints and copy policy

Applications create an execution once and pass it through model-consuming work.
The following matrix records execution ownership. The #215 amendment supersedes
the original fresh-state branch for primary review with reading disabled;
the remaining fresh/shared policies are preserved:

| Operation | Holder and state policy |
| --- | --- |
| Main prepared/direct run | `application.execution._run` creates a lazy holder after `load_config`; preparation and legacy handoffs explicitly carry it. Public `main.run` and `_run` signatures stay unchanged. |
| Config-only replacement | Pass the identical holder, including source-portfolio and presentation-language variants. |
| Nested LLM replacement | Select a fresh holder unless the specific sharing exception below applies. There is no automatic rule inferred from object identity. |
| Primary review, with or without reading | Initialize caller settings, then give review a separate holder sharing that state. Primary and possible secondary use that same derived holder, with zero-retry settings. |
| Translation | Initialize caller before shallow-copying its LLM settings; give translation a separate sharing holder and keep provider `max_retries=0`. The [bounded prepared-main amendment](0005-optional-presentation-translation.md#bounded-prepared-main-429-recovery-55) permits one application-owned extra completion. |
| Reading and reconciliation operations | Call `request_budget_remaining` first, then derive a separate sharing holder and shallow settings copy. Existing route-specific pacing remains dynamic. |
| RSS evidence, translation disabled and no full-source evidence | Fresh holder; initialize from the bounded settings (concurrency 1, interval 65 seconds). |
| Evidence with translation enabled or full-source evidence | Initialize caller settings, then derive a sharing holder. The caller's already-sized semaphore remains authoritative even though bounded settings say concurrency 1. |
| Discovery generation | Fresh holder for the single bounded generation and its existing two-route fallback chain. |
| Review trial/resume, post-delivery and reconciliation CLIs | One fresh lazy holder for each invocation, explicitly passed to the internal operation. Settings load/route restriction precede first state access. |
| Approved-source reload | `apply_pending_approvals` returns both settings and execution. No decisions or disabled application returns both original objects. Any actual `load_config` call returns a fresh holder, even if settings do not change. |

Other initialization timing stays at the existing points. Accepted preparation and
cached review recovery do not acquire a model allowance merely because an owner
exists. Semaphore capacity is sampled on initialization and is not resized after
settings mutation. Same-holder aliases observe the same loop replacement; separate
holders that shared a state replace their own slots independently on a later loop.

### Primary review pacing correction — 2026-10-09

[#215](https://github.com/Lenivvenil/digest/issues/215) replaces the original
reading-disabled fresh execution with `execution.share_initialized(config.llm)`.
Review and later translation now share the caller's same-loop semaphore, spacing
lock, next/last request timestamps, provider-plus-model cooldowns, local request
cap and spent-attempt count. This intentionally changes admission: an existing
caller cap or cooldown may reduce the attempts review can make. It is a correction,
not behavior parity with the old branch. The settings clone keeps `max_retries=0`,
and primary/fallback retain one derived holder without adding a model allowance.

Sharing remains local to one application execution and event loop. Independent
discovery, review-resume and post-delivery invocations keep their own ownership;
shared holders still rebind independently on later loops. Accepted/cache replay
and durable reservation ordering do not change. Local sharing neither enables
an unconfigured durable ledger nor establishes cross-process pacing.

The offline real-owner regression runs primary review followed by translation,
with reading disabled and durable-budget environment absent. A review starting
at synthetic t=100 and finishing at 107.5 previously allowed immediate translation
at 107.5; a configured 20-second interval now requires one 12.5-second wait until
t=120. Both successful runs dispatch exactly two requests, with each request's
payload unchanged by the correction.
This proves the configured pacing boundary, not the cause of an observed HTTP 429
or live provider, translation-fidelity or editorial acceptance.

## Accounting and deadlines

Counting and generation use the same explicit state's semaphore, spacing lock,
provider cooldowns and local cap. The ordering stays: pace, recheck any queued
provider cooldown, check the local cap, reserve through durable `model_budget`,
increment the local attempted count, then inspect credentials and dispatch.
There is no refund or reset after failures, missing credentials or fallback;
each physical retry/fallback/count request reserves its own attempt.

`model_budget.py` remains a separate durable cycle journal and environment-bound
reservation owner. Holder construction does not inspect it or begin a stage.
The remaining-budget helper still combines local and durable allowances and
returns zero on a malformed shared budget while dispatch raises the precise error.
The reconciliation checkpoint retains its explicit bridge: restore the local cap
as already-spent attempts plus saved remaining allowance, and restore the saved
absolute pacing floor after the existing verified checkpoint barrier.

Absolute operation deadlines, pacing from prior durable reservations, stricter
stage intervals, queued cooldown rechecks and generic timeout retries are
unchanged. Uncertain source-generation holds remain separate from generic retry
handling. No provider route, prompt, source setting, persisted schema, journal,
remote checkpoint or source-generation policy changes.

## Internal API compatibility and verification

This is an approved internal Python API break: model-consuming operations require
keyword-only `execution: ModelExecution`. `complete` and `count_gemini_tokens`
require `execution=...`; budget/wait/state helpers take `(config, execution)` and
`set_request_limit` takes `(config, execution, limit)`. All production, script and
test callers migrate explicitly. `apply_pending_approvals` now returns
`tuple[Config, ModelExecution]`; internal selection/collection handoffs carry both.
The removed private `_runtime` field no longer appears in dataclass introspection
or `asdict(LLMConfig)`. It was not a supported persisted configuration schema.
Public CLI/run entrypoints and their results remain compatible.

Existing concurrency, spacing, counting/fallback, primary review, translation,
reading, cycle-budget and reconciliation regressions remain the behavior evidence.
Small ownership checks cover lazy construction, settings serialization, fresh and
shared state, sampled semaphore capacity and independent cross-loop rebinding.
Local checks establish structural behavior only, not real provider or editorial
acceptance. Rollback uses a reviewed code revert or prior engine pin while retaining
all runtime evidence and budgets; no state migration or reset is required.

## Optional translation HTTP rejection facts — #55 / G5

`complete` accepts an optional call-local `http_rejections` list. Only an
`HTTPStatusError` in its existing catch produces a frozen `HTTPRejection`: supplied
HTTP status, the existing allowlisted code, numeric Retry-After and four numeric
request/token limit/remaining headers. This diagnostic addition did not change
provider helpers, tuples/usage, exceptions, routing, retries, reservations, cooldowns
or pacing. A projection failure omits diagnostics without replacing the original
error. The bounded recovery amendment below now uses these facts for admission.

Status is an integer 100–599. Retry-After requires at most 32 ASCII decimal
characters, no sign/exponent, and finite 0–86400 seconds. Quota headers require
1–19 ASCII decimal digits and values at most `2**63 - 1`. Numeric headers strip
only surrounding ASCII whitespace. Absent/malformed facts are null. No clocks,
success usage, raw body, arbitrary headers, request IDs, URLs, prompts, returned
content, exception text or credentials are retained.

Only a failed translation record may gain the optional `http_rejection` object,
after its existing business-size check, when exactly one rejection was collected
and the object fits 1024 pretty-JSON UTF-8 bytes and the unchanged whole-record cap.
Otherwise the exact business record is written. Existing route/binding/error
fields remain authoritative; cache schemas, hashes and replay do not change.
Successful/reserved/cached records gain neither metadata nor writes. Absence means
unknown, never zero attempts. This is no complete physical-attempt or quota-cause
claim. Review/investigation persistence, countTokens, success usage and broader
G5/free-operation, semantic and runtime acceptance remain open under #55.

### Optional named Groq quota facts (#55)

New failed translation records can add `http_rejection.quota`: `dimension`,
`limit`, `used`, `requested` and nullable `retry_hint_seconds`. These are bounded
provider-reported claims from one recognized error clause, not measured usage,
account entitlement or a complete explanation of earlier failures. No new
request is made to obtain them. The original seven HTTP facts retain their shape
when this optional detail is unavailable.

The pure [quota projector](../../digest/adapters/models/rejection.py) requires
the configured provider to be Groq, HTTP 429, exact `error.code` of
`rate_limit_exceeded`, a matching configured model and a matching `error.type`.
It parses at most 16384 response bytes, rejects duplicate JSON keys at any depth
and nonfinite JSON constants, and accepts at most 2048 message characters.
Only one complete anchored message template is recognized:

`Rate limit reached for model ` followed by the backtick-delimited configured
model, ` in organization ` and an ASCII identifier, an optional service-tier
identifier, then one recognized dimension and one `Limit`, `Used`, `Requested`
trio. Organization/tier strings are bounded and discarded, as is the model.
The exact phrase/unit pairs are tokens per minute (TPM), tokens per day (TPD),
requests per minute (RPM), requests per day (RPD), input tokens per minute (ITPM)
and output tokens per minute (OTPM). Only their fixed abbreviations survive;
the first, second, fifth and sixth require type `tokens`, the others `requests`.
All three counts must be canonical ASCII unsigned integers at most `2**63 - 1`.
Signs, fractional/approximate counts, mismatched labels and partial trios reject
the entire detail. Zero is valid and has no inferred meaning.

An optional `Please try again in` duration accepts ordered unique h/m/s components
with fractional seconds, or milliseconds, with a finite total of 0–86400 seconds.
The only optional trailing text is the exact service sentence linking to the
rate-limit documentation or the exact token-upgrade sentence linking to billing;
neither is retained or followed. Both sentences together, altered URLs, arbitrary
suffixes/prefixes, additional clauses and unknown grammar conservatively omit
the detail. The parser never searches arbitrary prose for plausible numbers.
This compatibility grammar is intentionally narrower than possible future
provider messages; absent detail remains unknown. Groq's official
[rate-limit documentation](https://console.groq.com/docs/rate-limits) defines the
dimensions and [error documentation](https://console.groq.com/docs/errors) the
JSON envelope, not a stable guarantee of this message wording.

No raw body, message, prompt, credential, request/account identifier, tier, model
string or URL enters this added projection or logs. Parser exceptions leave
the original status/header facts intact, including explicit-429 admission.
The header-derived `retry_after_seconds` stays separate from the body-derived
`retry_hint_seconds`; neither this new hint nor the new dimension/counts change
cooldown, pacing, retries, timeouts, routing, reservation or admission. The
existing raw header cooldown remains authoritative even when the hint disagrees.

The existing 1024-byte diagnostic and whole-record caps are unchanged. Header
facts get first priority; oversized or unserializable new detail is omitted
without losing already accepted facts. Final-attempt-only retention, no metadata
on successful retries, old cache replay, schemas and request/cache hashes remain
unchanged. Synthetic privacy/failure tests establish these narrow properties;
they do not fix Russian output or identify a historical limiting quota. Refs #55.

### Bounded rejection admission (#55)

[ADR0005](0005-optional-presentation-translation.md#bounded-prepared-main-429-recovery-55)
now uses call-local explicit HTTP 429 facts for one prepared-main extra completion;
its #301 amendment also admits a transient 5xx status or an unreadable answer for the
same single extra.
Missing diagnostics fail closed; raw shared cooldown controls waiting. Provider
`max_retries=0`, pacing and physical reservation ordering remain unchanged. Failure
metadata describes only the final attempted call; successful retries retain none.

`run_evidence_review` adds keyword-only `new_slot_limit: int | None = None`: `None`
keeps existing admission; explicit values must be nonnegative integers, not booleans.
[Report-only resume](../ADVANCED_OPERATIONS.md#independent-comparison-and-resume)
combines bounded slot admission with the existing physical request cap, retaining
stricter limits and spent attempts. No allowance transfers between executions.

## Optional synthesis allocation and deadline (#55)

The explicit `SYNTHESIZE_EVIDENCE` operation requires the configured secondary
route to be Groq `openai/gpt-oss-120b`, an explicit override, temperature zero,
4,096 output tokens, low reasoning and the named strict synthesis schema. No
generic role routing, provider fallback, retries or token-count request exists.
A zero-retry settings copy uses `execution.share_initialized(config.llm)`, retaining
caller pacing, semaphore, cooldown, local/durable allowance and spent attempts.
It never resets a shared cap. An unavailable route omits the stage.

The draft source-specific v2 schema changes the captured request body, not this
allocation: the route, one-call ceiling, token allowance, deadline and no-retry
policy remain unchanged. Existing attempts cannot be reopened by that change.

The canonical messages are capped at 12,000 characters / 48,000 UTF-8 bytes.
The full wire body, including schema and controls, is capped at 16,000 characters /
64,000 bytes. Its conservative local estimate is ceil(ASCII characters / 3) plus
non-ASCII characters plus 128; input estimate + 4,096 output + 512 margin must
not exceed 8,000. These are omission guards, not tokenizer, entitlement or quota
measurements. No selected item is truncated or dropped to fit.

A valid decimal, at-most-20-digit `PREPARATION_DEADLINE` is required. Convert the
wall clock once to a monotonic deadline. Stop optional work at the earlier of
60 seconds from entry and managed deadline minus 45 seconds. Waiting and provider
work share that fixed window; request timeout cannot exceed the remaining time.
The internal 45-second archive/freeze tail is separate from any runtime persistence
reserve and uses no post-send time. Check synchronous boundaries before/after;
async timeout cannot preempt filesystem stalls or guarantee complete preparation.
External cancellation is propagated after best-effort failure capture.

With main translation configured for one base batch and its existing single
extra (429, transient 5xx or unreadable answer since #301), the coordinated configured generation maximum is primary/fallback 2 +
main translation 2 + synthesis 1 + investigation 3 + supplement translation 1 +
report-only resume 0 = 9. The summed output ceilings remain at most 24,576 when
replacing the former 4,096 resume slot. This is neither actual usage nor TPM/free
account proof. Synthesis can add an actual call when resume otherwise would skip;
provider demand can shift from Gemini to Groq. Unused allocations expire.
The [presentation contract](0005-optional-presentation-translation.md#optional-selected-source-comparison-55)
owns paired validation and final admission.
