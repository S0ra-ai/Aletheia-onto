# Current limitations

> Honestly: what it cannot do, and why that is design rather than defect.

Back to [English README](../README.md) · [中文 README](../README.zh-CN.md)

## Stored but inert

**This section has been emptied out.** It was the most dangerous category, because an
interface can look functional while silently ignoring stored logic. In particular,
`guard_expression`, `filter_expression`, `depends_on` and the ontology dimension of
permission policy are live and fail closed. Derived versions now carry the workflow and
rule-evaluation metadata, including explicit overrides. They also retain aggregates, axioms,
event types, cross-source links, ontology-specific permission policies and anchored knowledge.
Knowledge review status and provenance are inherited; mappings require review again.
Instance state, event history, temporal observations, decisions and conversations remain with
their original version. Source bindings still read live data: derivation is not a data snapshot.
`tests/test_derive_completeness.py` checks verdicts, permissions, knowledge retrieval and rollback,
as well as reviewing, publishing and deriving the resulting version again.

The console can derive a draft directly from a published detail page with publish
capability, then open a comparison against its source. Mappings still require review;
derivation does not publish the version or migrate instance history. Version labels are
trimmed and contain 1 to 50 characters. They need not increase or follow semantic versioning.

The mapping page can review individual or selected pending rows with evidence and notes.
Selections are limited to the current page; the API accepts 1–200 unique IDs and rejects
the whole selection if any row is missing, belongs to another ontology or is already
reviewed. Refresh clears the selection and open form. Omitting `mappingIds` preserves
the whole-ontology pending operation, whose confirmation includes other pages and filters.
Review capability and an editable version are required.

TypeScript generation projects the published model but does not generate server routes,
OpenAPI schemas or a full client for every endpoint. It wraps assessment, explanation and
timeline because those response shapes are pinned from the raw API; other calls remain the
caller's code. The SDK consumes live source data and is not an offline data bundle. Generation
reads the complete declaration in one database snapshot and is bounded by model size rather
than by source row count. It does not install dependencies or compile on the server; the
downloaded file is compiled in the test suite. A field or generated type name that would
collide is refused rather than renamed silently.

Portable model bundles carry the declaration model, extensions, workflows, anchored
knowledge and ontology-specific permission policies, but never runtime history or source
rows. Source bindings are resolved by scanned table and column names, not by database ids,
so target names must match. Permission roles must already exist in the target installation.
Bundles are structurally validated but not signed; authenticity depends on the transfer
channel. Import never publishes and never preserves mapping approvals: every mapping returns
to pending. Version 1 `core-model` bundles remain importable but contain only the original
core sections.

Service API keys inherit any platform role, including a custom one; they cannot define a
separate object-level scope or a capability subset narrower than that role. There is no IP allowlist, automatic
rotation or approval workflow for creation. Expiry is mandatory at issuance (up to ten
years), revocation is immediate, and only a SHA-256 digest plus a display prefix is stored.
The secret is shown once and cannot be recovered. API keys cannot perform password changes
or session logout.

Custom roles compose the six route capabilities and are assignable to users, API keys and
SSO groups. Built-in roles are immutable through the HTTP API; a custom role's code and
system flag are fixed after creation, while its name, description and capability grants can
be replaced together with an audited `PUT`. Capability changes affect existing sessions and
keys on their next request. A custom role can be deleted only when no user, active API key or
SSO mapping references it; its object and tool policies are removed with it.
An administrator cannot disable their own account, reassign their own account to a role
without `platform:admin`, or remove administration from the role they are currently using;
all three refusals are enforced by the server.
An account can be deleted permanently; its sessions are removed with it, while audit and
business history keep the username as evidence. Deletion is session-only and refuses the
currently signed-in account. Disable remains the reversible option for people who may return.
There are no per-user overrides, deny rules, or roles that combine route capabilities with a
different object-level policy set: object policies remain attached to the role code.

Business glossary terms are operational vocabulary keyed by source and object code. They are
not part of a version snapshot, a comparison or a portable bundle, and changing one never
blocks or requires publication. A term may be shared by several objects; matching prefers a
longer term and then its weight, and the preview reports the winner rather than hiding an
ambiguity. Attribute and relation aliases are not yet exposed, so routing only resolves whole
objects today.

Value types are versioned declarations, not runtime validators for source rows. They make the
model consistent and give generation one authoritative definition, but this platform reads
source systems rather than owning their writes, so an upstream table can still contain a value
outside a declared enum or range. Validation happens at declaration time (pattern compiles,
bounds are ordered, base type matches the attribute) and when a bundle is imported. A bundle
from an older version without value types remains importable; attributes then carry no value
type.

Published and retired model declarations are frozen across the authoring services, including
regeneration, rule status, knowledge review, axioms and workflow definitions. A shared transaction
guard prevents a write checked on a draft from landing after publication. Access policies remain
operational configuration, and runtime instance transitions and event records remain writable.
The administrative controls reflect those restrictions; a changed definition belongs in a
derived version. See `tests/test_model_freeze.py`.

Version comparison reads declarations in one consistent database snapshot and pages its
results, but computes the comparison in memory. Its cost grows with the complete model,
including knowledge content. It is a structural comparison, not a proof that two expressions
are logically equivalent. It does not persist an immutable release artifact or compare
source-instance values; current access-policy changes are visible only to administrators.

- **List endpoints are paginated where the row count is a function of the customer's data, and
  deliberately not where it is not.** Six take a page and return a `pagination` block:
  `/ontologies/{id}/mappings` (the one that can realistically reach tens of thousands -- a row
  per mapped column), `/ontologies/{id}/rules`, `/ontologies`, `/data-sources`,
  `/data-sources/{id}/apis`, `/auth/users`, `/ontologies/{id}/knowledge/documents`, plus the two
  that already did and the three histories capped with an explicit `truncated` flag (events at
  500, attribute versions at 1 000). Not passing a `limit` still returns **everything**, which is
  the property the current screens rely on -- several read `array.length` for a tab count and
  several key their empty state off it, so a quiet default cap would have made those numbers
  wrong without making anything fail.

  The lists left unpaginated are ones whose length is bounded by *platform configuration* rather
  than by the customer's schema: `/permissions/roles`, `/permissions/policies`, `/tools`,
  `/tenants`, `/industry-blueprints`, the quota resources, and the static catalogs
  (`/units`, `/resolvers`, `/axiom-kinds`, `/source-types`, `/writeback-channels`). A pager on
  a configuration table of roles is ceremony, and the honest thing is to say so rather than to add one.
  `/conversations/{id}`'s messages are the one judgement call left: they are bounded by how long
  a person keeps typing, and a session long enough to need a page is not one this console has.

  **The two append-only lists page by cursor.** `limit`/`offset` re-counts from the top every
  time, so a row arriving between page one and page two pushes everything down by one and the
  reader sees a row twice or -- on an audit trail, which is the one that matters -- never.
  `/governance/audit-log` and `/governance/model-invocations` take `beforeId`/`afterId` and
  return a `cursors` block, and `tests/test_list_pagination.py` demonstrates the offset defect
  and then shows the cursor walking the whole trail while rows are being added underneath it.
  The other lists keep offset paging: they are review queues and configuration tables that
  nobody writes to while reading.

  The other half of the same sentence *was* a defect and is fixed: four endpoints
  (`/governance/audit-log`, `/governance/model-invocations`, `/governance/decisions`,
  `/tools/pending-reviews`) accepted a `limit` and forwarded it to SQL unclamped, and SQLite
  reads `LIMIT -1` as *no limit*. `?limit=-1` returned every row the deployment had ever
  written -- not a large response but an undeclared export endpoint. `tests/test_query_limit_clamping.py`
  holds that both ways (a live request with a hostile `limit`; a source check that every route
  taking a `limit` clamps it or hands it to something that does), and
  `tests/test_list_pagination.py` holds the two properties above: no limit returns everything,
  and `total` is a real count rather than the size of the page.

## Structural expressiveness ceiling

By design, not bugs. These are the next phase's work.

| Constraint | Location |
|---|---|
| **Cross-source matching happens in memory**: the secondary source is read row by row and compared, under a row cap; slow when its match column is unindexed | `entity_resolution.py` |
| **No transitive inference across sources**: A↔B and B↔C never imply A↔C — that would introduce a correspondence nobody declared | `entity_resolution.py` |
| **History covers only what the platform observed**: a source that overwrites values in place still lost its own history. `coverage` reports the window it can actually answer for | `temporal.py` |
| **Aggregates compute in Python**, not pushed down as SQL. Buys identical behaviour across all three dialects; costs a row cap | `aggregation.py` |
| **Row-level permission filters are judged per candidate row.** The filter is an arbitrary sandboxed expression, so it cannot be pushed into SQL: with a filter configured, listing an object reads one row per candidate up to the candidate cap. Without one, only the returned page is read | `object_service.py`, `workflow_permission.py` |
| **Object listings consider at most 100 000 candidate rows**, so `total` is a count within that window rather than a `COUNT(*)` of the source | `object_service.py` |
| **Relation classification depends on schema quality**: a database without foreign keys or NOT NULL gets the weakest classification | `relations.py` |
| **CSV and REST never infer foreign keys**: relation semantics require declared structure, and a relation resting on a naming coincidence cannot be explained | `file_adapter.py`, `rest_adapter.py` |
| **CSV reads the whole file per query**: fine at extract scale, wrong at warehouse scale | `file_adapter.py` |
| Type hierarchy caps at 16 levels; derivation at 5 passes | `type_hierarchy.py`, `derived_attributes.py` |
| **No full OWL/DL reasoning**, no open-world assumption | deliberate, see [ADR-0005](adr/0005-semantic-generality-ceiling.md) |

> Relation cardinality, type hierarchy, cross-object aggregation, derived attributes, units and
> dimensions, business events and temporal validity are no longer on this list. See the
> [capability matrix](capabilities.md) and [ADR-0012](adr/0012-cross-object-aggregation-and-relation-semantics.md),
> [ADR-0013](adr/0013-derived-attributes-and-units.md),
> [ADR-0014](adr/0014-type-hierarchy-and-business-events.md),
> [ADR-0015](adr/0015-open-data-sources-and-temporal-validity.md).
>
> Extension points are no longer on this list either: data source adapters, rule functions,
> route policies and writeback executors are all registrable. See
> [the extension guide](extending.md).

## Engineering limitations

- **Connection pooling exists and is off by default.** `ONTOLOGY_CONNECTION_POOL_SIZE` reuses
  platform-database connections for PostgreSQL and MySQL; `0` keeps the old behaviour of one
  connection per `connect()`, which is what every existing deployment has and what an operator
  upgrading should get unless they ask otherwise. The setting is off rather than on because
  switching it on changes how many connections the deployment holds open, and that is a
  capacity-planning decision, not one to make silently on somebody's behalf.

  Keying is what makes it safe. A pool entry is `(db type, connection URI, schema)` — exactly
  the things each adapter configures on the session when it opens a connection (PostgreSQL's
  `search_path`, MySQL's time zone). Borrowing for one tenant cannot hit the entry another left,
  and `tests/test_connection_pool.py` asserts that directly rather than reasoning about it. A
  returned connection is rolled back before it is parked, and closed instead if the rollback
  itself fails, so no borrower inherits an open transaction.

  **SQLite is never pooled, whatever the setting.** `sqlite3.connect` binds a connection to the
  thread that opened it, and a pool is thread-safe by construction — so a pooled one handed to
  another thread raises inside whichever query runs first. Since the platform database is SQLite
  in most deployments, that makes this a correctness boundary and not a tuning choice.

  **There is still no transaction boundary across `connect()` calls**, and that is a correctness
  property rather than a performance one. The publish path used to be the example: it read its
  preconditions in one connection, assessed the release gates outside any connection (they read
  the live source databases for drift), and wrote in a third. A mapping reviewed in between was
  invisible to all of them, so the race ran the wrong way — one administrator's publish
  validates with every mapping confirmed, a second rejects them, and the first publishes an
  ontology whose stated precondition is false at the moment it is written. It re-checks inside
  the writing transaction now, and `tests/test_rule_engine_safety.py` reproduces the interleaving
  deterministically by making the gate assessment perform the interfering edit. Other
  multi-connection paths have not been audited one by one.
- **Credentials are still not encrypted at rest — but they no longer have to be stored.** A
  data source password or a model API key written straight into the row sits in the platform
  database in plaintext, so in that configuration that database *is* the credential store:
  protect it with filesystem permissions and database access controls. What changed is that
  there is now an alternative. Either value may be a **reference** instead of the secret:

      connection_uri = "env:CONTRACTS_DSN"
      api_key        = "file:/run/secrets/azure-openai-key"

  Resolved at connect time, in the one place every adapter goes through (`get_adapter`), and
  never on a display path — the settings page shows the reference, which is what tells an
  operator which secret a row is using. A reference that resolves to nothing raises rather than
  connecting with an empty credential, because an empty password fails as *"the password is
  wrong"* and sends the reader to the wrong problem.

  This is deliberately not encryption. A per-row encryption layer needs a crypto dependency the
  zero-dependency kernel does not carry, and one whose key is stored beside the ciphertext is
  worse than none because it looks like protection. Not storing the secret is the option that
  needs nothing, and it removes the row rather than obscuring it.
- **Rate limiting is off unless configured.** Set `ONTOLOGY_RATE_LIMIT_PER_MINUTE`;
  `aletheia preflight` reports an externally reachable deployment that has not. Counters are
  per process, so the effective limit is the configured value times the worker count.
- **CSRF protection is not implemented, and is not applicable as the API stands.** The
  platform authenticates with an `Authorization: Bearer` header and sets no cookies, so a
  browser never attaches credentials to a cross-site request on its own. Reintroducing
  cookie-based sessions would make it applicable — see `SECURITY.md`.
- `platform_db` signatures are **all widened to `PlatformDb`** (context, path or string).
  The former `Path | str` annotation rejected contexts in type checkers even though
  runtime accepted it ([ADR-0010](adr/0010-platform-context-replaces-global-singleton.md)).
- The HTTP layer has 209 endpoints, all of them in `routers/`, grouped by concern: auth, data
  sources, knowledge, metamodel, model governance, semantic/agent/automation, tenancy,
  workflow/permission. Four more are declared on the app itself and are not in that count --
  `/`, `/admin`, `/admin/` and `/admin/{frontend_path:path}`, which is the single-page shell
  and nothing else. This paragraph said "of which **31 are still declared in `api.py`** -- the
  app shell (`/`, `/admin/*`, `/health`, `/files`, `/metrics`), backups, and the demo
  bootstrap", and every part of that had drifted: the number, the list, and the distinction.
  `/health`, `/files`, `/metrics` and the demo bootstrap are in `routers/` now, and the count
  could not move with them because it was prose. The shell is what is genuinely the app's own
  edge rather than a domain, and keeping it here is a decision rather than a queue to be
  emptied: moving it would give a reader one more file to open to find where the SPA is served
  from. `tests/test_documented_claims.py` counts both numbers now, in both languages.
- **The object browser used to show every related table's columns in one grid, and that is
  fixed**: it renders only the attributes of the selected object. A row belongs to one table, so
  every column belonging to another was a dash in every row -- fourteen of them on the demo
  schema -- and a reader could not tell which columns were about the row in front of them. The
  fix is the one this page named: render the columns of the table the instance came from.

  What found it was the placeholder rule: `render: (x) => x || '-'` used to defeat both the
  component tests and the browser sweep, because a dash is text. Both treat the placeholder set
  (`-`, `—`, `暂无`, `N/A`) as empty now, which is how these fourteen were found at all.
- **Response types are generated, and the screens read them where they can.** Seven row types
  (`Ontology`, `SemanticMapping`, `BusinessRule`, `PermissionRole`, `AuditLogItem`,
  `ModelInvocationItem`, `DecisionRecordItem`) are aliases of declarations in
  `frontend/src/types/generated.ts`, which is produced by `scripts/generate_types.py` and whose
  staleness fails CI.

  The rest are hand-written **on purpose, and the reason is worth stating rather than leaving as a
  to-do.** The generated file describes the *wire*; half the console's endpoints are normalised in
  `api/index.ts` before a screen sees them -- `/permissions/policies` sends `can_read` and the
  policy table reads `canRead`. For those, the screen's type is the normalised shape, and forcing
  it onto the generated declaration would mean deleting the normaliser that the blank-column
  defects were fixed by. Aliasing them was tried: `tsc` rejected four of them, naming exactly the
  fields (`canRead`, `toolType`, `tableName`) that the normalisers exist to produce.

  So there are two mechanisms rather than one, and each is tested: `test_generated_types.py` for
  the wire shapes, `normalise.test.ts` for the mapping onto what the screens read. A backend field
  rename is caught by one or the other, and the generated file says which kind of type it is.
- **The interface is bilingual, and most of what the server says can be translated with it; what is
  left is the CLI, and the refusals nobody has named yet.** Nineteen screens read from
  `i18n/messages/`; the sentences the server composes -- advice, gate verdicts, audit findings, the
  kernel's recommendation, the explanation of an instance -- now travel with a **stable code and the
  facts they are about**, so the console says them in the reader's language and falls back to the
  server's sentence only for a code it does not know. `scripts/i18n_audit.py` holds that in CI, and it
  now needs **no allowance at all**: `KNOWN_BACKEND_PROSE` is empty, kept because the mechanism is
  what notices the *next* untranslated server sentence, and an entry that matches nothing fails the
  run. **Failures** joined them: `error_codes.py` identifies a refusal from the sentence the domain
  layer raised, `decorate` puts `code` and `facts` beside `detail` on the way out, and the console
  says its own sentence when it knows the code. That covers authentication and authorization, the
  login and password rules, and the governance refusals a reader is most likely to meet -- publishing
  without confirmed mappings, editing a published ontology, an object with no source table.

  What is left is measurable rather than vague: of the 175 single-sentence Chinese refusals the
  backend raises, **165 are named**. That is the count of literal `raise` sites; the registry as a
  whole holds **352 codes**, because the refusals built from an f-string -- the ones a reader meets
  with a value inside them -- are named as well, and **10** remain. The extension-author batch is
  most of the difference: a framework's extension authors are users too, and the person writing an
  adapter, a resolver, a writeback executor or a dialect profile reads these sentences through
  `aletheia verify`, the modelling screens and their own first run. `tests/test_error_codes.py`
  holds the 10 as a ceiling, so it can only fall.

  An unnamed refusal is not broken -- the console shows the server's sentence, which is true and
  readable, just in the other language. What is left is mostly internal invariants a user cannot
  reach at all (`instance_key` rejecting a malformed key, `schema` rejecting an empty DDL
  declaration, the extension registry rejecting a duplicate name), where a translation nobody
  reads would only look like coverage. What is left after the extension-author batch is the set
  that fires only when the platform itself is misassembled — a `SchemaBundle` whose declared
  tables are not in its DDL, a template with an unreplaced placeholder. **The CLI is bilingual
  too** (`--lang en`, or `ONTOLOGY_LANG`),
  covering everything it says about itself: help text, its own errors, the sentences it composes
  about what it just did, and the `doctor` hints that explain why a driver is missing. What it
  does not translate is the JSON it prints — that is the API's output, and it stays Chinese for
  the same reason the English console falls back to it: the payload's shape and vocabulary are
  the contract a pipeline parses, and translating it would make one response say different things
  to different callers.

- **The frontend has a test runner now, and it covers the layer it can.** `npm test` runs
  vitest in `node` with **no DOM** -- no jsdom, no Testing Library, no component rendering --
  over the pure code between the wire and the screens: the payload normalisers (moved out of
  `api/index.ts` into `api/normalise.ts` so they could be), `label()`'s fallback, the sentence
  helpers in `i18n/text.ts`, and the lookup in `i18n/translate.ts`. That is where the silent
  failures lived: four times a table drew nothing for every row because a normaliser read
  `camelCase` off a `snake_case` payload, and nothing anywhere failed.
  What it deliberately does **not** cover is anything that needs a rendered component -- a
  mis-sorted list, a button wired to the wrong handler, layout. Those stay with
  `scripts/ui_smoke.py` and `scripts/i18n_audit.py`, which drive a real browser, and with
  `tests/test_frontend_type_agreement.py`, which holds each screen's fields to what its
  endpoint sends. Three checks, three questions, no overlap claimed.
- **Versioned migrations exist** (`migrations.py`). Alembic is deliberately not used:
  it depends on SQLAlchemy and would break the zero-dependency kernel, while its useful
  properties here—a version ledger and ordered application—are provided directly.
- **Not published to a package index at all.** `pip install aletheia-onto` resolves to nothing;
  the name is not on PyPI, and `aletheia` on PyPI is an unrelated project by another author. The
  wheel builds and installs from a checkout -- CI does exactly that into a clean virtualenv --
  but there is no version to pin and no `pip install -U` to upgrade with. The release workflow
  exists -- tag, version check, build, install the built wheel and run the loop, then upload --
  and what it waits for is a PyPI trusted publisher, not code. Publishing is the step
  between "a repository you clone" and "a framework you adopt", and it is listed in
  [framework readiness](framework-readiness.md#not-there-yet).

  **Not yet split into multiple PyPI distributions** is the later question: once published, one
  package plus optional extras, with the extras carrying the eventual seams without freezing them.

See [`docs/architecture-debt.md`](architecture-debt.md) for located details and
[`ROADMAP.md`](../ROADMAP.md) for sequencing and blockers.
