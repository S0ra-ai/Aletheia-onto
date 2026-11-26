<div align="center">

# Aletheia

**A verifiable semantic kernel for legacy business systems.**

Turn the meaning buried in your database schema into a governed domain ontology —
and make every verdict answer *why*.

[![CI](https://github.com/S0ra-ai/Aletheia-onto/actions/workflows/ci.yml/badge.svg)](https://github.com/S0ra-ai/Aletheia-onto/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)
[![Tests](https://img.shields.io/badge/tests-2389%20passing-brightgreen.svg)](docs/testing.md)
[![Docs](https://img.shields.io/badge/docs-read-0f766e.svg)](docs/README.md)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](CONTRIBUTING.md)
[![Code of Conduct](https://img.shields.io/badge/community-code%20of%20conduct-8b5cf6.svg)](CODE_OF_CONDUCT.md)
[![Security](https://img.shields.io/badge/security-policy-ef4444.svg)](SECURITY.md)

English · [简体中文](README.zh-CN.md)

</div>

**Jump to:** [Why](#why-aletheia) · [Quick start](#quick-start) · [Architecture](#architecture-at-a-glance) · [What you get](#what-you-get) · [Screens](#what-it-looks-like) · [MCP](#mcp-in-30-seconds) · [Analytics](#grounded-analytics-in-30-seconds) · [Community](#community)

---

## Quick start

```bash
git clone https://github.com/S0ra-ai/Aletheia-onto.git
pip install ./Aletheia-onto   # dependency-free kernel
aletheia demo                 # connect → model → assess, in one command
```

> **Not on PyPI yet.** `pip install aletheia-onto` installs nothing — the name is not
> registered there, and `aletheia` on PyPI belongs to an unrelated project. Installing from a
> checkout is the supported path for now; see [framework readiness](docs/framework-readiness.md).

```json
{ "ontologyId": 1, "objectCode": "contract", "decision": "approved" }
```

Point it at your own system:

```bash
aletheia init
aletheia connect postgresql://user:pass@host/db --domain contracts
aletheia model 1                  # scan metadata, draft an ontology
aletheia assess 1 contract 1      # produce a verifiable verdict for one instance
```

Scaffold a project that depends on the platform — **not a fork**, so upgrading is
`pip install -U aletheia-onto`:

```bash
aletheia new --list-extensions
aletheia new mycorp --extension rule-function --domain contracts
cd mycorp && pip install -e . && python -m mycorp init
```

→ **[Full quick start](docs/quickstart.md)** · [Configuration](docs/configuration.md)

## Why Aletheia

Retrieval frameworks optimise for *"does this look like an answer"*.
Aletheia optimises for **"can this answer be questioned"**.

For decisions about entitlements, money, compliance or approvals, an answer that merely
looks right is worthless — nobody can sign off on it. So every verdict carries four things:

| | Comes from |
|---|---|
| **Verdict** — order A123 does not qualify for a refund | rule engine |
| **Governing rule** — `refund_window_check` | business rule definition |
| **Evidence** — delivered 2026-07-28, 24 days ago, past the 15-day window | structured query |
| **Decision record** — a persisted `decision_record`, auditable and attributable | decision trail |

```
「Order A123 does not qualify for a refund: delivered more than 15 days ago
 (rule refund_window_check), per Article 3.2 of the After-Sales Policy.」
```

"More than 15 days" comes from a structured query. "Does not qualify" comes from the rule
engine. "Article 3.2" comes from document retrieval, anchored to that rule and confirmed
through governance before it can be cited.

**The difference from Dify / FastGPT / LangChain is not retrieval quality — it is whether
the conclusion can be interrogated.** Retrieval precision is an explicit non-goal.

<div align="center">

![Semantic Q&A with evidence](docs/images/en/01-semantic-qa-with-evidence.png)

*A verdict with its intent, confidence, recommended action and semantic evidence.*

</div>

## Architecture at a glance

![Architecture](docs/images/architecture-en.svg)

Four boundaries keep the model verifiable:

1. **Metadata is scanned, not guessed.** Tables, columns, keys and profiles produce a draft;
   business meaning is a declaration a person can review.
2. **The model is governed.** Objects, attributes, relations, operations, axioms, rules,
   metrics, glossary and value types freeze on publication and travel in a full-model bundle.
3. **Every path is explicit.** Physical mappings are reviewed; operation execution requires an
   exact `object.operation` binding; analytics compiles a visible SQL plan.
4. **Verdicts carry evidence.** A fail-closed rule sandbox and a persisted decision record make
   the conclusion attributable to a rule, a value and an actor.

→ [Architecture details](docs/architecture.md) · [Design decisions](docs/design-decisions.md)

## What it looks like

<div align="center">
  <a href="docs/screenshots.md"><img src="docs/images/en/16-ontology-graph-workbench.png" width="49%" alt="Graph modelling workbench" /></a>
  <a href="docs/images/en/17-object-type-detail.png"><img src="docs/images/en/17-object-type-detail.png" width="49%" alt="Object type detail" /></a>
</div>

<div align="center">
  <a href="docs/images/en/20-grounded-analytics.png"><img src="docs/images/en/20-grounded-analytics.png" width="78%" alt="Grounded analytics" /></a>
</div>

The graph is an editable view of the same model; object type pages put attributes, relations,
operations, constraints, glossary and mappings beside one object; analytics shows the object,
metric, permission filter, SQL, rows and chart behind an answer.

→ **[Full screenshot tour](docs/screenshots.md)** (20 screens, bilingual)

## What you get

| | |
|---|---|
| 🔍 **Metadata onboarding** | Scan any SQL database, a CSV directory, or a REST/OpenAPI service. Oracle, SQL Server, DamengDB, KingbaseES and openGauss ship as declarations — a new SQL engine needs 4 lines, not an adapter. |
| 🧩 **Closed metamodel** | Entity types, data properties, object properties, **axioms** and rules — the five components of GB/T 48000.3—2026. Plus subtype hierarchies, cross-object aggregates, derived attributes with units, business events and attribute-level temporal validity. |
| ⚖️ **Fail-closed rule engine** | AST-whitelisted sandbox. An expression that cannot be evaluated is a **failed** verdict, never a skipped one — a renamed column must not silently disable a blocking control. |
| 📋 **Governance gates** | Publishing is refused while mappings await review, and `--force` **cannot** skip that. Axiom violations block publication: a self-contradictory model makes every verdict it produces suspect. |
| 🔗 **Standard vocabulary** | Export OWL/RDFS and SHACL that external tools can *interpret*, not merely parse — an outside SPARQL query can answer "which class may relate to which". |
| 🧑‍💻 **Typed application SDK** | Project a published ontology into TypeScript from the console, API or CLI. Relations are typed as their target object, and the emitted token-aware client calls assessment, explanation and timeline endpoints. |
| 📦 **Portable full-model bundles** | Move declarations, extensions, workflows, anchored knowledge and scoped permissions between installations from the console, API or CLI. Sources rebind by name; import is atomic, source-free and always returns mappings to review. |
| 🔐 **Multi-tenant & SSO** | Separate schema plus a `tenant_id` column, quotas the tenant cannot raise, and JWT SSO where an unmapped identity gets **no** access rather than a default role. |
| 🔑 **Service API keys** | Issue revocable, expiring credentials for CI, SDKs and background jobs from the console, API or CLI. They inherit one platform role, store only a digest and show the complete secret once. |
| 👥 **User and credential administration** | Create, edit, delete or disable users, reassign roles and reset passwords. Role changes apply to existing sessions on their next request; disable/reset revoke sessions, deletion removes the account and its sessions while preserving audit history, and an administrator cannot lock themselves out. |
| 🧱 **Custom permission roles** | Compose a role from the six route capabilities, assign it to people, API keys and SSO groups, edit its name and grants, and delete it only when unused. Changes apply to existing sessions on their next request. |
| 🗣️ **Business glossary** | Record colloquial names, abbreviations, former names and common misspellings for each object, preview which object a real question resolves to, and let question answering use the same wording. |
| 🎯 **Semantic value types** | Declare reusable enums, patterns, ranges and lengths once, bind compatible attributes, freeze them with the version, carry them through derivation and bundles, and project enums as TypeScript literal unions. |
| 📐 **Governed metric definitions** | Fix one formula per business number: object, aggregation, measure, dimensions and a sandboxed row filter. Certify, deprecate or restore it after publication, carry the definition through derivation and bundles, and generate a typed metric contract. |
| 🕸️ **Graph modelling workbench** | Browse objects and relations as an editable graph; select a node to edit its object, attributes and relations on the right. Search and gap filters expose isolated objects and missing sources. The graph is another view of the model, not a second store. |
| 🔗 **Physical-table mapping connections** | Beyond the review table, connect physical tables and columns directly to business objects and attributes, filtered by source table, object and review status, with pending/confirmed/rejected edges in distinct colours. The object type detail page adds mapping health, coverage, unused columns and identical-name auto-match; every created mapping still needs review. |
| 🤖 **Agent-native modelling over MCP** | An MCP client can scan a database, draft and adjust the ontology, define value types and metrics, inspect and review mapping evidence, inspect operation bindings and run a preflight, and publish only after an explicit confirmation — through the same audited services as the console. |
| 🧭 **Business operation types** | Declare create/update/delete/transition/query/action operations with accepted and returned attributes, sandboxed preconditions and review policy. An exact `object.operation` link binds the execution API, and preflight exposes missing inputs, failed conditions and binding gaps without sending a request; operations freeze, derive, bundle and generate with the model. |
| 📊 **Grounded analytics and saved views** | Ask a business question and see the object/metric it grounded on, the parameterised SQL, the caller's row filter, the rows and a chart. Save the whole query logic as a view that re-plans under current permissions. |
| 🛡️ **Deployment preflight** | `aletheia preflight` blocks the silent misconfigurations: a leftover auth switch, a wildcard CORS, SQLite with multiple workers. `serve` refuses to expose an unsafe config. |
| 🌐 **Bilingual console** | Chinese-first and completely English — every screen, every status chip, and the sentences the server composes. The switch is in the header; `?lang=en` pins the language for a link or a kiosk. The CLI and the API's own error text stay Chinese. |
| 🧾 **Audit reports** | Which published rules **never fired** this period, which publications overrode the gate, and how much of the period is re-examinable at all. |

→ **[Full capability matrix](docs/capabilities.md)** · [Current limitations](docs/limitations.md)

## MCP in 30 seconds

```bash
aletheia --platform-db /absolute/path/platform.sqlite3 \
  mcp --actor claude-code --role analyst
```

Register that command in any MCP client, then ask the agent to:

```text
Scan the contract database. Draft an ontology. Show me pending mappings with evidence.
Add a metric for active contract amount. Preflight the submit operation, then ask me before publishing.
```

The server exposes **36 tools** over stdio JSON-RPC: discovery, scanning, draft editing,
value types, metrics, operations, mapping review and same-name auto-match, bundle import/export,
grounded analytics, preflight and explicitly confirmed publication. Every write is audited
under the launch actor. `tools/list` is authoritative.

→ **[MCP guide](docs/mcp.md)**

## Grounded analytics in 30 seconds

Ask **“How many active contracts are there?”** and the console or MCP returns the object and
metric it grounded on, the caller's row-level filter, a parameterised read-only SQL plan, the
rows and a KPI/bar/line/table chart. When the question cannot be grounded, it asks for
clarification rather than inventing a number. A saved view stores the question and query logic,
not a frozen SQL string, and re-plans under the current caller's permissions.

→ **[Analytics guide](docs/analytics.md)**

## Where to go

| I want to… | Go to |
|---|---|
| See what it produces | [Screenshots](docs/screenshots.md) |
| Install and run it once | [Quick start](docs/quickstart.md) |
| Know exactly how far it got | [Capability matrix](docs/capabilities.md) · [Limitations](docs/limitations.md) |
| Decide whether to build on it | [Framework readiness](docs/framework-readiness.md) |
| Understand the model | [Core concepts](docs/concepts.md) · [Architecture](docs/architecture.md) |
| Plug in a database / rule function / retrieval backend | [Extension guide](docs/extending.md) |
| Connect Azure OpenAI, vLLM or a gateway | [Model endpoints](docs/model-endpoints.md) |
| Ship to production | [Self-hosted deployment](docs/deployment.md) · [Production checklist](docs/production-checklist.md) |
| Know why a design is the way it is | [Design decisions](docs/design-decisions.md) · [All ADRs](docs/adr/) |
| Check GB/T 48000.3—2026 alignment | [ADR-0019](docs/adr/0019-axioms-and-standard-vocabulary.md) |
| Contribute | [CONTRIBUTING](CONTRIBUTING.md) · [ROADMAP](ROADMAP.md) |

## Community

- **Questions and ideas:** open a GitHub Discussion or issue.
- **Bug reports:** include the command, expected result, actual result and a minimal fixture.
- **Pull requests:** run the checks in [CONTRIBUTING](CONTRIBUTING.md); never weaken a test to
  make a change pass.
- **Security:** report privately according to [SECURITY](SECURITY.md).
- **Conduct:** participation is governed by [CODE_OF_CONDUCT](CODE_OF_CONDUCT.md).

If Aletheia is useful in research or a product, cite it through [CITATION.cff](CITATION.cff).

## What this is not

Stated plainly, because it builds more trust than a feature list.

| Not doing | Why |
|---|---|
| Full OWL/DL reasoning, open-world assumption | At odds with verifiability — a conclusion reached by subsumption cannot be traced to a declaration a human made ([ADR-0005](docs/adr/0005-semantic-generality-ceiling.md)) |
| A general graph database / arbitrary triple store | Cannot guarantee every conclusion has an explainable source |
| Rewriting your legacy code automatically | Uncontrollable risk, and not a semantic kernel's job |
| A general-purpose ETL platform | We read metadata; we do not move data |
| A drag-and-drop workflow engine | Workflow exists to serve ontology instance state transitions |
| State-of-the-art retrieval precision | The moat is interrogability, not recall |

## Project status

2389 tests, green on Python 3.11 / 3.12 / 3.13. The kernel has **zero third-party
dependencies** — verified in CI on a bare install, so the ontology, rule engine and
decision records can be embedded in someone else's application.

Every countable claim in this documentation is asserted by a test: the test count, the
per-file breakdown, the endpoint count, the supported Python versions, and the fact that
no link here is broken. A number nobody can verify is worse than no number.

**Stability:** extension points are experimental before 1.0; the *behaviour* the
conformance suites require is stable, its Python signatures are not
([ADR-0007](docs/adr/0007-extension-registry-without-api-stability.md)).

## The name

Aletheia (ἀλήθεια) is Ancient Greek for *truth*, and the name of its goddess. Literally it
means **un-concealment — making the hidden appear**. Business semantics lie buried in table
names, columns and foreign keys; Aletheia surfaces them as a governable ontology.

Its mythological opposite is Pseudologoi, the spirit of falsehood — speech that sounds
plausible and cannot be verified. That is the problem this project exists to solve.

## License

[Apache-2.0](LICENSE)
