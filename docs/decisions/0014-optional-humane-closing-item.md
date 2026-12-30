# 0014. Keep an optional humane closing item inside accepted preparation

Status: implemented as an optional, disabled-by-default feature for
[#127](https://github.com/Lenivvenil/digest/issues/127), initially released through
[PR #135](https://github.com/Lenivvenil/digest/pull/135). The bounded admission
amendment below changes new-packet planning, not source approval or editorial
acceptance. The issue remains open; neither activation nor a successful technical
run guarantees a suitable daily story.

The initial integration used merged PR #139 (`e0740534`), including the reviewed
PR #138 editorial context, quantitative-qualifier and translation-v3 controls.
Source activation and its attribution review remain separate operator decisions.

## Context

A short final story can offer kindness, relief, community connection, restored
access or everyday wonder beyond the usual professional agenda. It must remain
supported by evidence and preserve caveats. Feed membership and a literal matching
quote do not establish editorial quality. Main news must remain deliverable when
optional metadata, presentation or source eligibility fails.

## Decision

The compact review-led `--prepare-edition` path can opt in with an explicit list
of eligible feed bindings. The feature is incompatible with `reading_brief` in
this slice. It does not activate, fetch or approve any new feed:

```yaml
closing:
  enabled: false
  approved_sources: []
```

After separate source approval and attribution review, an operator can supply
exact `name`, `url` (feed URL) and `category` entries and enable the feature. Only
unambiguously matching, currently enabled sources qualify. Missing, disabled or
changed bindings grant no closing eligibility and do not block ordinary delivery.
No new licensing or approval framework is introduced.

Enabled configuration must explicitly allow at least `review.max_selections + 1`
in both `max_detailed_selections` and `max_evidence_articles`. The default remains
five detailed entries: enabling a five-main-card issue therefore requires a
separately reviewed setting of at least six detailed entries. Nothing silently
raises the 4096-token output allowance or lowers the main card cap. This checks
configured capacity, not actual evidence-character fit, provider completion or a
guaranteed number of useful cards.

The Groq GPT-OSS strict schema adds its closed `closing` property only while
closing is enabled; fresh v2 uses `selection: null` for no suitable story. Disabled
mode retains the current three-field response schema and request behavior. Local
ID, source eligibility, quote, detail-budget and unfinished-response checks remain.

The initial v1 contract added a versioned `closing` designation to the existing primary/fallback review
response: `{"schema_version": 1, "evidence_id": "selected ID"}` or an ID of `null`.
Only a normally validated selected ID already admitted to that bounded evidence
packet can qualify. The existing reason and exact quote provide the content; no
second ranker, request, queue or full-article prerequisite is introduced. The
initial implementation reserved no evidence opportunity; the amendment below
addresses that admission gap. The prompt asks for concrete supported human-good events, avoids
promotion and speculative benefits, retains material caveats, and allows
abstention. A failed whole response remains a normal primary-review failure.
Malformed, conflicting, missing or unsupported optional metadata preserves valid
main selections. The designation always comes from the delivery-used slot;
a failed primary cannot supply a fallback's closing story.

### Complete optional response card — 2026-10-09 amendment

An ID-only designation cannot publish a candidate whose detailed card was omitted
or deferred after professional items exhausted the response allowance. Fresh
closing-enabled requests now explicitly require contract v2:
`{"schema_version": 2, "selection": CARD_OR_NULL}`. A card has the ordinary
`evidence_id`, `reason`, exact `quote` and `confidence` fields. The professional
cards remain in `selections`; the optional card is separate and source-eligible.

The prompt exposes dynamic main publication capacity M (`max_main_selections`)
and total detail capacity D (`max_detailed_selections`). At most D−1 professional
details and one closer fit; null permits all D professional details. M is applied
later to publication. The raw main-entry count consumes D even for rejected
entries. A full main envelope retains its existing validation and fallback rules;
an over-capacity, missing, malformed, wrong-version, unknown, ineligible,
duplicate or ungrounded optional card only omits closing. Non-null invalid output
is incomplete; explicit null means no suitable story. Empty main selections
still require limitations. A valid optional card passes the same direct live item
validator, including typography alignment and escaped-size checks, before it is
appended after accepted main cards in the canonical review. Optional failure adds
no main rejected item and does not trigger a fallback.

Fresh v2 derives selected dispositions once from validated, unconflicted cards.
The model supplies only residual `not_selected`, `deferred` or `duplicate` entries;
the enabled strict Groq schema excludes the selected residual variant. A residual
that contradicts a valid card leaves the card intact but its accounting unresolved.
A known rejected optional ID cannot be terminally dismissed by another field;
an independently valid main card with that ID remains valid. An unreadable
optional identity or ambiguous duplicate JSON fields conservatively leave all
remaining identities unresolved, while preserving independently valid main
cards. Only the exact v2 null contract asserts no proposal. Missing residuals stay unresolved;
duplicate retention requires a derived valid selected target, without chains.

The changed enabled prompt hash excludes old exact-request reuse. Disabled
prompt, request and schema bytes are unchanged. The internal closing capture
carries contract version 2 into the existing provenance field; readers accept
exact integer versions 1 and 2. Wire shapes for reports, packets, article cards,
disposition records and the outer closing sidecar remain unchanged. Historical v1 raw
responses, existing terminal sidecars and frozen editions are not reinterpreted
or rewritten. Existing sole-card and missing-sidecar recovery can retain a valid
humane card as an ordinary main card; this change does not promise stronger role
isolation. Translation, attribution, final ordering and freezing use the existing
path, with no extra requests, larger output-token allowance, provider changes or source activation.
Synthetic tests establish mechanics; [#127](https://github.com/Lenivvenil/digest/issues/127)
still requires ordinary runtime editorial acceptance of a suitable story.

Rollback builds must retain the v2 closing-provenance reader while an accepted
preparation containing a selected v2 closer remains unfinished. Older engines
reject that snapshot; recover it with a compatible reader rather than clearing or
rewriting retained work. Already frozen editions retain their existing payload
and receipt path. Every sender and feedback poller must also retain
[ADR0024](0024-full-article-vote-identity.md) ready-v2/full32 compatibility.

<a id="bounded-closing-source-opportunity"></a>

### Bounded closing-source opportunity — 2026-10-08 amendment

Source approval alone did not give those observations an opportunity in a bounded
review packet. When closing is enabled, new-packet planning can admit one otherwise
absent, currently eligible occurrence from an exact approved feed binding. It uses
the existing ordered unseen queue, then the ordered technical-retry queue, without
resetting retry-attempt age or adding a semantic ranker. If an eligible approved
occurrence is already admitted, the ordinary packet stays unchanged.

Use spare count and character capacity first. For a saturated packet, preserve the
first unseen opportunity and reserved technical retries; only the final ordinary
backfill admission may be deferred for one fitting closing-source occurrence.
Limits come from configuration, not a hardcoded packet size. Verify the complete
replacement bundle with the existing evidence serializer and excerpt/count/character
bounds. If no candidate fits after at most one such deferral, or there is no safe
backfill donor, retain the ordinary packet. Never remove several ordinary items
to create space for the optional opportunity.

The deferred item remains pending with its existing observation history and normal
later priority. It receives no model decision or editorial rejection. This explicit
one-item tradeoff can defer a professional item; numerical priority does not provide
semantic fintech protection. Existing planned packets, accepted preparations and
frozen editions retain their evidence, hashes and recovery behavior.

Admission establishes an opportunity only. The same bounded review decides whether
the excerpt supports a suitable humane story and may return null. The unchanged
main publication cap, detailed-selection limit, output allowance, shared calls and
translation budget still apply. No extra model call, guaranteed closing card or
invented positive interpretation follows from feed membership.

Persist completed candidate work first. Then retain a separate bounded terminal
closing sidecar keyed by the exact canonical report hash, including selected card,
provider/slot, prompt/response/bundle hashes, exact evidence and source-occurrence
binding, or an explicit unavailable/incomplete decision. Missing or corrupt
sidecars mean incomplete omission on recovery, never another selection request.
Sidecar-only failures cannot erase accepted main work. CandidatePacket,
ModelReview and BlindReviewReport keep their original wire shapes and hashes.

Before accepting a new preparation, recheck its closing source against the
current exact allowlist. A selected closing identity is excluded before applying
the unchanged main-card cap. If exclusion would empty main, retain the original
main cards and omit the separate closing role. An empty selection does not create
a filler edition. Append at most one closing card as the final article, before the
existing notice/feedback footer, with no duplicate identity or title decoration.

Preparation v1 remains exact: verify its original envelope hash and decode its
seven original fields. Disabled writes retain those bytes and field shape. V2
requires a typed terminal closing decision and validates its report, evidence,
source occurrence, card and duplicate bindings. Generic strict decoding is not
relaxed. ArticleSummary retains its five fields. Accepted preparation and ready
editions do not consult current eligibility or rerun selection.

## Presentation and freeze

Build the normal main translation batches first. Only when the closing explanation
fits an existing batch's input allowance may it join that same request, without
displacing a main field or adding a request. Keep the existing call ceiling,
shared request state and absolute deadline. Validate main translation fields and
the optional closing field separately: malformed closing prose omits closing while
retaining valid translated main prose. Malformed main output keeps its existing
canonical-language fallback; a grounded canonical closing card can follow that
same fallback.

Combined requests have their own exact field/request/selection cache provenance;
they must not masquerade as legacy main-only requests. Disabled-feature request
and cache bytes remain unchanged. A matching cached combined response replays
validated main and closing outcomes without another call, including optional
omission. No rescue translation call or increased allowance is introduced. If optional
reservation metadata cannot fit, omit closing before dispatch and retain the
original main-only request. A combined-cache write failure after valid main
translation retains that main prose in memory, omits closing and leaves the
reserved attempt to prevent an automatic repeated request; it does not invent a
main-only cache record for a combined response. Required main-only persistence
failures keep their existing fallback behavior. As with existing main presentation,
changing request bindings before freeze is distinct
from replaying the same request; ready editions always retain their frozen bytes.

The default `translation.max_calls: 1` can therefore present main and closing from
one successful response when both fit. Oversized optional input is omitted before
dispatch and cannot displace main fields. Shared generation still has an output
limit: a truncated or invalid whole response follows ordinary main fallback. This
is field-validation isolation, not independently fault-tolerant model computation.
Real ordinary capacity and faithful translation remain acceptance gates.

Preflight required main rendering first; its errors still fail preparation.
Preflight the assembled optional card next and omit it if unsafe to render. Pass
the identical final card list to Markdown and immutable edition creation. Store
canonical closing provenance and actual presentation/omission in existing manifest
metadata; archive references bind the corresponding files by hash. Required
archive failures and corruption remain failures. The sender, article hash,
voting attribution, chunk coverage and delivery receipts are unchanged; no
post-freeze addition or separate Telegram push is introduced.

## Current preparation and translation boundaries

Keep technical empty selection as `selection_incomplete`, with its existing
nonzero CLI result after persistence. A missing or invalid optional designation
cannot turn valid main work into that failure, and null cannot turn all-deferred
main work into a complete editorial abstention. The deployed sender recovery and
reporting workflow are unchanged.

The reconciled combined translator uses presentation-translation-v3, including
its quantitative-qualifier instructions. Main-only cache bindings retain their
existing v3 shape; combined requests remain explicitly bound to required fields,
closing selection, route and output allowance. Cache schema2 is distinct from
prompt version3. No old record is rewritten or relabelled, and no second closing
translation call is introduced.

## Literal attribution support

The #146 ownership extraction in
[ADR0018](0018-review-reuse-and-source-attribution.md) places these general notices
and card-copy validation in `presentation/source_attribution.py`. Immutable main
occurrence resolution belongs to `application/source_attribution.py`, separate
from translation orchestration. `closing.py` retains optional decision/provenance,
sidecars and compatibility wrappers. Its named frozen `ClosingOccurrence` subclasses
the canonical catalog `SourceOccurrence` without changing equality, repr or wire
contracts. The required-main, optional-legacy and optional-closing policies below
remain distinct; this extraction does not activate the feature or establish rights.

Presentation supports two exact feed URLs: NHS England RSS and the Environment
Agency GOV.UK Atom feed. It does not infer permission from an article hostname or
normalize another URL into an approved binding. The selected canonical card and
frozen occurrence identity/hash must agree. Unsupported or inconsistent attribution
omits only the optional presentation with `attribution_unavailable`.

After translation, append the reviewed literal as one paragraph to the closing
presentation summary. NHS uses `NHS England RSS feeds` and an OGL v3 link. Ordinary
Environment Agency news uses the OGL default statement, `Contains public sector
information licensed under the Open Government Licence v3.0.`, and its link, with
the existing Environment Agency identity and article URL retained. Legal credit is
not generated or translated by a model. Canonical reasons, evidence, source names,
article hashes, feedback bindings and translation cache records are unchanged.

Preflight the actual assembled rendering. Include the optional article only when
its entire rendered range, including credit, occupies one chunk. Otherwise record
`attribution_split` and retain the main list unchanged. This avoids exposing a
story whose required credit is stranded in a failed later chunk. It does not add
a sender path, a whole-issue chunk limit or padding; placement can therefore omit
an otherwise short closer. The identical attributed card enters the existing
Markdown archive and immutable edition; the sender still uses its frozen bytes.

The same presentation function also credits ordinary main cards from these feeds:
feed activation is not a closing-only admission rule. Resolve their exact source
occurrences from the existing immutable candidate packet keyed by the accepted
report hash, before any model or translation call. Never infer a feed from a source
name or article hostname. Add credit after translation without changing canonical
summaries, identities, feedback bindings or translation cache records.

If an attributed main item would span chunks, fail preparation before archive,
freeze or send and retain its accepted canonical result. Do not silently drop a
useful main card to satisfy optional placement. If optional insertion would break
credit coverage, omit the optional card and retain the preflighted main list.

Accepted legacy reports can lack candidate packet objects. That recovery remains
supported when no supported attribution feed is enabled and the snapshot did not
use the closing contract. In that legacy-only branch, absent or unreadable optional
packet proof retains the original accepted presentation without inferred credit;
a warning records failed optional inspection. Existing archive validation still
fails on corrupt bound evidence when archival output requires it. Valid retained
packets can restore attribution even after source configuration changes.
Under the new feed configuration or a closing-enabled
snapshot, absent packet proof instead holds preparation with an explicit restore
path; it never guesses source identity, resets editorial status or reruns selection.
Enable feeds only after in-flight unfrozen legacy preparation is reconciled. Ready
and confirmed editions bypass preparation and retain their immutable recovery
behavior across configuration changes. These are pre-freeze integrity rules, not a
new queue or a requirement for full-article processing.

These literal bindings are presentation support, not source activation or a legal
classifier. OGL excludes personal data and unauthorized third-party rights; NHS
also has photo/logo and case-study exceptions. Required attribution does not
establish humane value, factual fidelity or permission for excluded material.
Source terms: [NHS](https://www.england.nhs.uk/terms-and-conditions-2/),
[GOV.UK feeds](https://www.gov.uk/help/terms-conditions),
[OGL v3](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/).

### Short licence line in the compact message — 2026-12-26 amendment (#346)

The reviewed notices above stay as they are in the attributed card, the Markdown
archive and the ready edition metadata. Only the compact Telegram rendering shortens
them: a card body that ends with one of the exact reviewed literals shows, in its
place, one line "Источник: <publisher>, лицензия OGL v3.0" (English publication:
"Source: <publisher>, licence OGL v3.0") with "OGL v3.0" linking to the licence text.
The publisher is a reviewed literal per binding, "NHS England" or "Environment
Agency", not the configured source name or a model output. An edited or unknown
notice is not recognized and stays in the body unchanged.

The line is built at render time rather than at attribution time. The rendered body
is escaped plain text, so a link can only be added as markup outside it, and keeping
the attributed card unchanged leaves the frozen card, translation inputs, protected
content and the archive as they were. The line sits with the votes, so it is never
cut away from the card's last message; the one-chunk preflight for attributed cards
is unchanged. OGL v3 asks for the source to be acknowledged and, where possible, a
link to the licence; the short line is read as meeting that. This is a reading, not
a legal opinion, and attribution is not removed.

## Initial source and capacity profile

A minimal activation profile uses these two text-only feeds with explicit seven-day
recency, allocation priority 1, and a community/everyday-life category. Add their
exact bindings to `closing.approved_sources`, retain the main five-card cap, and
explicitly set `review.max_detailed_selections: 6`. Keep the existing 20-item packet,
4096 review tokens, shared calls, deadlines and translation allowance. This is an
operator configuration requiring source/config approval; no existing professional
source is replaced or silently reweighted. Priority is not a semantic role label.

The October 7 public feed sample contained five Environment Agency entries within
seven days (two within 24 hours), with one clear completed-action candidate; NHS
contained two entries within seven days and none within 24 hours. These feeds
provide occasional material, not a daily guarantee. The seven-day window is an
explicit freshness tradeoff, not a claim old news was published today.
Normal identity deduplication prevents repeated publication of the same item.

The Lymington Atom title and summary support installed tidal flaps and refurbished
flood-gate seals, with intended reliability/maintenance benefits. They do not
support whole-system restoration. Separate article research found an unfinished
regulating-valve repair outside the supplied summary. Do not introduce that as a
model-known fact or widen the selected claim; no mandatory article-fetch gate is
added. NHS waiting-time reductions are a reported result; vaccination availability
is access, not proof that the advertised population already received doses.

Story availability, packet admission, selected relevance, faithful presentation
and successful delivery are separate outcomes. The inherited #139 source turns
and retry reservation originally provided no closing-source opportunity. The
bounded amendment above can admit one candidate without increasing the packet;
it still cannot establish that the wider inventory or admitted excerpt contains
a suitable story.

## Activation and acceptance still required

Source-specific terms, permitted access, item exceptions and required attribution
must be reviewed before activation. Existing presentation provides title, article
link and source attribution. Sources needing additional author, licence,
translation/adaptation or other credit cannot be enabled for closing until that
presentation is supported and reviewed. An allowlist entry is not a legal or
editorial-quality assertion. The baseline RSS occurrence retains its supplied
publication timestamp; it does not infer original versus translation/update dates,
authors or licence metadata that the collector does not supply.

Offline tests cover optional salvage, exact fallback capture, source eligibility,
unchanged main capacity, duplicate/sole-selection behavior, v1/v2 compatibility,
interrupted capture recovery, isolated translation limits, render omission,
archive/freeze parity and partial multi-chunk receipt attribution. They do not
prove faithful humane selection or translation. Before activation, review a finite
real editorial sample and measure ordinary request, time and presentation capacity.
No suitable story in one bounded packet is not evidence that the whole inventory
contains none; the mechanism cannot guarantee a daily closing story.

## Positive-basis prompt clarification (#127)

The existing v2 `reason` and `quote` must explain and support a positive basis,
not merely human impact. A beneficial act/change identifies who or what benefits;
wonder and connection need no measured outcome. Good intentions or routine
administration alone are insufficient, while concrete good announcements remain
eligible with honest timing. Unsupported optimism still requires null.

This is a provisional prompt clarification, not a semantic gate. The actual
secondary model has not been evaluated against it. Captured v2 work keeps its
original prompt/evidence identity and is not re-reviewed; new requests receive
the changed prompt hash. Response shape, admission, configured ceilings and source
eligibility are unchanged. The longer enabled prompt consumes additional input;
its exact provider token cost has not been measured. Independently reviewed examples establish expectations, not model
performance or completion of the daily good-story goal. Useful supply outside a
packet remains a separate opportunity question.

## Process steps and main-card wording (#127, 2026-12-21)

On 2026-12-10 a closer whose source reported only an opened investigation was
presented as order restored. The enabled closing rubric now says that an opened
investigation, inquiry, review, complaint or legal proceeding is a process step, not
a resolution, and cannot be the positive basis, while an accurate main card that
states only what was opened remains possible. Completed protective work stays a
possible positive basis. After #302 removed the fixed reader role, the rubric calls
the other cards main cards and the main agenda instead of professional ones; earlier
wording in this record is historical. The v2 closing schema, captures and
validation are unchanged, and the disabled prompt is untouched; only the enabled
prompt hash changes, so old enabled reviews are not reused. Offline tests cover the
prompt and the contract path where such an item is a main card and no closer is
chosen. They cannot show that a model declines the closer, so the semantic row of
#127 stays open until a live or replayed packet shows it.


## Open consultations (#127, 2026-12-28)

On 2026-12-24 a closer whose source reported only two open public consultations
was presented as community protection of waterways. The process-step list now reads
investigation, inquiry, review, complaint, legal case or consultation, all qualified
by "opened". A consultation that ended in an adopted rule can still count through
enacted rights or completed protective work. The enabled prompt hash changes again,
so earlier enabled reviews are not reused.
