# Daily News Digest

**A personal reading list for banking, fintech and architecture, with room to look beyond work.**

Turn your RSS sources into selected reading with a reason to open the original.
Read in Telegram; keep a Markdown archive for Obsidian.

New reader editions keep source links and material caveats concise. Static labels
follow the presentation language even if translation fails and main prose stays
in English. Detailed model/operator diagnostics remain in companion reports;
an archive or successful delivery does not establish factual quality.

[Try it safely](#try-it-safely) · [Run your runtime](docs/CONFIGURATION.md#runtime-configuration) · [Recover an edition](docs/OPERATIONS.md#inspect-an-interrupted-edition)

## A glance at an edition

> **FICTIONAL EXAMPLE · BANKING / ARCHITECTURE**
>
> ### A payment queue survives a settlement-service outage
>
> [Original-source link · trial note](https://example.com/) · Placeholder URL
>
> The trial keeps accepting payment requests while settlement is unavailable.
> For an architect, the useful detail would be how it reconciles balances and handles
> duplicate requests once the service returns.
>
> **Keep in mind:** The trial supplies no production-scale or recovery measurements;
> it would not establish that the design is ready to deploy.

*Illustrative format only. This is not actual news or production-quality evidence.*

<a id="why-digest"></a>

## More than a list of headlines

- **A reason to read.** The ordinary review-led path selects attributed cards from
  bounded RSS evidence. Source links let you inspect the original; a card does not
  imply that the whole article was read.
- **Room to question the story.** Optional [Irritator investigation](docs/ADVANCED_OPERATIONS.md#supplementary-investigation)
  looks for external evidence that could materially change an interpretation or
  practical decision arising from the reading. A second model opinion is a
  different kind of analysis; useful counter-evidence remains an acceptance gate.
- **A reading list that can evolve.** [Votes and source proposals](docs/OPERATIONS.md#feedback-and-source-decisions)
  inform future preparation. New sources need operator approval, with room to
  explore science, culture, society and other fields alongside the professional radar.

There is also an optional [humane closing story](docs/decisions/0014-optional-humane-closing-item.md):
a small moment of kindness, connection or everyday wonder when suitable evidence
exists. It is off by default and needs approved sources; it is not a daily promise.

Ordinary prepared cards can include one default-off [selected-source comparison](docs/CONFIGURATION.md#optional-selected-source-comparison)
when two retained excerpts support a relationship and the complete block fits safely.
The draft v2 contract keeps canonical and RU observations bound to each source,
followed by bounded interpretation; structurally invalid or failed work is omitted.
Exact evidence binding does not establish semantic support: operators can withhold
comparison prose with `synthesis.publish: false` while retaining the bounded attempt
and its evidence.

Prefer broader synthesis? The supported [category-summary mode](docs/CONFIGURATION.md#legacy-format-and-optional-features)
offers cross-category trends and opt-in Optimist, Skeptic and Realist perspectives,
separately from ordinary review-led cards.

An explicit [external editorial path](docs/OPERATIONS.md#external-editorial-candidate)
exports source evidence and imports independently accepted publication-language prose
without calling a model API inside the engine. A draft or per-card pass alone cannot
be claimed or sent: the exact final composition needs machine-readable editorial
acceptance. It reuses the prepared delivery protocol rather than adding a sender.
Versioned native optional content can supply one approved-source closing card and
one source-bound comparison, subject to existing activation/publication settings
and acceptance of their exact final placement; historical unvalidated blobs stay withheld.
Confirmed native archives have separate [delivered-origin entrypoints](docs/ADVANCED_OPERATIONS.md#native-delivered-origins)
for optional investigation, without fabricated provider-review records. Preparation
makes no model/search/send calls; optional execution still needs its admitted route.
Eligible retained fragments can enter a separately versioned native ready edition
only when their exact placement is covered by final composition acceptance; no
scheduler or semantic-stage route is activated by this support.
An explicit [native research continuation](docs/ADVANCED_OPERATIONS.md#native-research-phases)
can preserve narrative/research-plan/ranking and configured presentation without model
API fallback, while retaining bounded source acquisition and the same fragment slot.
This is a reviewable alternative, not a claim of free account entitlement or completed
[#55](https://github.com/Lenivvenil/digest/issues/55) acceptance.

The owner-only `/bubble` command reports recorded source-inclusion counts and their
evenness across seven UTC calendar dates, and per category how many items the review
model saw and how many were published. It does not measure viewpoint diversity;
see the [report's window and limits](docs/OPERATIONS.md#source-inclusion-report).

<a id="quick-start"></a>
<a id="1-install-the-engine"></a>
<a id="2-validate-an-example-without-credentials-or-external-requests"></a>

## Try it safely

Use **Python 3.12+**. From a checkout, install the engine and try the
[disabled example](docs/examples/config.example.yaml):

```sh
git clone https://github.com/Lenivvenil/digest.git
cd digest
python -m venv .venv
. .venv/bin/activate
python -m pip install .
python -m digest --config docs/examples/config.example.yaml --dry-run --radar-only
```

Installation downloads dependencies. The final command is an **offline, empty-input
smoke check**: no enabled feeds, model requests or delivery, and no news edition.
The feed URL and model ID are placeholders. Use `python -m digest --help` to explore
available commands.

<a id="3-configure-a-live-runtime"></a>

### Ready for real sources?

Follow [live runtime setup](docs/CONFIGURATION.md#runtime-configuration) to choose
model routes, enable sources and review output before enabling delivery. This is
the engine repository; keep configuration, secrets, schedules and saved state in a
separate runtime. The engine does not automatically load `.env` or create a schedule.

**Live previews can make external calls:** `--check` probes feeds and `--dry-run`
can fetch sources and call models, consuming quotas. Compact delivery requires the
managed [prepare → persist → claim → send sequence](docs/OPERATIONS.md#persist-claim-and-send).
Enabling Telegram alone does not make a plain `python -m digest` publishable.

<a id="architecture"></a>

## How it works

[![Ordinary prepared path: sources become accepted work, then a frozen edition and delivery receipts. Feedback informs future preparation; optional investigation follows confirmed, persisted delivery.](docs/assets/edition-flow.svg)](docs/ARCHITECTURE.md#prepared-edition-data-flow)

**Preparation** saves accepted editorial work before freezing the edition.
**The runtime** persists readiness and a claim before sending.
**Publication** records confirmed receipts and applies known coverage; the runtime
preserves the resulting state. Interrupted or uncertain delivery needs inspection.

The map follows the ordinary prepared path, not every mode or recovery outcome.
The [canonical lifecycle](docs/ARCHITECTURE.md#prepared-edition-data-flow) owns the
sequence and boundaries. [Full-source reading](docs/ADVANCED_OPERATIONS.md#experimental-source-reading)
is experimental, off by default and unnecessary for ordinary RSS-review cards.

<a id="find-the-right-guide"></a>

## Choose your next step

- **[Run your runtime](docs/CONFIGURATION.md#runtime-configuration)** — sources, models,
  language and delivery settings
- **[Recover an edition](docs/OPERATIONS.md#inspect-an-interrupted-edition)** — inspect
  saved evidence and choose a safe next action
- **[Change the engine](.github/CONTRIBUTING.md)** — make a focused, tested contribution

[All documentation](docs/README.md) · [Domain story](docs/domain/digest/overview.md#one-story-through-the-system) · [Architecture decisions](docs/decisions/README.md)

<a id="development"></a>

<details>
<summary><strong>Development setup and checks</strong></summary>

After the installation above:

```sh
python -m pip install -r requirements/requirements-dev.txt
make check
```

`make check` runs lint, type checking and tests; `make lint`, `make typecheck` and
`make test` run them separately. Unit tests mock external calls. Read the
[working agreement](AGENTS.md#working-agreement) and
[definition of done](docs/principles.md#definition-of-done) before changing a contract.

</details>

<a id="releases-and-licensing"></a>

## Status and license

A runtime can run on GitHub Actions without a VPS. Model access still requires an
entitled provider route, and provider quotas or charges apply; free operation is
not guaranteed. Useful, faithful daily output is still being validated under
[#55](https://github.com/Lenivvenil/digest/issues/55).
Passing tests and confirmed delivery establish narrower facts.

Use the [package version](pyproject.toml), an immutable engine commit and the
[changelog](docs/CHANGELOG.md) together. Follow [upgrade and retained-state guidance](docs/OPERATIONS.md#upgrades-and-retained-state)
before changing a runtime pin.

**This is a personal project released under the [MIT License](LICENSE).** By the
owner's decision of 2026-12-21 it offers best-effort help through public issues only,
with no support or response-time commitment and no release commitments
([#148](https://github.com/Lenivvenil/digest/issues/148)).
[Third-party notices](docs/THIRD_PARTY_NOTICES.md) cover reused components.

<a id="earlier-readme-section-links"></a>
<a id="3-configure-a-live-report-only-run"></a>
<a id="4-enable-delivery-in-your-runtime"></a>
<a id="5-add-a-runtime-workflow"></a>
<a id="cli-reference"></a>
<a id="project-status"></a>
<a id="llm-providers-and-fallback"></a>
<a id="category-routing"></a>
<a id="choosing-models"></a>
<a id="experimental-source-reading"></a>
<a id="sources-and-categories"></a>
<a id="обратная-связь-и-адаптивная-система"></a>
<a id="adaptive-source-management-and-feedback"></a>
<a id="формат-дайджеста"></a>
<a id="digest-format-and-perspectives"></a>
<a id="автоматическое-обнаружение-источников"></a>
<a id="external-counter-signals-and-source-discovery"></a>
<a id="cache-and-persistence"></a>
<a id="language-and-optional-post-translation"></a>
<a id="compact-daily-presentation"></a>
<a id="candidate-coverage-during-preparation"></a>
<a id="environment-variables"></a>

<details>
<summary><strong>Following an older README link? Find its current guide</strong></summary>

These retained section anchors lead here. Open the relevant guide:

- **Setup and CLI:** [live runtime and workflow](docs/CONFIGURATION.md#runtime-configuration),
  [CLI](docs/CONFIGURATION.md#cli-options), [environment variables](docs/CONFIGURATION.md#environment-variables)
- **Models and sources:** [model/category routes](docs/CONFIGURATION.md#model-routes),
  [source settings](docs/CONFIGURATION.md#sources-and-categories),
  [experimental source reading](docs/ADVANCED_OPERATIONS.md#experimental-source-reading)
- **Reading and presentation:** [format and perspectives](docs/CONFIGURATION.md#legacy-format-and-optional-features),
  [language and translation](docs/CONFIGURATION.md#language-and-optional-post-translation),
  [compact delivery](docs/CONFIGURATION.md#delivery-settings)
- **Feedback and exploration:** [feedback/source decisions](docs/OPERATIONS.md#feedback-and-source-decisions),
  [external investigation](docs/ADVANCED_OPERATIONS.md#supplementary-investigation),
  [source discovery](docs/OPERATIONS.md#source-discovery)
  ([opt-in native generation](docs/NATIVE_DISCOVERY.md))
- **Saved work and delivery:** [persisted state](docs/STATE_AND_EFFECTS.md#publication-records),
  [candidate continuation](docs/ADVANCED_OPERATIONS.md#candidate-continuation),
  [persist, claim and send](docs/OPERATIONS.md#persist-claim-and-send)
- **History:** [prior README and dated status](docs/history/readme-2026-10-08.md#project-status)

</details>
