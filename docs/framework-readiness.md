# Framework readiness

> What a third party needs in order to adopt this as a framework rather than as a product —
> and, in the last section, what is still missing.

Back to [README](../README.md) · [Capabilities](capabilities.md) · [Current limitations](limitations.md)

## Why this page exists

Every other document here describes what the platform *does*. This one asks a different
question, and it is the question an evaluator actually has: **can I build on this without forking
it?** That is the difference between a project and a framework, and it is not answered by a
feature list — a product with every feature still fails it if changing the behaviour you need
requires editing somebody else's code.

The comparison it is written against is the shape of a mature enterprise open-source framework:
install and upgrade from a package index, scaffold a project against it, extend it through
declared points, verify your extensions yourself, and operate it under governance. Each row below
names the artifact that provides the capability and the check that holds it — because a
capability nobody verifies is a claim, and the rows that would be claims are in
[Not there yet](#not-there-yet).

**This page is itself checked.** `tests/test_framework_readiness.py` parses the tables and fails
if a cited file, test, or CLI command stops existing. A capability that quietly disappears takes
its row with it rather than leaving a promise behind.

## Adopt

| Capability | Where it lives | What holds it |
|---|---|---|
| Install from a checkout; upgrade without forking | `pyproject.toml` | `tests/test_packaging.py` |
| The kernel installs with **zero** third-party dependencies | `pyproject.toml` | `tests/test_packaging.py` |
| Scaffold a project that *depends* on the platform rather than copying it | `backend/ontology_platform/scaffold.py` | `tests/test_scaffold.py` |
| Generate typed models for **your** ontology — relations typed as the object they point at | `backend/ontology_platform/codegen.py` | `tests/test_codegen.py` |
| Download the same model projection and SDK from a published version; generated names are collision-checked and the compiled client is tested against real API verdicts | `backend/ontology_platform/codegen.py`, `frontend/src/pages/ontology/CodegenDownload.tsx` | `tests/test_codegen_delivery.py`, `frontend/src/pages/ontology/CodegenDownload.test.tsx` |
| Move the full declaration model to another installation without carrying ids, credentials or rows; bind scanned sources by table and column name in one atomic draft import, from CLI, API or console | `backend/ontology_platform/ontology_bundle.py`, `backend/ontology_platform/cli.py`, `frontend/src/pages/ontology/OntologyBundleImport.tsx` | `tests/test_ontology_bundle.py`, `frontend/src/pages/ontology/OntologyBundleImport.test.tsx` |
| The console's own response types are described from observed payloads, not written by hand | `frontend/src/types/generated.ts` | `tests/test_generated_types.py` |
| Seven of the screens' row types are aliases of those declarations rather than copies of them | `frontend/src/types/index.ts` | `tests/test_generated_types.py` |
| A path from nothing to a verdict that a newcomer can follow | `docs/quickstart.md` | `tests/test_documentation_links.py` |

## Extend

| Capability | Where it lives | What holds it |
|---|---|---|
| Register a data source adapter without touching platform code | `backend/ontology_platform/registry.py` | `tests/test_extension_registry.py` |
| Register a rule function, a route policy, a writeback executor | `backend/ontology_platform/registry.py` | `tests/test_extension_registry.py` |
| **Verify your own implementation** before shipping it, without pytest and without this repo | `backend/ontology_platform/conformance.py` | `tests/test_conformance_suites.py` |
| A model-provider contract, whose failure paths the implementation must supply an instance for | `backend/ontology_platform/conformance.py` | `tests/test_conformance_suites.py` |
| A credential cannot reach the log through a model endpoint's own error text | `backend/ontology_platform/model_client.py` | `tests/test_conformance_suites.py` |
| The platform's own implementations pass the same contract third parties get | `backend/ontology_platform/conformance.py` | `tests/test_conformance_suites.py` |
| An extension point that stops being extended fails loudly, not silently | `backend/ontology_platform/registry.py` | `tests/test_module_boundaries.py` |

## Model

| Capability | Where it lives | What holds it |
|---|---|---|
| A closed metamodel — entity types, data properties, object properties, axioms, rules | `backend/ontology_platform/ontology.py` | `tests/test_axioms.py` |
| Author draft objects, attributes and relations; re-review changed mappings and refuse dependent deletes | `backend/ontology_platform/model_editor.py` | `tests/test_model_editor.py` |
| Cross-object aggregates and derived attributes with units | `backend/ontology_platform/aggregation.py` | `tests/test_cross_object_aggregation.py` |
| Attribute-level temporal validity, and verdicts as of a past instant | `backend/ontology_platform/temporal.py` | `tests/test_temporal_validity.py` |
| Export OWL/RDFS and SHACL that another tool can *interpret*, not merely parse | `backend/ontology_platform/standard_vocabulary.py` | `tests/test_standard_vocabulary.py` |
| Every verdict carries its governing rule, its evidence and a persisted decision record | `backend/ontology_platform/decisions.py` | `tests/test_answer_regression.py` |

## Govern

| Capability | Where it lives | What holds it |
|---|---|---|
| Role-based access with per-object data permissions, failing closed | `backend/ontology_platform/workflow_permission.py` | `tests/test_api_authentication.py` |
| Multi-tenant isolation that a query forgetting its tenant filter cannot breach | `backend/ontology_platform/tenancy.py` | `tests/test_multi_tenancy.py` |
| Quotas a tenant cannot raise for itself | `backend/ontology_platform/quotas.py` | `tests/test_tenant_quotas.py` |
| A state machine per business object, with guards that fail closed | `backend/ontology_platform/workflow_permission.py` | `tests/test_type_hierarchy_and_events.py` |
| An audit trail, and the authenticated principal on every row of it | `backend/ontology_platform/auth.py` | `tests/test_audit_reports.py` |
| Publication gates that `--force` cannot skip | `backend/ontology_platform/governance.py` | `tests/test_rule_engine_safety.py` |
| Review an explicit pending selection atomically; refuse missing, foreign or already-reviewed rows without changing other decisions | `backend/ontology_platform/governance.py` | `tests/test_mapping_review_selection.py` |
| Published and retired declarations stay frozen, including regeneration, rule status, knowledge review, axioms and workflow definitions | `backend/ontology_platform/model_lifecycle.py` | `tests/test_model_freeze.py` |
| Derive reusable declarations, scoped permissions and anchored knowledge in one transaction; preserve mapping IDs and rule overrides | `backend/ontology_platform/governance.py` | `tests/test_derive_completeness.py` |
| Review declaration changes between versions without storage-ID noise; disclose policy differences only to administrators | `backend/ontology_platform/model_comparison.py` | `tests/test_model_comparison.py` |
| A refusal the console can say in the reader's language | `backend/ontology_platform/error_codes.py` | `tests/test_error_codes.py` |

Version derivation carries workflows, aggregates, axioms, event types and cross-source links
alongside the core model. Ontology-specific permission policies retain their filters and
capabilities; global policies remain shared. Knowledge documents and entries receive new IDs
while retaining content, anchors, review status and review provenance. The API returns
`copiedCounts`, and the derivation audit records those counts and the source/new versions.

Mappings return to `pending` and require review again. Value-domain labels remain unchanged,
and their JSON evidence remains readable when review notes are added. Instance workflow state,
event history, temporal observations, decisions and conversations stay with their original
version. Derivation retains live source bindings; it does not snapshot the source data.

Definition writes acquire the ontology row before checking its status, sharing publication's
transaction lock. Regeneration acquires the same lock before discarding any attached definitions
and refuses to rebuild published or retired versions. Draft and reviewing versions allow
declaration changes; the object/attribute/relation editor remains draft-only. The console disables frozen rule and knowledge controls and
workflow deletion. Workflow instances and event recording keep operating after publication.
Access policies remain operational configuration so permissions can still be revoked.
Workflow and axiom writes record the authenticated HTTP actor; rejected writes change no
definitions or audit records. The tests cover SQLite locking and simulated stale snapshots for
the server-database status check; real PostgreSQL/MySQL checks depend on configured test databases.

The detail page's **Version comparison** tab compares the selected baseline with the current
version, including extension declarations and anchored knowledge. Review status changes appear
separately. Knowledge documents align by content hash and entries by document plus ordinal;
replaced content therefore appears as removal and addition. Workflow event types implied by the
definition compare consistently before and after their first runtime use. The read transaction
uses a consistent snapshot; results describe current declarations, not a persisted release
artifact or a snapshot of source instances. The console preserves the baseline in the URL,
pages changes, supports retries and ignores responses from superseded selections.
Users with publish capability can select **Derive a new version** on a published detail
page. Creation opens the new draft's comparison against its source. The form explains
mapping re-review and history ownership, preserves rejected input and prevents repeated
submissions while pending. Draft list editing reaches the existing detail route.
`tests/test_derive_completeness.py` verifies labels, identity and authorization;
`frontend/src/pages/ontology/DeriveVersion.test.tsx` verifies the console flow.

The detail header opens the current draft or reviewing version's pending mappings with
review capability. The mapping page preserves ontology and status in the URL, displays
evidence and review notes, and supports one row or a selected group with an optional note.
Selections stay on the current page. Whole-ontology review requires confirmation that
names its scope across all pages and filters. Conflicts preserve the form and offer refresh.
`frontend/src/pages/mapping/MappingList.test.tsx` verifies these flows without a live server.
The service tests use actual SQLite connections for locking and rollback; this slice does
not add live PostgreSQL or MySQL integration evidence.

## Operate

| Capability | Where it lives | What holds it |
|---|---|---|
| A preflight that **refuses** to expose an unsafe configuration | `backend/ontology_platform/deployment.py` | `tests/test_deployment_preflight.py` |
| `serve` refuses to bind a network address with an unsafe configuration | `backend/ontology_platform/cli.py` | `tests/test_deployment_preflight.py` |
| Container artifacts that run as non-root | `deploy/` | `tests/test_deployment_preflight.py` |
| Backups and a restore that keeps the way back | `backend/ontology_platform/backup.py` | `tests/test_backup.py` |
| Secrets that can stay out of the database entirely | `backend/ontology_platform/credentials.py` | `tests/test_credential_protection.py` |
| A list that grows with the customer's data takes a page | `backend/ontology_platform/pagination.py` | `tests/test_list_pagination.py` |
| The two append-only lists page by **cursor**, so a row inserted mid-read cannot be skipped | `backend/ontology_platform/pagination.py` | `tests/test_list_pagination.py` |
| A caller-supplied limit cannot take the whole table | `backend/ontology_platform/config.py` | `tests/test_query_limit_clamping.py` |
| A bilingual console, checked by reading it in both languages | `frontend/src/i18n/locale.tsx` | `tests/test_ui_messages.py` |
| A bilingual CLI, whose `--help` follows the flag that its own parser reads | `backend/ontology_platform/cli_messages.py` | `tests/test_cli_language.py` |
| Machine integrations authenticate with revocable, expiring service credentials that inherit role capabilities and never expose their stored secret; issue, list and revoke them from API, console or CLI | `backend/ontology_platform/auth.py`, `backend/ontology_platform/cli.py`, `frontend/src/pages/permission/PermissionManager.tsx` | `tests/test_api_keys.py` |
| Administrators manage people and service credentials with the same role vocabulary; roles can be changed without recreating an account, deletion removes the account and sessions but preserves audit history, and self-lockout is refused server-side | `backend/ontology_platform/auth.py`, `frontend/src/pages/permission/PermissionManager.tsx` | `tests/test_api_keys.py`, `tests/test_custom_roles.py` |
| Custom roles are capability subsets with a full lifecycle: metadata and grants are editable, usage counts block unsafe deletion, deleting an unused role cascades its object/tool policies, built-in grants stay immutable, and changes take effect on the next request | `backend/ontology_platform/workflow_permission.py`, `backend/ontology_platform/auth.py`, `backend/ontology_platform/sso.py` | `tests/test_custom_roles.py` |
| An administrator cannot lock themselves out by deleting or disabling their account, reassigning it away from administration, or removing administration from the role they are using | `backend/ontology_platform/auth.py`, `backend/ontology_platform/workflow_permission.py` | `tests/test_api_keys.py`, `tests/test_custom_roles.py` |
| Business wording is data, not prompt glue: operators register aliases per object, preview the resolver against a real sentence, and question routing uses the same vocabulary — including the object named before an instance number | `backend/ontology_platform/glossary.py`, `backend/ontology_platform/vocabulary.py`, `frontend/src/pages/ontology/GlossaryPanel.tsx` | `tests/test_glossary.py` |
| Reusable value types carry enum/pattern/range/length rules, bind only to compatible attributes, freeze with the version, survive derivation and bundles, and generate TypeScript literal unions | `backend/ontology_platform/value_types.py`, `frontend/src/pages/ontology/ValueTypesPanel.tsx`, `backend/ontology_platform/codegen.py` | `tests/test_value_types.py` |
| Business operations are first-class versioned declarations: object, kind, accepted/returned attributes, sandboxed precondition and review policy; they survive derivation and bundles and generate a typed operation contract | `backend/ontology_platform/operation_types.py`, `frontend/src/pages/ontology/OperationTypesPanel.tsx`, `backend/ontology_platform/codegen.py` | `tests/test_operation_types.py` |
| Rules, axioms and workflow guards share one read-only constraint catalog without creating a fourth store | `backend/ontology_platform/constraint_catalog.py`, `frontend/src/pages/ontology/ConstraintsPanel.tsx` | `tests/test_operation_types.py` |
| A metric fixes its object, aggregation, measure, dimensions and sandboxed filter; the formula freezes with the version and survives derivation and bundles, while certification, deprecation and restoration remain available as governance decisions after publication | `backend/ontology_platform/metric_definitions.py`, `frontend/src/pages/ontology/MetricsPanel.tsx`, `backend/ontology_platform/codegen.py` | `tests/test_metric_definitions.py` |
| An agent can run the same modelling loop as the console over MCP: discover and scan sources, draft and adjust objects/attributes/relations, define value types and metrics, review mappings, then publish only after explicit confirmation | `backend/ontology_platform/mcp_server.py`, `backend/ontology_platform/cli.py`, `docs/mcp.md` | `tests/test_mcp_server.py` |
| A business question grounds on an object or certified metric, compiles to visible parameterised SQL with the caller's row filter, returns rows and a chart, and can be saved as a view that re-plans under current permissions | `backend/ontology_platform/analytics.py`, `frontend/src/pages/analytics/Analytics.tsx`, `docs/analytics.md` | `tests/test_analytics.py`, `frontend/src/pages/analytics/Analytics.test.tsx` |
| Cells rendered and read in process, so a blank column fails a unit test and not only a browser sweep | `frontend/src/components/TableColumns.test.tsx` | `tests/test_frontend_type_agreement.py` |
| A column of dashes counts as empty too — the fallback that used to hide a rename | `scripts/ui_smoke.py` | `tests/test_ui_smoke_guards.py` |
| Every such allowance is written down with its reason, and a stale one fails CI | `scripts/ui_smoke.py` | `scripts/check_smoke_allowance.py` |

## Not there yet

The rows above are capabilities that exist **and are checked**. These are the ones an evaluator
comparing this to a mature framework would look for and not find, stated so the comparison is
honest rather than flattering. Every one of them has a reason; none of them is a surprise to this
project.

| Gap | What it costs a third party |
|---|---|
| **The package is not published.** `pip install aletheia-onto` resolves to nothing — that name is not on PyPI, and `aletheia` on PyPI is an unrelated project by another author. The wheel builds and installs (CI does exactly that into a clean virtualenv, and `tests/test_packaging.py` holds it), but "install from a package index" is the first thing an evaluator tries and the one thing this project cannot yet do. The release workflow is in place (`.github/workflows/release.yml`: tag, version check, build, install the built wheel and run the loop, then upload via trusted publishing), so what remains is configuring the PyPI publisher, not writing code. | Adopting it means cloning the repository. There is no version to pin, no `pip install -U` to upgrade with, and no way to depend on it from another project's `requirements.txt`. |
| **The shape of a normalised response is checked, not generated.** `generated.ts` describes the *wire*; for the endpoints the client normalises (`/permissions/policies`, `/tools`, `/data-sources/{id}/tables`) the screen's type is the normalised shape, and generating that type from the normaliser would either lose precision (`id: item.id` infers `unknown` where the declaration says `number`) or read the declaration back in and emit a copy of it. So the **key sets** are generated instead: `scripts/generate_normalised_keys.py` reads `api/normalise.ts`, and a compile-time assertion in `types/index.ts` compares each interface to the generated list — on every `npm run build`. The types themselves are still hand-written. | A field rename on a *normalised* endpoint is caught by three mechanisms rather than one — `normalise.test.ts` for the wire spelling, `test_normaliser_types.py` and the `tsc` assertion for the shape, and the compiler for the rest. |
| **Component tests cover forty-seven tables across nineteen screens, not every screen.** `src/components/TableColumns.test.tsx` renders the mapping queue, the rule list, ontologies, data sources, the permission roles/policies/tools/pending-execution tables, the governance audit/invocation/decision tables, the audit report's five sections, the workflow list with its transitions, the backup list, the tenant list, the ontology detail page's fourteen tabs (including the business glossary, value types, metric definitions, operation types, constraints and axioms), the object type detail attributes table, the knowledge base's documents and entries, the feedback console's feedback and escalation tables, the data source detail page's scanned tables and operation bindings, the modelling extensions page's event types, the semantic screen's explain and consistency tables, the instance drawer's attributes, aggregates, events and value history, the workbench's recent decisions, and the object browser's instance grid, asserting every cell has text -- and every screen that has a table is now read. | A screen added later, or a column added to one, is still found by a browser if somebody runs one. |
| **Ten refusals remain untranslated**, and this row used to say the whole remainder "fires only when the platform itself is misassembled". Reading all twenty-eight showed that was false for most: a user who uploads a `.doc` on a host without LibreOffice, restores a malformed archive, presents a broken SSO assertion or exports an unknown format meets one of these sentences directly. Those are registered now; 165 of 175 single-sentence Chinese refusals carry a code, and the ten left are all misassembly — an empty DDL declaration, an unbound rule sandbox, an uncreated temporal table. | An English console can still show a Chinese sentence for a failure the platform's own assembly produced. |
| **The API's own sentences stay Chinese even in English mode** — in the CLI as well as the console, which fall back to them for a code they do not know. | Deliberate: the payload's shape and vocabulary are the contract a pipeline parses, and translating it would make the same response say different things to different callers. |
