# Changelog

## [Unreleased] — Reliability rehabilitation

Changes after 26 December 2026 are kept as one file each in [changelog.d](changelog.d/README.md)
until the next release moves them here.

### Changed
- Render compact cards as MarkdownV2 blocks with their votes inside the text: a bold
  title linking to the article, an italic "category · source" line, the plain body, and
  a last line with "👍 Полезно" and "👎 Мимо" links (English "👍 Useful", "👎 Not useful")
  that carry the same full vote token as the former buttons. Card numbers and the
  compact `reply_markup` keyboard are removed; without a bot username the `/vote`
  fallback stays. Messages break only between cards, and only a card longer than one
  message is cut inside its body, title first and votes last, so a partial delivery
  credits only cards that fully arrived. The compact footer instruction is one line
  under its own label; `cards` mode is unchanged. Ready editions frozen before rollout
  keep their bytes, and an unaccepted native edition prepared before it is rejected at
  import. Refs #331.
- Space Groq routes around the title shortlist. When the review primary is on a
  tight-TPM provider (Groq's free tier allows 8,000 tokens a minute), a shortlist
  attempt on it leaves the 60 s not-before that the secondary already had, the review
  primary waits for it, and the deadline gate reserves that wait even for a single
  attempt. A Gemini primary behaves as before. This is the engine step before making
  Groq the configured primary reviewer. Refs #338.
- Add `--edition-phase held-report` and `--edition-phase resolve` for a prepared edition
  held after its claim. The report prints one JSON object from the saved records, with
  no network and no writes, and exits 0. Resolve records the operator's count of chunks
  visible in the chat (`delivered`, `not_delivered` or `partial --delivered-chunks N`,
  with a required note) in an exclusive `.cache/edition_resolution.json` marked as
  attestation, not transport evidence. It applies accounting once, only for articles
  fully inside that prefix, closes a reserved supplement, and only then marks itself
  applied. It handles a claim with no receipts, receipts with no confirmed chunk that
  are not applied, and a rejected first chunk (`failed`, nothing confirmed, applied with
  nothing counted); anything else is refused. It refuses a claim younger than one hour
  and an attested prefix beyond what the receipts allow (0 after `failed`, at most
  `attempted` otherwise), and the sender rechecks for a resolution before accounting
  and before its applied marker. A finalized resolution counts as a
  finished claim for inspection and the next day's preparation, never for claim or
  send. An unfinalized one keeps the edition held. Refs #337.
- Read numbers in a translation by the target language. In Russian and other
  decimal-comma languages every comma is a decimal point and spaces group thousands, so
  `0.125 ms` → `0,125 мс` is accepted and `1234 ms` → `1,234 мс` is rejected as a changed
  value. English and unknown target languages keep the earlier reading. Synthesis
  presentations use the same check with their publication language. Refs #332.
- Send the title shortlist straight to the review secondary, as its single attempt,
  when the newest archived review before today shows the same primary model
  `unavailable`. That attempt needs the base reserve plus the 60 s secondary spacing,
  not the primary's 25 s timeout as well. On Dec 25 the primary timed out and about
  300 s of slack left no room for a secondary attempt, so the shortlist did not run.
  Refs #334.
- Add an optional, default-off title shortlist (`review.shortlist`). Before a fresh
  packet is planned, one request offers up to 100 unseen eligible titles in the
  planner's category-turn order, trimmed to a 13,000-character weighted budget where
  non-ASCII counts double, and asks for up to 30 numbers worth a full look. Picked
  items are offered first within their category's turn; category balance, the
  protected oldest place, retry, closing and trial reservations, the evidence cap,
  the packet, its prompt, dispositions and checkpoints are unchanged. The request
  uses the review primary (25 s, 2,048 output tokens on Gemini or 512 elsewhere, no retry) and at most one secondary
  attempt, shares the review's pacing and request budget, is skipped when the
  managed deadline leaves less than 230 s plus the translation timeout, and leaves
  today's packet on any failure. A review fallback on the route the shortlist used
  waits until 60 s after it. Refs #324.
- Retry the primary review once when its only failure is a server-side HTTP 500,
  502, 503 or 504, before the secondary fallback replaces it. The retry runs only
  while at least 120 seconds plus the translation timeout remain before
  `PREPARATION_DEADLINE`; 429, authorization errors, timeouts and invalid output
  still go straight to the fallback. On Dec 21, 22 and 23 the primary returned a
  single 503 and the fallback delivered every edition. Refs Lenivvenil/digest-prod#180.
- License the engine under MIT (Copyright (c) 2026 Ivan Kuzmin) by the owner's
  decision of 2026-12-21, replacing the same day's no-license decision. The package
  declares `license = "MIT"` and ships LICENSE with the third-party notices. Help
  stays best-effort through public issues, with no support or release commitments.
  Refs #148.
- Weight effective priority within a category instead of using it as a strict order.
  Coeval sources of one category, and the protected oldest pick, now take a
  date-seeded turn where each source holds as many tickets as its priority, so a
  top-priority source no longer takes its category's place every day. Head time and
  first observation still come first, and priority still never orders categories.
  Packet membership and request hashes change from the first run after rollout.
  Refs #309.
- Record the owner's decision that the repository is a personal project, public for
  reading only, with no license grant, support, private vulnerability-reporting
  channel or release commitments. Closes the public-readiness track in #148.
- Name opened investigations, inquiries, reviews, complaints and legal proceedings as
  process steps that cannot be the positive basis of a humane closer, while an
  accurate main card about them stays possible. The closing rubric now calls the
  other cards main cards rather than professional ones. Only the enabled closing
  prompt hash changes; schema, captures and validation are unchanged. Refs #127.
- Treat invitations to register for or attend an upcoming webinar, conference or other
  event as a promised discussion, not news, in the review prompt, whatever the
  publication date and even on the event day, unless the supplied text reports a
  concrete development, finding or decision. A decision or rule published now that
  takes effect later stays eligible. Review prompt hashes change as for #302. The
  native editor rubric is not in this repository and is unchanged. Refs #303.
- Align typography in the RSS quotation of a delivered investigation target. A model
  quotation that differs from the source title or excerpt only by U+2010, U+2011 or
  a nonbreaking space now records the exact source slice and passes revalidation,
  as ordinary narratives already did; changed words are still rejected. The
  delivered card field and full-source passages keep literal matching. Refs #304.
- Leave out entries dated more than 24 hours after the checking instant. Collection
  records the reason `future` and saved-candidate review `future_publication`, apart
  from age; the legacy collector skips such entries without caching them and its
  summary log counts them. The allowance is part of the eligibility policy, so the
  first review after upgrade rechecks saved exclusions once. A packet planned before
  upgrade that holds such an entry is no longer eligible at native import that day.
  Refs #303.
- Remove the fixed "technology architect" reader from the factual reading-brief
  prompt. `source-passages-v5` asks for a brief of the supplied source and keeps the
  model's interpretation and presumed reader interests out of it; citation,
  qualification, contradiction and abstention rules are unchanged. Saved v4 reading
  states are not reused, so a reading or frozen handoff in progress at upgrade is
  held. ADR 0010 still requires real-source acceptance before enabling source reading
  with v5. Refs #302.
- Remove the fixed "technology architect" reader from the review and legacy summary
  prompts. Review relevance now means the reader's configured interests in any field,
  including culture, art and society, without requiring a link to technology,
  business or the reader's work, while engineering items are judged by the concrete
  decision, constraint or condition their evidence supports. The legacy summarizer
  appends `review.editorial_context` to its neutral role. Review prompt hashes change,
  so old-prompt slots are not reused and a packet planned before upgrade but answered
  after it fails closed as a changed contract. The reading-brief prompt, the closing
  contract and the native editor are unchanged. Refs #302.
- Match blocklist keywords as whole words. `sports` no longer drops "esports", and a
  keyword ending in `*` matches a word prefix. Collection, candidate review and
  investigation signals share the rule, which is now part of the candidate eligibility
  policy, so the first review after upgrade rechecks saved blocklist exclusions still
  inside their recency window. The collection summary counts recent articles the
  blocklist left out. A blocklist written for substring matching may now block less,
  for example `trump` no longer drops "trumpeter". Refs #307.
- Share review-packet places across categories. After the protected oldest item and
  reserved retries, each free place goes to the category with the fewest admitted
  items, and coeval ties rotate by UTC planning date instead of source name. Priority
  still orders sources within a category but no longer lets a few categories take
  every place. Packet membership and request hashes change from the first run after
  rollout; schemas, limits and call counts do not. Refs #309.
- Report candidate work that packet limits leave out. Planning logs the admitted count,
  eligible unseen and retry candidates left out by category, and categories with
  eligible work but nothing admitted; the archived candidate summary adds
  `deferred_by_category`. The evidence bundle, its identity and the review request are
  unchanged, and candidate packets still report `omitted_articles=0`. Admission order
  is unchanged. Refs #306.
- Recover presentation translation from one transient provider error or unreadable
  answer. In ordinary prepared publication, the existing single extra completion per
  invocation now also covers a first HTTP 500, 502, 503 or 504 and a complete answer
  with no readable translation JSON. Protected-content, coverage and language failures
  are still never retried, and other callers keep one call. Refs #301.
- Reject untranslated card bodies in presentation translation. A card body (article
  summary or optional closer) that echoes the canonical English text, or is mostly
  English prose once URLs and quotations are set aside, now fails the existing
  structural contract with the closed `untranslated` validation reason, so the edition takes the marked canonical
  fallback instead of presenting English as a successful translation. Saved
  translations are revalidated on reuse. Retry after extraction failure is separate
  remaining work. Refs #301.
- Accept target-locale typography in presentation translation checks. Digit-group
  spaces, a space before a percent sign, the decimal comma and localized quotation
  delimiters no longer reject the whole translated batch; changed digits, URLs and
  quoted words, and added or removed quotations, still do. Seven of the eight retained
  contract rejections since October were of this kind.
- Add explicit native-only delivered research continuation for the existing narrative,
  research-plan, grounded-ranking and configured presentation contracts. Bind native
  phase intent/results and acquired snapshots; preserve cumulative source budgets,
  exact origin/quote validation, legacy result fields and existing fragment ownership.
  Unknown work holds without model API fallback, refetch or send. Native result schema3
  retains native provenance; controller adoption remains separate. Refs #55.
- Extend the local native-editorial candidate with separately versioned, reviewed
  closing/comparison values. Preserve exact source approval/credit, per-source
  observations, accepted-main dependencies, optional publication controls and final
  composition acceptance without fabricated English/provider records. Reuse exact
  admitted content for archive and Telegram; older native optional blobs stay withheld.
  No runtime settings, generation, schedule or deployment changes. Refs #55.
- Add a local, explicit external-editorial integration candidate: export planned
  source evidence before provider dispatch, project unchanged source-reviewed
  cards, and require exact final-composition acceptance before native readiness,
  claim or send. Reuse archive/rendering and receipt-owned delivery without model
  calls or fabricated EN/provider provenance. Existing ordinary paths remain;
  adoption, runtime integration and editorial/free-operation acceptance are open.
  Refs #55; see the draft ADR0005 amendment.
- Draft delivered-only question-routed Irritator investigation under
  `question-routed-documents-v2`: preserve the whole selected canonical card field,
  label the research question and possible implications, choose relevant query
  sources, and acquire at most one external complete HTML document or actual RFC
  section from verified discovery. Original-page discovery and searches share nine
  actual HTTP starts, counting redirects/address fallbacks, within the existing
  three-model-call/180-second stage limits. Oversized evidence is omitted whole;
  the 8,000-character ranking cap measures the candidate array, not the total
  prompt. Old unexecuted compact policies are held unchanged; unbound legacy
  contracts and existing publication artifacts remain intact. Offline structural
  checks do not establish live semantic usefulness or runtime deployment. Refs #77.

### Added
- Show in `/bubble`, per category, how many distinct items the review model saw on the
  last seven UTC dates and how many of them were published, categories with nothing
  published first. Items come from saved review packets that at least one model
  answered; a repeated item counts once, a date with no answered packet is shown as a
  gap, an unreadable packet is skipped and counted. The reply also lists the sources
  with the highest and lowest published/seen ratios, the share of the three
  most-included sources, and the shown categories with no votes. When the reply would
  pass Telegram's 4096-character limit, publishing categories are dropped first. Refs #326.

### Fixed
- Carry eligible retained counterevidence fragments through exact accepted native
  composition, archive, schema-5 readiness, reservation, fragment-specific receipt
  consumption and proof-bound expired-unclaimed release. Keep legacy schema-3/4
  bytes and PendingNative fields; recover exact unclaimed import prefixes without
  recomposition while retaining conflicting predecessor dispatch as a manual-proof
  hold. Native semantic stages and controller activation remain separate. Refs #55.
- Preserve delivered-card investigation compatibility for native primary archives
  with an explicit native-origin contract, strict source/acceptance/receipt rereads,
  separate sidecars and an exclusive execution claim. Reuse existing downstream
  validators and fragments without fabricated provider reviews or changed legacy
  field sets. No runtime activation, provider/cost decision, native fragment insertion,
  primary-state mutation or transport is included. Refs #55.
- Bind new selected-source comparison response schemas to their captured EN/RU
  language, requiring Russian presentation fields and English null presentation.
  Preserve exact historical generic-v2 captures as readable, non-reusable
  evidence without replay or rewrite. Local validation, calls, publication
  containment and frozen payloads are unchanged; this excludes a known invalid
  wire shape, not proof of useful or faithful generated analysis. Refs #55.
- Add optional metadata-only Groq 429 quota diagnostics to failed translation
  sidecars: one recognized dimension and bounded numeric limit/used/requested
  values plus a separate retry hint. Unknown/ambiguous message forms are omitted;
  raw messages, prompts, credentials and account identifiers are not retained.
  Existing header facts, retry/cooldown policy, byte caps and cache replay remain
  unchanged. This improves future diagnosis, not Russian-output success. Refs #55.
- Draft source-specific comparison v2 binds canonical and translated observations
  to their own retained evidence; interpretation remains subject to semantic
  review. Existing v1 attempts stay non-replayable across upgrade, with no new call
  or frozen-payload rewrite. Refs #55.
- Add explicit default-true `synthesis.publish` containment for newly prepared
  comparison prose, retaining normal bounded generation, private evidence and
  report-only resume surrender. Frozen payloads remain unchanged. Refs #55.
- Separate reader-facing copy from operator diagnostics in newly rendered editions.
  Keep a concise source/translation notice, localize static labels to the configured
  presentation language even on canonical fallback, and move the daily archive's
  full blind-review dump behind its existing sibling `.review.json` link.
  A closed caveat vocabulary compacts repeated scope warnings while preserving
  material qualifications, exact search-failure counts and unknown wording. Full
  canonical investigation reports remain unchanged. Source-feed dates become
  readable dates; source credits retain their exact wording and URL on a separate
  paragraph. Telegram splitting prefers paragraph and sentence boundaries while
  preserving text, UTF-16 bounds, URLs and coverage. Saved fragments and frozen
  payloads are not rewritten; no model call, cache identity, receipt or replay rule
  changes, and no semantic or live-runtime acceptance is implied. Refs #55.
- Retain each validated, deduplicated discovery proposal before a later validation
  can be cancelled. Save pending before metadata, preserving valid work without
  inventing provenance if the second write fails; ordinary preparation still
  revalidates and may generate for remaining slots. Schema and send barriers are
  unchanged. Refs #132. See the
  [ADR0013 amendment](decisions/0013-discovery-exploration-state.md#validated-prefix-recovery--132-2026-10-12).
- Supply the frozen origin publication day to all three delivered-bound Irritator
  requests, distinguishing edition reference, scheduled dates and observed occurrence
  while retaining literal quotes and exact unbound requests. This repairs missing
  context without guaranteeing temporal fidelity or counter-evidence quality;
  retained state and one-attempt rules are unchanged. Refs #77.
- Make `/bubble` count recorded source inclusions on the seven UTC calendar dates
  ending on its observed report date. Share those counts across the score and lists,
  omit unusably dated history, and label source-inclusion evenness without claiming
  viewpoint diversity. Retain history and transport; the private `_diversity_score`
  wrapper now requires keyword-only `today`. Refs #132. See the
  [ADR0021 amendment](decisions/0021-catalog-feedback-boundaries.md#source-inclusion-report-window--132-2026-10-12).
- Avoid duplicate dependency-update proposals after root cleanup: the single root
  Dependabot pip scan already discovers immediate-child requirement manifests.
  Remove the overlapping directory declaration; retain all pins and moved paths. Refs #148.
- Preserve full numeric literals beside unit suffixes during presentation translation,
  admitting unchanged-value spacing and rejecting changed attached values. Saved
  translations retain existing revalidation/fallback without rewrite or retry. Refs #55.
- Point missing-runtime-config errors to the actual disabled-example setup guide,
  preserving the missing path, exception and CLI exit behavior. Refs #148.
- Show known future source-feed timestamps on prepared review-backed main cards in
  the configured output language, after translation and without changing canonical
  evidence or model inputs. Bind the intended UTC day once at presentation entry;
  crossing midnight now fails the existing past-date freeze guard while preserving
  accepted work and any translation/archive effects. Saved ready payloads remain
  unchanged. This does not establish event timing or semantic acceptance. Refs #55.
- Attribute future protected-content translation failures to a bounded canonical field
  and token class, without retaining translated text or changing fallback. Refs #55.
- Frame serialized supplement diagnostics as JSON code, preserving the exact JSON
  payload, companion archive and surrounding formatted prose. Refs #148.
- Render source article-title link labels literally in Markdown archives and review
  previews, preserving canonical evidence, destinations and formatted prose. Refs #148.
- Escape literal backslashes in Telegram MarkdownV2 text while preserving saved
  ready payloads and the separate link-destination encoding rules. Refs #148.
- Identify known evidence items in bounded disposition contradiction/duplicate errors
  without retaining raw output or changing editorial decisions. Refs #55.
- Reject malformed explicit Telegram/Markdown enabled flags instead of coercing
  quoted `"false"` into enabled delivery; omitted defaults are unchanged. Refs #148.
- Keep non-finite or negative feed Retry-After values inside the existing bounded
  retry policy, preserving successful peer sources and the 2s invalid-header fallback. Refs #148.

- Remove an unsupported archive-success claim from the empty-card notice and
  document legacy retry/archive caveats without changing delivery behavior. Refs #148.

- Make `--check` credential guidance respect disabled Telegram delivery and label
  feed-only results without implying model or delivery readiness. Refs #148.

- Avoid an inspection hold warning during a legitimate first prepared send.
  Actual sender refusals still explain retained receipt evidence; status, transport
  and accounting rules are unchanged. Refs #220.

- Make each review selection reason the published card text instead of a justification:
  it reports what the title or excerpt says and who says it, never rates or labels the
  item ("concrete", "relevant", "significant") and adds no effects, benefits or context the
  text lacks; a title-only item is restated and nothing more. Closing rules now state
  that they apply only to closing.selection, so the positive-basis wording no longer
  leaks into main cards. The rubric is shorter than before. Refs #327, #328.
- Make the card-text reason retell the excerpt in one or two of the model's own sentences,
  naming who reports it, in the third person and not as the bare title; the title is
  restated only when the excerpt adds nothing. A Groq replay of the Dec 22–26 packets
  showed the first wording turned most cards into the bare title. Refs #327.
- Trim the compact Telegram footer. A successfully translated edition no longer shows
  the machine-translation notice or its "Автоматический обзор RSS-выдержек." lead, so it
  ends with the last card and the one vote line; the translation failure notice stays.
  A reviewed OGL notice on a card is shown as one line "Источник: <publisher>, лицензия
  OGL v3.0" (English "Source: <publisher>, licence OGL v3.0") with the licence linked,
  placed with the votes. Both changes are made at compact render time: the Markdown
  archive, the attributed card and the ready metadata keep the full notices, and the
  `cards` mode is unchanged. Refs #346.

### Changed

- Retain existing controlled validation reasons and bounded protected-content
  categories for newly rejected optional closer translations, after business-record
  sizing. Valid main prose, optional fallback, request/cache identities and terminal
  replay stay unchanged; historical causes and semantic fidelity remain unknown.
  Refs #55.
- Clarify attribution, uncertainty, negation, scope and material caveats in every
  shared RSS review reason, including an enabled closer. Future request identities
  change; accepted and frozen work remains unchanged. This is a prospective prompt
  clarification, not proof of faithful generated prose. Refs #55.
- Add a default-off selected-source comparison for ordinary prepared RSS editions,
  with one paired EN/RU response, accepted-reference local no-repeat state and a
  full-publication layout gate. Enabling it surrenders report-only resume generation
  at both entrypoints; investigation and main translation retain their own rules.
  No new sender dependency, article/vote credit or live-quality acceptance is added.
  Refs #55; see the [bounded decision](decisions/0005-optional-presentation-translation.md#optional-selected-source-comparison-55).
- Add [support](../.github/SUPPORT.md) and [security reporting guidance](../.github/SECURITY.md)
  with safe reproduction details and explicit reporting limits. Security-policy links
  use repository-qualified destinations for GitHub’s dedicated policy page. Refs #148.

- Reserve unmet active-trial opportunities inside the existing fresh candidate
  packet, counting all already-admitted trials and preserving oldest/retry/closing
  obligations. Use age-first trial turns with whole-item fit and at most one final
  unprotected ordinary donor per promotion. `adaptive.trial_slots` now applies even
  when automated management is disabled; zero disables only extra promotion.
  Ordinary and experimental source preparation share the rule; saved recovery,
  immutable evidence and request/detail budgets remain unchanged. This is not a
  professional quota or drainage guarantee. Refs #121, #132. See the
  [admission amendment](decisions/0008-candidate-selection-progress.md#bounded-active-trial-reservation-121--132-2026-10-13).

- Allow one bounded same-route explicit-429 recovery per ordinary prepared-main
  translation invocation, paired with one physical attempt in report-only resume.
  Other translation callers retain no-retry defaults; historical cache/frozen state,
  request identities and timeout defaults/range stay unchanged. A configured
  90-to-150-second increase remains separate. Refs #55. See the
  [recovery contract](decisions/0005-optional-presentation-translation.md#bounded-prepared-main-429-recovery-55)
  and [resume admission](ADVANCED_OPERATIONS.md#independent-comparison-and-resume).

- Retire the import-only root `CLAUDE.md`; `AGENTS.md` remains the working guide.
  Claude clients now use [native AGENTS support](https://code.claude.com/docs/en/memory#agentsmd)
  under its documented version, settings and precedence conditions. Older or restricted
  discovery modes no longer receive a repository-provided import bridge. Refs #148.

- Consolidate pinned manifests under `requirements/`, disabled examples under
  `docs/examples/`, and release history and third-party attribution under `docs/`.
  Old root-relative source paths are retired; maintained commands and links use
  the new paths. The packaged notice's `License-File` metadata and archive-member
  path migrate with it. Dependency pins, example and notice contents, runtime
  behavior and retained state are unchanged. Refs #148.

- Share collection-portfolio composition between fresh preparation and direct
  execution through the existing source-scoring application. Preserve source
  identity/order, per-source clocks, allocation rules and scenario effect boundaries;
  no runtime setting or retained-state change. Refs #148. See the
  [ADR0021 ownership amendment](decisions/0021-catalog-feedback-boundaries.md#collection-portfolio-ownership--2026-10-12).

- Group the six optional source-reading implementations under `digest.source_reading`
  and shorten the working guide around canonical documentation. Retire old internal
  Python imports; preserve `python -m digest.reconciliation_checkpoint` as the CLI
  entrypoint. Retained wire, request hashes and execution ordering stay unchanged;
  reading remains off by default. Refs #148. See the
  [ADR0009 layout migration](decisions/0009-selected-source-admission.md#source-reading-package-layout--2026-10-11).

- Clarify the humane closer's supported positive basis using its existing reason
  and quote. This provisional prompt change preserves captured work and configured limits;
  reliable daily selection remains unverified. Refs #127.

- Retain a bounded parser-owned reason for failed required translation batches,
  preserving canonical fallback, legacy error spelling and terminal cache behavior.
  No raw response or exception text is added. Refs #55.

- Retain one successful local feedback-collection observation, including empty polls,
  and log its previous/current age in the existing collect CLI. Cursor trust and
  acknowledgement barriers stay separate; the added field changes saved bytes/SHA,
  and older compatible writers drop it. No cadence or recovery change. Refs #148.

- Optional reader completion now belongs to one frozen accepted attempt (#164).
  Internal Page constructors/setters migrate to owned completion with separate pending
  and history-0 evidence; retained valid wire and exact route spelling stay unchanged.
  Decoding now rejects redundant completion contradictions, orphan pending completion
  fields and malformed immutable-owner shapes earlier. Reading remains off by default.
  See the [ADR0009 amendment](decisions/0009-selected-source-admission.md#attempt-owned-page-completion--2026-10-10).

- Prepared held-state inspection now explains observable dispatch/application
  evidence and remaining unknowns through a bounded warning, without changing
  status outputs, reading extra state or adding recovery actions. Refs #220.


### Changed
- Prepared publication now owns exact receipt readback, strict accounting, supplement
  consumption and verified applied marking in one operation. Its Python sender takes
  `config`; the separate prepared policy/apply branch, `_merge_delivery` and public
  `mark_applied` are retired. CLI, persisted formats, write order and held-state rules
  remain unchanged. Refs #220.


- Verify category preparation through the shared existing-codec save/readback operation
  and revalidate every accepted presentation reference against `.cache` (#220, slice 2).
  Preserve category prose/trends, optional perspectives, distinct no-news rules and all
  persisted/CLI contracts. Retire internal `finish_preparation`, `_present_snapshot`,
  `existing_preparation` and `resume_preparation`; use explicit admission,
  `present_preparation`, `inspect_preparation`/`recover_preparation` and `preparation_stats`.
  Missing or changed checkpoints now stop before presentation and retain evidence.
  Receipt-owned application remains separate work. See the
  [ADR0015 continuation](decisions/0015-application-workflow-ownership.md#verified-category-acceptance--220-slice-2).

- Preserve optional safe HTTP-rejection facts in failed translation records
  (partial #55 / G5): allowlisted status/code and bounded retry/quota headers fit
  within the existing cache allowance. Routing, retries and canonical fallback stay
  unchanged; broader accounting and acceptance remain open. See the
  [ADR0020 amendment](decisions/0020-explicit-model-execution.md#optional-translation-http-rejection-facts--55--g5).

- Strictly preload prepared accounting inputs before the first accounting write
  (#220, slice 1). Complete current-writer source history is preserved; malformed,
  sparse or unknown-field records now hold accounting instead of being reset.
  Default legacy reads and ordered nontransactional writes are unchanged. See the
  [ADR0017 amendment](decisions/0017-confirmed-delivery-application.md#strict-prepared-accounting-preflight--2026-10-09).

- Route feed collection, configuration probes, discovery, article acquisition and optional
  liveness through one public-address fetch boundary (#218). Each hop connects only to
  validated public IPs while retaining original Host/TLS identity, with no global DNS
  override or ambient proxy. GETs now have three redirects and separate 2 MiB raw/decoded
  limits; gzip/deflate decoding is bounded. Unsupported/chained/multi-member encodings
  and URL credentials fail technically. Caller parsing, feed retry/backoff, HEAD status
  rules, logical provenance and persisted formats remain intact; article concurrency no
  longer needs a process-global lock. See ADR0026 for deadlines and compatibility limits.


- Share credential-safe Telegram diagnostics across prepared, direct/legacy,
  supplementary, discovery and feedback operations (#219), preserving their distinct
  retries, receipt interpretation and persistence barriers. Response/error request
  metadata is now a token-free diagnostic copy; sent request bytes are unchanged.
  Safe errors omit raw response reason/Location/body, and feedback no longer temporarily
  changes global HTTP logger levels. See the [ADR0017 continuation](decisions/0017-confirmed-delivery-application.md#telegram-diagnostic-boundary--2026-10-09).

- Record the accepted [target architecture and staged migration](ARCHITECTURE.md#target-architecture-and-migration)
  under #164, with an editable diagram and explicit ownership, compatibility and
  acceptance boundaries. This documentation change does not implement the target
  or establish runtime, semantic or zero-cost acceptance.

- Reconciliation now consumes one validated immutable input (#207). Direct Python
  callers remove parallel source/state parameters from planning, preparation and
  execution. `verify_reconciliation_input` is removed; parsing takes `(raw, input)`
  and returns frozen content, while the operation owns completion and admission.
  [ADR0009](decisions/0009-selected-source-admission.md#one-immutable-reconciliation-authority--2026-10-09)
  gives the migration and trust boundaries. Persisted schemas, request bytes, offline
  planning, both providers and conservative uncertain-attempt holds remain unchanged.

- Retired the unintegrated grouped-point prototype `digest.reading_points` (#207)
  and its two dedicated test files. Direct Python imports now fail; no replacement
  shim is supplied. [ADR0010](decisions/0010-group-source-points-with-qualifications.md#retire-the-unused-grouped-point-prototype--2026-10-09)
  preserves exact historical code/test links and the failed research findings.
  Supported optional source reading, qualification evidence and source fixtures remain.

- Primary review now shares the caller's same-loop semaphore, spacing lock and
  timestamps, provider/model cooldowns, local cap and spent-attempt count with
  later translation even when full-source reading is disabled (#215). Existing
  caps/cooldowns can reduce admitted review attempts; zero-retry settings and
  primary/fallback holder sharing remain. The configured interval carries across
  stages without extra calls or allowance. Independent invocations, cross-loop
  rebinding and durable-ledger ownership remain unchanged. See the
  [ADR0020 amendment](decisions/0020-explicit-model-execution.md#primary-review-pacing-correction--2026-10-09).
  Synthetic timing proof does not establish the cause of HTTP 429 or live success.

- Candidate admission now carries exact selected occurrences and canonical RSS
  evidence together (#211). Shared item preparation and bundle serialization remove
  repeated sanitization, proposed-bundle rebuilds and the temporary empty packet.
  The internal `candidate_policy.plan_articles` returns `AdmittedCandidates | None`
  instead of an article list; private `_admit_candidate` and `_closing_opportunity`
  helpers retire. Scheduling, size limits, request/persisted bytes and strict
  validators remain unchanged; no test-count reduction or editorial acceptance is implied.

- Restore visible, grounded Irritator material inside a later ordinary compact
  edition ([#208](https://github.com/Lenivvenil/digest/issues/208), continuing #77).
  New attempts target canonical cards from an exactly confirmed/applied publication,
  retain source occurrence and presentation provenance, and exclude speculative
  hypotheses from target-bound query planning. Accepted material can accompany an
  edition on origin day D+1 through D+3, before the closer, using its existing
  translated presentation or canonical fallback. No additional model/search calls,
  retries, jobs, token allowance or billing capacity are added. Ready schema 3 binds
  separate supplement coverage and the current review checkpoint; main-only ready2
  and historical ready1 remain readable. Consumption precedes the applied receipt
  marker, and uncertain dispatch is never replayed. Rollout requires the existing
  runtime receipt barrier to persist the consumed attempt under digests/ and the
  existing post-prepare step to receive the owner ID. Ordinary semantic/editorial
  acceptance, aggregate coverage and the <=1,500-test goal remain separate gates.

- Closing-enabled RSS reviews now request a complete optional v2 card separately
  from professional selections, within the existing shared detail allowance
  ([#127](https://github.com/Lenivvenil/digest/issues/127)). Selected dispositions
  derive from validated cards; contradictory residuals remain unresolved. Invalid
  optional output preserves main cards and fallback behavior. Disabled request
  bytes and historical v1 records remain compatible; translation and publication
  use the existing path without extra model calls or token allowances. See the
  [contract amendment](decisions/0014-optional-humane-closing-item.md#complete-optional-response-card--2026-10-09-amendment).
  Synthetic coverage does not establish the remaining ordinary runtime editorial
  acceptance or activate any source.

- Ordinary Irritator query/search fan-out owns its payload and diagnostic counts
  together (#204). This is a deliberate exported Python API break: `generate_queries`
  now returns `QueryBatch` (`.queries_by_narrative`, `.diagnostics`), and
  `search_all_sources` returns `SearchBatch` (`.signals`, `.diagnostics`); both remove
  `diagnostics=`. Names/import paths remain; the
  [migration map](decisions/0025-owned-irritator-fanout-results.md#compatibility-and-migration)
  lists destinations. Individually cancelled query children now propagate
  `CancelledError` instead of accidental `TypeError` or duplicate-claim masking.
  Non-cancelled `run_irritator` status and bounded persisted evidence remain unchanged.
  Rollback must retain ADR0024-compatible sender and poller readers and saved state.

- Editorial selection validation now shares one item-rule owner (#202). Live
  salvage validates items directly instead of reparsing synthetic responses or
  branching on exception text. Strict literal quotes, narrow live typography
  alignment, duplicate/error ordering and both ASCII-escaped size gates remain;
  checkpoint revalidation keeps its separate persisted-trust boundary.

- Retired the root RSS import bridges `digest.review`, `digest.candidate_dispositions`,
  `digest.candidate_storage` and `digest.candidate_review` (#194). Python consumers
  must import their canonical domain/application/storage/presentation owners; no
  replacement shim is supplied. The old `save_candidate_progress(retire=...)`
  dispatcher becomes explicit `checkpoint_candidates` or `persist_candidates`.
  [ADR0016's migration map](decisions/0016-candidate-contracts-and-retirement.md#retire-the-rss-import-bridges--2026-10-08)
  lists destinations and retired private aliases. Canonical types, persisted formats,
  CLI/run/config and the supported feedback/discovery/source-scoring interfaces remain.

- Preserve full article identity in new vote links and confirmed attribution
  (#199). Ready editions now use schema 2; readers retain schema 1, and claims and
  receipts stay schema 1. Existing short votes/history remain readable without
  guessed migration. Known-colliding unstarted legacy editions are held before
  dispatch. Once full-token links are published, both sender and poller require a
  compatible-reader engine; an arbitrary older pin is not a safe rollback.

- Give the existing protected unseen-candidate opportunity to the oldest fitting
  identity before technical retries and fresh backfill. This changes future
  admission order within existing limits; it adds no model calls or packet slots
  and preserves stored decisions and optional closing protection. See
  [#196](https://github.com/Lenivvenil/digest/issues/196) for the explicit freshness,
  source-diversity and character-budget tradeoffs.

- Search adapters now own response validation and bounded buffering (#190).
  The bounded Irritator no longer installs or removes response hooks on a caller's
  HTTP client. Direct/legacy Hacker News requests now reject bodies over 512,000
  decoded bytes, refuse redirects and check status before reading the body.
  Bounded search already enforced those rules; its request/policy identity, limits,
  saved results and source pacing remain unchanged.

- Category preparation now owns its save and empty-completion decisions (#189).
  The single-caller internal `edition_runtime.save_accepted_preparation` helper and
  undocumented `selection_complete` keyword are retired. Internal callers must use
  the category coordinator or the appropriate canonical acceptance boundary.
  `finish_preparation` retains its default snapshot presentation behavior. CLI,
  historical category outcomes, persistence formats and effect ordering are unchanged.

- Bounded Irritator ranking now owns admission and response evidence together (#187).
  The private `_ranking_candidates` and `_ranking_audit` helpers are removed;
  `_admit_ranking` supplies one packet/pending-audit result, and `_parse_rankings`
  returns ranked output with its completed audit instead of mutating an optional
  caller-supplied audit. Direct internal imports require adaptation. Saved JSON,
  request bytes, ranking policy, limits and supported CLI behavior are unchanged.

- Retired the unused internal reading-angle publication protocol (#183):
  `reading_brief.BriefRun`, `enrich_selected_cards`, `_render`, `_citation_note`,
  `mark_briefs_delivered` and `reconcile_briefs_delivered`. Direct Python imports of
  these names now require migration; no supported CLI command is removed or silently
  redirected. Candidate-bound source preparation, its acquisition/request engine,
  reconciliation and historical state readers remain unchanged. Source fixtures and
  qualification evidence are preserved; [ADR0010](decisions/0010-group-source-points-with-qualifications.md#retire-the-unintegrated-reading-angle-publication-protocol--2026-10-08)
  records the precise retirement and historical implementation reference.

- Explicit model execution ownership (#147-B): `ModelExecution` owns lazy per-loop
  concurrency, pacing, cooldowns and local request counts outside `LLMConfig`.
  Internal model-consuming Python helpers now require an explicit execution argument;
  budget/wait helpers take `(config, execution)` and limits take `(config, execution, limit)`.
  Approval reloads return both settings and their owner. Public CLI/run entrypoints
  remain compatible. Fresh versus initialized-sharing copies, independent loop resets,
  durable reservations and absolute deadlines retain the policy recorded in
  [ADR0020](decisions/0020-explicit-model-execution.md). No persisted state migration
  or provider/source policy change is introduced.

- Disabled-by-default humane closing slice (#127): optional same-response
  designation, exact delivery-slot/source provenance, strict preparation v1/v2
  compatibility and isolated presentation before archive/freeze. Main capacity,
  sender and receipts stay unchanged. Source activation, translated capacity and
  editorial acceptance remain open. A fitting closing explanation shares the
  existing translation request, with independent optional-field validation. Exact-feed
  NHS/Environment Agency credits share the final archive/frozen card path; optional
  split attribution is omitted, while required-main attribution holds before send.

- First discovery slice (#132): configurable cross-field proposal targets, deterministic
  least-recent-offer preference within fair passes, and finite exact-proposal validation
  cooldowns in existing delivery metadata. Legacy approval bindings and send barriers
  stay intact; active feeds and daily candidate scheduling are unchanged. Professional
  coverage after approval and real recommendation quality remain open.

- Prepared-edition summaries retain actual collection, review and archive results;
  cache-only resumes do not report historical work as new fetching (#55, #120).
- Relevance selection no longer receives the publication-card cap. The complete
  validated report is retained, while locally capped overflow stays eligible for
  ordinary later processing instead of becoming editorial rejection (#121).

- Offline reconciliation response binding validates a sparse evidence input against
  exact request/admission/completion metadata and original citation IDs. It preserves
  nominated conditions without claiming semantic completeness or adding dispatch.

- External evidence responses enforce the existing 512,000-byte decoded-body limit
  during streaming; the fixed-endpoint arXiv adapter applies the same bound in both
  investigation paths. The fixed arXiv endpoint explicitly rejects redirects, including
  when a custom caller enables them; owned pipeline callers already rejected them.
  Oversized bodies fail explicitly without parsing a prefix.
  Accepted bytes and charset decoding are retained. This bounds accumulated response
  data, not decompressor allocations or XML-parser memory. Existing MD5 article/source
  IDs remain byte-identical and are explicitly marked as non-security hashing.

- Bounded investigation queries (#77) use optional literal source provenance.
  Valid nonempty queries proceed without a copied source phrase; the mandatory
  anchor proposal was superseded before deployment. Query planning receives labelled
  hypotheses separately from source claims; ranking still excludes those hypotheses.
  Useful retrieval and semantic relations remain acceptance gaps.
  Exact cited target/final URLs are excluded from external candidates with explicit
  diagnostics; different documents from the same publisher remain eligible.
- Draft source admission (#122) reuses complete-source acquisition and exact/estimated
  request accounting from #107, bound to current saved candidate selections. Durable
  generation-intent holds and actual per-page fallback provenance remain separate from
  #55 semantic acceptance; technical completion does not publish draft prose.
- Candidate accounting (#121): ordinary review-led preparation captures pre-slot
  identities and resumes later bounded packets through persisted selection evidence.
  Existing accepted editions still take precedence. Same-response typed per-ID
  dispositions distinguish metadata reasons/duplicates from capacity-deferred work;
  old missing reasons remain unresolved. Exact source objects and packet-local archives
  keep resolved history outside current-work admission, with reversible exclusions
  and unsent selections recoverable. Real-output and sustained throughput acceptance
  remain open.

- Prepared-edition boundary (#120): accepted canonical analysis is resumable before
  presentation; exact Telegram payloads are frozen and remotely persisted before a
  separate sender claims them. Message IDs and complete article coverage are retained;
  ambiguous sends or incomplete state persistence hold replay. Existing daily schedule
  and job ceilings remain unchanged; natural-release acceptance is still required.

- English current documentation and safe onboarding; historical records retain their
  original language, and no software-license grant is supplied.
- Configurable generated-text translation with a pinned route, bounded requests,
  canonical fallback and durable content/target/model/prompt-bound cache. Absent
  configuration preserves legacy generation. Finite runtime acceptance includes a
  faithful prompt-v2 archived narrative and visible English fallback after a rate limit.
- Compact daily editions (#105) preserve selected text, links and article identities
  across bounded Telegram chunks. Durable reservation precedes publication; only
  confirmed coverage earns delivery attribution, and unknown outcomes hold replay.
  Optional results remain archived. One production edition confirmed five articles
  in one chunk with persisted archive and state.
- Batch-compatible source approvals (#106) bind ordinary-message decisions to a
  current proposal and apply them before collection. Backup/config/state failures
  retain decisions; replay does not duplicate an already configured source.

- Opt-in blind evidence review: immutable RSS snapshot and identical prompts for
  explicit primary/secondary model slots, no implicit provider fallback, optional
  third family only on validated selection disagreement. Strict source-ID/quote
  validation and shared input/output budgets; Markdown plus JSON provenance.
- Blind selection runs before optional category prose. Primary cards survive
  prose failure; abstention/unavailable diagnostics are still archived.
- Synthetic offline contract demo: `python -m scripts.review_fixture --output DIR`.
  This does not call providers and is not evidence of real-model quality.

- Optional LLM pacing controls bound shared concurrency and request spacing across
  all stages, with bounded retries for 429/5xx/transport failures. Permanent
  authentication, billing and missing-model errors fail over immediately.
  Provider diagnostics expose only status and a sanitized machine error code.
- `telegram.required: true` makes incomplete article-card delivery a failed run,
  even when Markdown exists. It is opt-in (default false). Under this policy,
  Markdown alone does not consume new articles after a Telegram failure.

- Telegram card delivery returns `ArticleDeliveryResult` with confirmed counts,
  delivered hashes and feedback attribution. Callers must no longer interpret
  the return value as an article-source dictionary. Exhausted 429 retries raise.
- Dedup commits only articles covered by successful Markdown output or accepted
  Telegram cards; failed categories and undelivered Telegram-only cards remain
  retryable. `--radar-only` no longer consumes articles.
- Picker failures tolerate malformed JSON and invalid field types. Selected
  links must match input articles; titles/source/category retain canonical
  identities, and duplicate or invented links are discarded.
- Source fetch health and delivered inclusion counts now update adaptive stats,
  including fetch observations from unsuccessful runs. Dry-run does not persist
  observations. Nano status uses actual fetch success/failure counts.
- Same-day Markdown runs keep previous output (`YYYY-MM-DD.md`, then
  `YYYY-MM-DD-2.md`, etc.) instead of replacing the earlier digest.
- DEV.to counter-signal search is deliberately disabled with a warning: the
  documented `/api/articles` API does not support full-text `q` search. Existing
  configs remain loadable, but this adapter returns no signals until a supported
  search integration is implemented.

Compatibility notes: by default, Markdown remains an independent successful delivery channel.
With `telegram.required: false`, saved Markdown can acknowledge an article even if Telegram fails; this
patch does not introduce a per-channel outbox or exactly-once delivery. Runtime
workflows must persist cache files after partial runs for selective retries to
survive a fresh GitHub runner. No production workflow or credentials are changed.

## [1.0.0] — 2026-04-07

Historical release record translated from the [original Russian entry](https://github.com/Lenivvenil/digest/blob/0b939fb6b065723eee278069fec546980788e439/CHANGELOG.md#100--2026-04-07). Claims below are preserved as recorded for this release.

First stable release. The project has been running in production since March 2026.

### Features

**News collection**
- RSS/Atom feed collection via `httpx` + `feedparser`
- Parallel fetching of all sources
- Article deduplication by MD5(title|link) with a 7-day window
- Priority-based slot allocation: higher-priority sources receive more slots
- Per-category limit (`max_articles_per_source`) and global limit (`max_total_articles`)
- Recency filtering (`recency_hours`)

**LLM summarization**
- Support for 5 providers: Anthropic Claude, Google Gemini, Groq, Mistral, DeepSeek
- `ProviderChain`: automatic fallback to the next provider on failure
- Category routing: different providers for different categories
- Parallel category processing via `asyncio.gather()`
- Three perspectives format (Optimist 🟢 / Skeptic 🔴 / Realist ⚖️) for top stories
- Cross-category trends at the end of the digest
- Three styles: `analytical`, `brief`, `detailed`

**Delivery**
- Telegram Bot API: a separate card for each article with 👍/👎 buttons
- Markdown files in `digests/` with YAML front matter for Obsidian
- Status footer with run metrics (sources, articles, providers, average score)
- Telegram notification on workflow failure

**Adaptive system**
- User ratings 👍/👎 affect source priorities
- Automatic quality metrics: reliability, productivity, description quality, recency
- Trending-source detection (+1 to priority for growth >50% over 7 days)
- Trial source system: LLM-discovery → Telegram approval → trial period → promote/disable

**Source discovery**
- `--discover`: the LLM generates RSS candidates for underrepresented categories
- URL validation before proposing a source
- Telegram approval workflow with ✅/❌ buttons
- Automatic addition to `config.yaml` after approval

**CI/CD**
- GitHub Actions: daily digest (02:00 + 13:00 UTC) with a test gate (lint, typecheck, tests)
- Weekly discovery (Sundays 06:00 UTC) with a test gate
- Concurrency group prevents concurrent writes to `.cache/`
- Commit-back pattern: cache and digests are automatically committed to `main`

**Security**
- DNS pinning + SSRF protection via `_dns_pinning.py`
- Input sanitization of feed content via `_sanitize.py`
- Atomic JSON writes via `_util.py`

### Quality

- 260+ unit/integration tests (pytest + pytest-asyncio + respx)
- Coverage: all src/ modules
- Lint: ruff (E, F, B rules)
- Type checking: mypy (strict)
- Pre-commit hooks for automatic formatting
