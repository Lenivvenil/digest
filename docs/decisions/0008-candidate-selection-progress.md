# 0008. Account for candidates across bounded preparation packets

Status: accepted

Owner approval, 2026-10-04: accepted the bounded preparation-packet and evidence-storage
decision and authorized PR #125 merge and engine-pin rollout. Natural-run and
disposition-quality acceptance remain open under #121.

Issue: [#121](https://github.com/Lenivvenil/digest/issues/121)

## Context and established requirements

The owner requires every eligible observed candidate to remain traceable. Source
allocation, a bounded evidence packet, model failure and exhausted processing time
are technical constraints, not evidence that an article is uninteresting. Existing
article identities, feedback priorities, source security and confirmed-delivery
history must remain intact. [Domain D-03/D-06](../domain/digest/overview.md#current-owner-requirements-and-acceptance-traces)
and [ADR0007](0007-compact-issue-reservation.md) remain authoritative.

The prior local report-only proposal did not advance ordinary preparation. This
proposal instead connects accounting to the existing primary preparation call.
The mechanism below is a proposed implementation choice, not an earlier owner rule.

## Proposed decision

Capture typed collection observations before source-slot allocation, including
eligibility exclusions, exact-identity repetitions, source memberships and known
feed collection limits. Preserve the collector's legacy allocated return API.
Persist separate candidate-selection progress before invoking the existing model
selection. Keep accepted preparation snapshots and frozen editions unchanged.

One fresh ordinary preparation window processes at most one existing bounded primary
packet. Prefer eligible candidates never previously included in an attempted packet;
then allow technically unfinished attempts to progress. Admit whole evidence items
within the existing packet limits. Invalid or oversized items remain explicitly
unfinished. There is no additional model call, automatic drain loop, fixed number
of published cards or requirement to finish the cohort before preparing selected
cards. Current primary/fallback routing and job limits still apply.

Track registration, planned/uncertain attempt, validated model output and confirmed
publication as distinct facts. The same bounded response records one per-ID disposition: selected, metadata
not-selected with a reason, duplicate with a retained selected identity, or deferred.
Selected reasons stay in their existing selection record. Missing/invalid or capacity-
only omissions remain technical work; old outputs retain their missing-reason limit.
Output validation failures are not editorial decisions. Exact repeated identities
may share attribution; different reports and contrary accounts remain distinct.

Persist the validated report before presentation, and retain it until handed to
accepted preparation so a crash cannot silently skip selected work. Existing ready,
held and accepted preparation takes precedence over fresh candidate work. On the
next eligible ordinary preparation, reconcile saved work with current source,
blocklist, recency and delivered-history boundaries before planning a later packet.
Candidate age remains visible. No new TTL or permanently active queue is established.

**Deployed #132 admission-order correction.** Owner approval on 2026-10-06
authorized PR [#134](https://github.com/Lenivvenil/digest/pull/134) (`ef68d46e`) and
runtime [#63](https://github.com/Lenivvenil/digest-prod/pull/63) (`e1e7a133`). This
accepted removal of alphabetical admission bias, not the unresolved professional-core
protection policy. The original ordering below was subsequently adjusted by the
October 7 freshness/continuation correction recorded later in this decision.
Within each unseen/technical
status class, admit one candidate per source per round.
Keep each source in first-observed order and re-order its remaining head each round:
oldest observation first, effective priority for coeval heads, then stable source
name and identity. Category names do not grant earlier admission. This uses the
original observation timestamp, including after restart or repeated observation;
it does not change publication age, eligibility, evidence bounds or editorial status.
These are packet-admission preferences, not relevance or publication guarantees.
An older backlog can delay fresh urgent work, and unseen work still precedes technical
retries. Professional-core protection and sustained throughput remain open under
[#132](https://github.com/Lenivvenil/digest/issues/132); categories, source priorities
and trial status do not independently establish a professional-core role.

Archive candidate accounting separately beside the ordinary review report and bind
it into the ready edition's existing archive hashes. Model-review messages do not
contain accounting decisions or another model's choices. Existing report and strict
preparation dataclass schemas remain unchanged. Runtime persistence uses the existing
`.cache` and archive commit steps; a local pre-call save alone does not establish
remote runner-crash durability.

## Consequences and finite verification

This removes first-packet position as a permanent ordinary-path exclusion, but one
packet per day is not proof that processing keeps up with incoming material. Saved
technical work, oldest age, coverage and unselected-without-reason totals must remain
visible. Full-source quality and reconciliation remain #55; provider admission is
#122. Do not claim either from a successful RSS selection.

Offline verification must show a useful identity beyond the first packet reaching
real preparation on a later invocation; interruption and empty/new feed observations
preserve prior evidence; existing accepted snapshots still resume presentation
without selection; and no candidate accounting updates delivery state. Exact
source repetitions, a contrary report, category/source coverage and current
eligibility changes need explicit checks. Final review, ordinary-runtime acceptance
and sustainable throughput remain separate from these local fixtures.


### Current-work storage boundary

The candidate-only 32,000,000-byte safety ceiling applies to the current working
set and current collection accounting, not accumulated historical source bodies.
The accepted-preparation snapshot's existing 4 MB bound remains unchanged. Record
used and remaining capacity before model work, with a 2 MiB reserve for the existing
primary/fallback responses, escaped Unicode, captures and report metadata. This is
storage admission, not a token estimate or editorial quota. No identities are
silently truncated when capacity is exhausted.

Each exact source occurrence is stored once by content hash. Each immutable report
contains only its own packet, bound decisions, source references and the current
collection's fetch/exclusion observations. It never embeds prior packets or the
whole candidate ledger. The ready edition binds all referenced source objects through
its existing persistence/hash barrier.

The active root retains current pending work and recoverable results. Resolved
metadata decisions move into separately addressed per-identity records, after their
source and packet objects have been written and verified. Active entries take
precedence after an interrupted retirement. Policy-excluded saved work remains
enumerable and can return after source reapproval or unblocking even when RSS has
rotated it out. Historical resolved bodies are read only for identities being
reconsidered. Current alternates retain the latest occurrence per source binding;
older versions remain in immutable evidence rather than being re-expanded each day.

Total archive storage still grows with new evidence. This proposal introduces no TTL,
archive deletion or unlimited-retention promise. Finite verification must show that
current-work admission and individual report size do not grow with resolved historical
windows, including repeated revisions of one identity. The current 54-feed, 200-entry
parser bounds describe a theoretical maximum, not measured eligible daily arrivals.

At the accepted PR #125 storage baseline, offline twenty-window verification with
twenty newly resolved identities per window
keeps the active root at 342 bytes and each packet object at 44,034 bytes. All source,
packet, index and history objects total 2,239,214 bytes after window twenty. The prior
full-snapshot design used 20,318,687 bytes for snapshots alone in the matched scenario
shape (response wording differs). Eight revisions of one identity keep its latest
index at 1,248 bytes, with one current proof and no obsolete alternate references;
all original packet evidence remains readable. These baseline fixtures establish removal of
the cumulative-copy defect, not production arrival rates or unlimited archive capacity.
Later explicit handoff provenance adds fixed per-identity metadata; the current growth
regression still requires constant active/per-packet size and linear total storage.

Previously observed delivery-cache membership is retained as cache evidence, not
retrospective proof of a Telegram receipt. It prevents recycling an old accepted
report after normal cache pruning. Handoff into preparation alone is not delivery:
still-eligible unsent selected work can recover after its publication window expires.
If its selected occurrences no longer all meet current policy, remaining eligible
work is explicitly returned to a bounded technical attempt rather than stranded.


A valid primary abstention retains #120's accepted empty snapshot for its publication
day. New candidate responses with only deferred/missing/invalid dispositions do not
qualify as accepted empty decisions; existing legacy snapshots remain compatible. Repeating preparation in that window returns no ready edition; it does not
advance another packet. Unseen work can advance in a later fresh preparation window.
This inherited limit is part of the remaining throughput acceptance, not a claim
that all observed candidates received an editorial decision.


### Typed decisions and verified active compaction

Per-ID capture is separate from ModelReview/BlindReviewReport/PreparationSnapshot.
Bind each attempt to exact slot/provider/model, bundle, prompt and raw response hash;
only the delivery-used primary/fallback may change candidate state. Unknown, missing,
conflicting or malformed entries remain unresolved. Duplicate targets are one-hop
validated selected IDs in the same request; no topic-only equivalence is inferred.
The exact evidence packet bounds relevance selections; publication capacity is not
part of the model request. The reviewer considers all supplied items for relevance and returns at most
`review.max_detailed_selections` detailed selections (default 5, independently
configurable from evidence and publication limits). Other useful items must receive
concise `deferred` response-capacity dispositions, never `not_selected`. Live parsing
enforces this detail limit; saved-report validation retains the original packet
membership ceiling, including partial-result rejection indices. Explicit unfinished
provider responses are rejected before parsing, even when their JSON is closed.
Absent provider finish metadata remains compatible. Quote, identity and provenance checks,
the 32,000-character response limit, configured output tokens and call count remain.

`review.max_selections` caps publication cards locally, after the complete validated
report is saved. Card formation preserves the review's order and does not trim its
selections, quotes or dispositions, or establish delivery. The existing packet field
of that name remains frozen publication-cap provenance; it is not a cached relevance
validation ceiling. Prior packet/report objects, hashes and accepted schemas remain
unchanged. A changed publication cap alone does not change the relevance prompt.

Overflow remains selected and eligible until ordinary preparation rechecks current
policy and delivery history. Once some members have confirmed delivery/cache
evidence, the existing mixed-eligibility recovery returns unsent eligible selections
to technical pending for a later bounded packet. No automatic additional request,
new queue or whole-report replay is introduced. Ready/accepted preparation and
same-window no-op precedence remain unchanged. An offline synthetic eight-useful-item
fixture preserves all eight in the archive, emits five cards, confirms those five
through the mocked delivery flow and prepares the remaining three in the next
window; snapshot failure also recovers the full saved report without another call.
Reasons are RSS metadata judgments, not proof of full-source irrelevance or fidelity.

The new draft codec replaces the undeployed prototype formats; unsupported prototype
files fail explicitly rather than invoking a migration framework. Deployed accepted
preparation, ready edition and model-review schemas remain unchanged. Old accepted
reports without candidate sidecars continue to work. A completed result is persisted
in the active root before immutable freezing, so an interrupted archive write can
resume without repeating its model call. Direct references are verified before active
replacement; unknown or undelivered work is not retired merely because preparation
accepted it. Cache membership remains cache evidence, never a fabricated receipt.

Offline 20-ID/5-card examples count 926 English, 976 Cyrillic and 2991 JSON-escaped
Cyrillic content tokens with the existing official o200k asset. They establish finite
fixture fit only, excluding provider framing/reasoning; they are not a universal 4096-
token guarantee. Truncated output remains incomplete without another repair call.


Metadata completeness is per stable article identity using the exact chosen RSS
occurrence. Retained alternate source memberships are not claimed reviewed; this
does not introduce a pass over every historical RSS variant. New changed evidence
reopens its active metadata decision, while prior bound judgments remain archived.

### October 7 response-capacity and outcome correction

A production response exhausted 4096 completion tokens during its fourteenth
detailed selection, before limitations and dispositions. No partial JSON is
accepted or reconstructed. Bounding detailed entries reduces output demand without
changing the 20-item evidence default, five-card publication default, output token
allowance or request count. It is not a guarantee that every configured packet
fits every provider's token allowance. Deferred entries remain unresolved with
their exact response provenance; valid detailed selections can still be published.
An explicit response-capacity disposition is mechanically retained as pending.
Whether a free-text non-selection reason improperly disguises capacity remains a
semantic audit question; no keyword classifier or fidelity claim is introduced.

Technical empty selection yields `selection_incomplete` and a nonzero preparation
exit after candidate persistence. Complete editorial abstention and no eligible
input remain ordinary no-ready outcomes. The paired workflow deployed by runtime
[#64](https://github.com/Lenivvenil/digest-prod/pull/64) (`dbc474cb`, engine `af34f802`)
carries this status to its final outcome check while preserving persistence and
independent sender recovery. Historical workflow reruns still use historical YAML;
engine status alone cannot override that workflow's continue-on-error.

PR #135's optional closing item is not deployed. Five detailed entries cannot
guarantee five main cards plus one closing item: integration must explicitly review
the shared detail budget and retest main preservation before closing activation.

## Deployed freshness and technical continuation correction (#121 / #132)

The first-unseen choice below records the October 7 policy. The
[oldest-unseen amendment](#oldest-unseen-opportunity-amendment-196) supersedes that
choice while preserving the remaining fresh/age source queue and retry policy.

The October 7 private-state replay exposed two limits in the deployed ordering:
new same-source entries wait behind that source's entire unseen inventory, and
unseen work can exclude every technical retry. Owner approval on 2026-10-07
authorized engine [#139](https://github.com/Lenivvenil/digest/pull/139) (`e0740534`)
and runtime [#67](https://github.com/Lenivvenil/digest-prod/pull/67) (`50e2768d`).
The deployed correction changes admission only; it is not evidence of better
editorial relevance.

Source turns are class-local: unseen and technical work have separate source
rounds, not a global one-item-per-source quota. Within unseen work, turns alternate between
the newest usable supplied timestamp and the oldest original observation. A
usable freshness timestamp must be no later than both planning time and the
identity's first observation. A future-at-observation timestamp receives no
freshness boost even after its advertised date passes. Missing dates stay unknown.
Neither case is excluded, rewritten to “now,” or classified by event/marketing
keywords. A source with no usable dated item takes its oldest head. Source-head
ordering remains observation age, effective-priority ties, then stable identity;
priority is an allocation weight, not a professional-core label. Freshness/age
turns restart each packet. With many sources the packet can end before any age
turn, so this does not guarantee old or undated work against sustained arrivals.

`review.max_technical_retry_articles` is a strict integer from 0 to 100, default 4.
It reserves up to that many **fitting** technical entries inside the existing
packet count and character bounds. When unseen work exists, the allowance is
capped below the packet count and the first fitting unseen item is admitted before
retry reservation. Remaining places backfill with unseen work, then further
technical work; unused reservation adds no call or fictitious reviewed count.
A one-item packet retains unseen preference and cannot serve both classes in one
packet. An unseen item that cannot fit does not prevent fitting technical work.
Byte pressure can reduce either class's actual admissions; a reservation is not a
guarantee of four retries. Individually unrepresentable items remain technical,
and aggregate byte skips preserve their prior status. No skipped item is an
editorial rejection. The 20-item evidence, 16,000-character evidence and 4,096-token
response limits in the deployed configuration are unchanged.

Retries use the least recent retained planning opportunity for the exact current
source occurrence, with source round robin and effective-priority ties. A packet's
`planned_at` does not establish a physical HTTP attempt or success. Missing exact
proof falls back to original observation age without inventing an attempt. Existing
decision proof remains retained; if different, the latest exact-occurrence plan is
also retained through active-work retirement and reload (at most two proof packets
per current technical candidate). Old immutable packet/source records are not
rewritten. This does not change provider uncertainty handling or refund budget.

The measured private snapshot had 145 unseen and 40 technical identities. Existing
recency revalidation removed four expired unseen entries. A synthetic freshly
observed Finextra item moved from ordering position 135 to admitted position 14
with four reserved retries. The actual old/new planner replay admitted 20 unseen items (12,396 evidence
characters) versus 16 unseen plus four retries (12,460 characters). After real
begin/save/load in a temporary copy, the next packet used four different retry IDs.
These are technical probes, not provider or editorial acceptance. Important older stories did not uniformly improve: the digital-gilt
story moved 49 to 84, Stripe/FedEx 58 to 57, and Plaid risk models 130 to 70 in the
unreserved unseen ordering. The four-retry replay packet displaces four unseen
opportunities and still contains eligible future-dated events through ordinary
age/retry turns. No source is automatically accepted, and no fintech quota is
introduced. With 96 new entries and at most 20 admissions per ordinary window,
ordering alone cannot establish sustainable coverage before source recency expiry.
The remaining outcomes stay open in #121 and #132.

## Oldest-unseen opportunity amendment (#196)

The fresh source round can consume every unseen place before an age turn. A
finite eight-window probe of the existing planner and checkpoint reload reproduced
that documented limitation: stable eligible old identities remained unseen while
new source heads filled each packet. This is a fairness-policy amendment, not a
claim that candidate evidence was lost or that the previous guarantee was broken.

The existing protected first-unseen opportunity now chooses the oldest **fitting**
eligible identity by parsed `first_observed_at`, then descending effective priority,
source name and stable identity. Publication dates and category do not break these
ties. Original identity observation age survives a changed source occurrence; no
cursor or new persisted field is introduced. Existing timestamp validation remains
unchanged.

After that opportunity, technical reservation and the precomputed fresh/age unseen
queue continue unchanged, with attempted protected candidates removed. The queue
is not rebuilt after promotion. Closing-source ordering also keeps the original
queues, and the optional closing opportunity cannot displace the protected item.
Individually unrepresentable evidence remains technical pending; source-recency
exclusions remain recorded exclusions rather than editorial rejection.

At a one-item cap, age deliberately takes precedence over freshness. The protected
identity and a fresh backfill item may come from the same source. One scheduling
opportunity changes, but a larger old item can consume more of the existing
character budget and reduce later admissions or distinct-source coverage by more
than one. Technical reservations still mean fitting opportunities, not a promise
of four admissions. There is no added evidence slot, detail allowance, model call
or execution budget.

Beginning and saving a packet advances its admitted identity to technical pending;
repeated planning alone does not. This bounded admission rule establishes neither
editorial suitability nor delivery, and does not guarantee drainage when arrivals
exceed capacity or progress before every source's recency expiry. Future packet
membership and its request hashes intentionally change. Stored packet bytes,
historical decisions, formats and accepted-preparation precedence do not.

## Review and occurrence ownership amendment (#146)

[ADR0018](0018-review-reuse-and-source-attribution.md) records shared pure
exact-request reuse and strict request-evidence validation in the editorial domain.
Request budgets, live response-detail limits, canonical stored integrity and cached
packet-membership validation remain distinct; accepted recovery is unchanged.
The catalog owns the seven-field `SourceOccurrence`; the named `CandidateArticle`
compatibility subclass preserves its Python and serialized contracts. Occurrence,
packet, report and decision hashes, immutable storage, scheduling and retirement
policy remain unchanged. This does not establish natural-run or disposition quality.

## Candidate admission ownership (#211)

[#211](https://github.com/Lenivvenil/digest/issues/211) shares canonical RSS item
preparation, exact per-item JSON measurement and bundle serialization in
`domain/editorial/evidence.py`. Candidate admission lazily caches evidence by exact
occurrence and checks complete fit without repeatedly rebuilding proposed bundles.
Its existing scheduling order remains separate from category-round-robin evidence
order; both the generic builder's duplicate/omission rules and admitted packet bytes
remain unchanged.

The internal `candidate_policy.plan_articles` now returns `AdmittedCandidates | None`
instead of an article list. Its `.articles` and `.evidence` supply the sole production
caller, `application.candidate_review.plan_packet`, directly. Private
`_admit_candidate` and `_closing_opportunity` helpers retire; the existing fit test
exercises the planner. The two clock samples and application effect order remain.
Oldest-unseen/retry protection, intrinsic technical-pending versus aggregate skips,
closing replacement, laziness and all size limits retain their existing rules.
Strict request and persisted-proof validators stay separate and unchanged; no schema
migration, scheduling-policy change or test-count reduction is implied.


## Bounded active-trial reservation (#121 / #132, 2026-10-13)

The reviewed reservation first runs the established oldest-fitting unseen,
actually fitting reserved retries, ordinary backfill and optional closer policy.
Count every active-trial identity in that baseline packet once, including trials
admitted by the oldest, retry, closer or ordinary opportunities. Already admitted
trials remain protected; trial membership is not a ceiling or a relevance label.

Fresh preparation derives ephemeral exact `(name, feed URL, category)` bindings
from its already-composed effective portfolio and already-loaded source state.
A source must be enabled, declared `trial: true`, and neither graduated nor demoted.
A missing lifecycle entry permits the declared trial without inventing a start date.
Lifecycle authority remains name-keyed, including after a same-name feed change.
A candidate uses only its chosen exact occurrence; an unchosen alternate cannot
lend trial status. Current recency, blocklist, delivery and occurrence reconciliation
remain authoritative. Graduation removes the extra reservation, not ordinary eligibility.

`adaptive.trial_slots` targets at most `review.max_evidence_articles` active-trial
admissions inside the existing packet. It applies even with `adaptive.enabled: false`;
automatic scoring and lifecycle transitions keep their existing flag and effect
boundaries. Zero disables only the extra reservation. Ordinary turns can admit more
trials than the target, including when it is zero. Large values add no capacity or
request and can consume all otherwise unprotected ordinary backfill opportunities.

Fill an unmet target with remaining unseen trials in age-only source rounds: one
oldest head per source per round, ordered by original observation, descending effective
priority, stable source name and identity. Publication freshness does not override
this extra opportunity. Then consider trial technical work in the already-established
exact-attempt-age retry order. No observation rewrite, cursor or fresh-queue rebuild
is introduced.

Try each whole occurrence with the retained packet. If it cannot fit, try replacing
only the final unprotected ordinary backfill admission, under count or aggregate
character pressure. Preserve the original oldest/retry prefix, the first admitted
exact closer, all baseline trials and all earlier promotions. A closer overlapping
the prefix needs no second protection. Never search earlier donors, remove several
items or truncate evidence to force fit. Failed proposals leave the donor unchanged;
successes preserve retained order and append the promoted trial without ordinary refill.
Individually unrepresentable examined items remain technical pending; aggregate skips
and displaced work retain their status, observation and exact disposition/attempt proof.

Additional displacement is at most the unmet target after counting baseline trials,
and at most one ordinary identity per successful promotion. This is an incremental
bound, not a guaranteed professional share: a professional source may be a trial and
a nontrial may be unrelated to professional work. If fresh trials or protected trial
retries already fill the target, another aging trial gets no additional reservation.
Sustained arrivals, recency expiry, protected obligations and tight fit can still
prevent progress. Finite fixtures do not establish useful novelty or sustainable drainage.

The shared fresh-planning owner intentionally applies this rule to both ordinary
`prepare_edition` and experimental `prepare_sources`. Reading remains opt-in; no
additional state read, clock sample, lifecycle evaluation or model/feed call is added.
The original configuration still supplies prompt context. Matching evidence retains
matching request reuse; changed future membership changes bundle/request hashes.
Accepted preparation, ready editions, saved-report recovery and immutable historical
occurrences, packets and dispositions keep their existing bytes and bypass new planning.

This corrects earlier descriptions of a separate trial budget: reservation consumes
the fixed existing envelope. No runtime settings, sources, approval, state, persisted
schema, detail/token budget or primary/fallback allowance changes are included.
#121 and #132 remain open for ordinary outcome evidence, meaningful professional/trial
contrasts, sustainability and useful cross-field recommendations. Deployment and
those acceptance outcomes must be established separately.

## Admission-limit diagnostics (#306, 2026-12-20)

Candidate packets always carry `omitted_articles=0` in their evidence bundle; that
field is the generic builder's trim count and says nothing about eligible work that
the packet's article or character limit left out. Planning now logs one English
`Candidate admission` line with the admitted count, eligible unseen and retry work
left out by category, and the categories that had eligible work but no admitted item.
The archived `.candidates.json` summary adds `deferred_by_category` with the same
counts as of that accounting, which on a resumed or imported report is later than
planning. The bundle, its identity, prompt bytes, packet keys and storage key sets
are unchanged, and older sidecars without the key remain valid. Ordering is not
changed here: coeval heads are still ordered by effective priority and then source
name, so when there are more source groups than slots the same low-priority sources
can lose every day. That correction is separate work.

## Category-fair admission (#309, 2026-12-20)

**Context.** In a daily run every candidate registered by that run shares one
`first_observed_at`. Round 0 of the source turns takes the newest head of every
(category, source) group, and coeval heads were then ordered by effective priority
and source name. With about 55 enabled sources and 20 places, round 0 never
completed, losers from 24-hour sources expired before the next run, and the same
low-priority or late-sorting sources lost every day. Whole categories reached no
review packet. This supersedes the #306 note that ordering is unchanged, the earlier
sentence that category names grant no earlier admission (they still do not, and now
source names grant none either), and the "stable source name" tie of the trial rounds.

**Decision.** Unseen work keeps its per-source fresh/age turns. Within a category,
sources are ordered as before by head time, first observation and effective priority,
and a remaining tie uses `sha256` of the UTC planning date with the category and
source in place of the source name. After the protected oldest-unseen item and the
reserved retries, each free place goes to the category with the fewest admitted
items, counting the protected item and admitted retries, then the oldest next queued
item, then the same date-seeded rotation of the category. Priority never orders
categories. A candidate that does not fit costs its category no count, so the same
category offers its next queued item. The protected pick keeps its age and priority
order, with the rotation replacing only the source-name tie. Retries keep attempt-age
source rounds and are not spread by category. Closing and trial opportunities, their
donor rule and every limit are unchanged.

**Guarantee.** Every category with a fitting unseen candidate gets a place whenever the
places left after the protected item and admitted reserved retries are at least the
number of categories not yet represented. Exceptions: reserved retries concentrated
in one category, a closing or trial promotion whose final donor was a category's only
item, and character pressure from large earlier items. When categories outnumber
places, the categories left out change with the planning date; this is a hash
rotation, not a persisted least-recently-served rule.

**Determinism.** Planning stays a pure function of progress, instant and limits. The
same progress on the same UTC date plans the same packet and bundle; a re-plan of an
unbegun packet across UTC midnight can reorder ties and change the request hash.
Saved plans, accepted preparation and report recovery bypass planning. Packet
membership and request hashes intentionally change from the first run after rollout;
no schema, stored bytes, configuration or call count changes.

**Evidence.** Synthetic runs only: with 55 sources in 11 categories over 10 dates,
every category was admitted every day (16 to 20 items each) where previously seven
categories got none; with 25 categories and 20 places, every category was admitted on
some of 10 dates. This does not establish editorial quality, useful novelty or
drainage. Priority within a category stays a strict tie-break; whether it should
become a weight is open.

## Future-publication bound (#303, 2026-12-21)

Recency had only a lower bound, so an entry whose feed date was a future event start,
such as a webinar registration weeks ahead, entered packets as fresh news. Collection
now records the exclusion reason `future` beside `age`, and saved-candidate
reconciliation returns `future_publication` beside `outside_source_recency`, when the
date is more than 24 hours after the checking instant. Frozen native checks use
`planned_at`, as for recency. The allowance is one shared constant in the article
catalog and part of the eligibility policy fingerprint. An undated entry and an
announcement published today with a later effective date still pass. A saved
exclusion is reconsidered only when the feed shows the same entry again or the
eligibility policy changes; the passing of time alone does not restore it. Whether a
registration for an upcoming event is news at all is an editorial question outside
this bound.

## Priority as a weight within a category (#309, 2026-12-21)

After category-fair admission, coeval sources inside one category were still ordered
strictly by effective priority, so with about five sources and two places per
category the same top sources took the places every day. Inside a category, and for
the protected oldest pick, the priority-then-rotation tie is replaced by one
date-seeded weighted turn: a source holds as many tickets as its effective priority,
each ticket is a hash of the UTC planning date, category, source and ticket number,
and the source's smallest ticket competes. The chance of coming first is
proportional to priority, nothing is persisted, and priority 1 keeps the plain
rotation. Head time and first observation still come first, so an older head still
precedes a fresher higher-priority one, and priority still never orders categories.

In a synthetic run of 60 dates with one category, five coeval sources at priorities
5, 4, 3, 3 and 1, and two places, the sources were admitted 33, 29, 26, 21 and 11
times; under strict priority the lower three were never admitted. A priority-1
source can wait several weeks; that is the weight working as designed. Packet
membership and request hashes change from the first run after rollout. Persisted
least-recently-served rotation and spreading reserved retries by category remain
undone until runtime admission logs show a category starved on consecutive runs.

