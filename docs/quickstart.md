# Quick start

> From install to onboarding your own system, including standard-vocabulary export.

Back to [English README](../README.md) · [中文 README](../README.zh-CN.md)

Requires Python 3.11+ (Node.js 18+ for the frontend). CI runs the full suite on
3.11, 3.12 and 3.13 -- a version that is claimed but never executed breaks in a
user's environment first. Every command below was run in a
clean environment.

## Install as a package

The kernel has **no third-party dependencies** -- it runs the whole loop without a web
server installed.

```bash
# Not published to PyPI yet: install from a checkout.
git clone https://github.com/S0ra-ai/Aletheia-onto.git
pip install ./Aletheia-onto          # kernel: ontology, rules, verdicts, provenance
pip install './Aletheia-onto[all]'   # plus HTTP layer, PostgreSQL/MySQL, document parsing
```

> **Why a checkout.** `pip install aletheia-onto` resolves to nothing — the name is not on
> PyPI, and `aletheia` on PyPI is an unrelated project. Publishing is the one step between
> "a repository you clone" and "a framework you adopt", and it is listed in
> [Not there yet](framework-readiness.md#not-there-yet).

```bash
aletheia demo      # onboard → model → assess, against a built-in sample system
aletheia doctor    # report configuration, installed extras, registered extension points
```

What `aletheia demo` prints (bare kernel, no extras at all):

```json
{
  "platformDb": "~/.aletheia/platform.sqlite3",
  "ontologyId": 1,
  "objectCode": "contract",
  "decision": "approved",
  "next": "aletheia serve  # then open http://127.0.0.1:8000/docs"
}
```

**Start from scaffolding, not from a fork.** `new` generates a project that depends on the
platform -- upgrading is `pip install -U aletheia-onto`, and the generated code needs no
changes:

```bash
aletheia new --list-extensions          # first: which extension points exist, and which to use when
aletheia new mycorp --extension rule-function --domain 合同管理
cd mycorp && pip install -e . && python -m mycorp init
```

The result is a configuration module, skeletons for the extension points you asked for, a
conformance-contract script, and a `.env.example` with no usable defaults in it. Run
`python -m mycorp` rather than `aletheia`: the CLI does not load the extensions you
registered.

Connect a real system:

```bash
aletheia init
aletheia connect postgresql://user:pass@host/db --domain 合同管理
aletheia model 1
aletheia assess 1 contract 1
```

### What your first verdict on your own schema looks like

`model` drafts an ontology from your metadata and infers an industry blueprint, then
`assess` runs immediately -- there is no separate publish step in the way, because a draft
is usable for assessment. Two things about that first output are worth knowing before you
see them, since both look like faults and neither is:

**Some rules will report that they could not be evaluated.** A blueprint contributes rules
written for its own domain, and your schema may not have the associations they reference:

```
rule payment_plan_amount_match -> 表达式引用了此处不可用的名称「payment_plan」。
    常见原因是该规则来自行业蓝图而本对象没有这个关联，或该字段尚未映射到本对象
```

That is fail-closed working as designed ([ADR-0002](adr/0002-rule-engine-fail-closed.md)):
a rule whose precondition cannot be checked must not count as passing, or a renamed column
would silently disable a blocking control. The extension guide's
[§13](extending.md#13-a-consequence-on-csv-and-rest-sources) covers the three ways to deal
with it; the shortest is to review the draft and delete or rescope the rules that do not
apply to you.

**The draft's mappings are `pending`.** You can assess with them, but `aletheia publish` is
gated until someone reviews them, and unreviewed mappings cannot be forced through. That is
the point: a verdict derived from a mapping nobody looked at is a verdict nobody can
account for.

**Sources are not limited to databases.** When production credentials are weeks away, an
extract or an API runs the same pipeline:

```bash
aletheia connect /path/to/extract --type csv --domain 合同管理   # a directory of CSVs
aletheia doctor        # available source types, and which driver the inactive ones need
```

Oracle / SQL Server / 达梦 / 人大金仓 / openGauss ship as declarations with their dialects;
installing the driver makes them appear. Adding a SQL database that is *not* declared does
not require writing an adapter — four lines of declaration, see
[the extension guide](extending.md#10-connecting-a-new-sql-database).

**Generate frontend types from the ontology.** The part a hand-written mirror cannot do:
a relation is typed as the **object** it points at rather than `number`, so nothing stops you
passing a contract id where a party is expected -- the hand-written version allowed exactly
that.

```bash
aletheia codegen 1 --output src/types/ontology.ts
```

It accepts **published** ontologies only: a draft's objects and attributes move while the
mappings are under review, and types generated from it would describe a model nobody agreed
to. The same download is available from a published version's detail page as
**Download TypeScript**, and from the authenticated HTTP API:

```bash
curl -H "Authorization: Bearer $TOKEN" \
  'http://127.0.0.1:8000/ontologies/1/codegen/typescript' \
  --output src/types/ontology.ts
```

The file contains the object interfaces plus an SDK for assessment, explanation and the
instance timeline. `FetchTransport` attaches a bearer token obtained at call time; no
credential or source row is embedded in the file. Draft and retired versions are refused,
and the endpoint only reads declarations even if every source database is offline. Generated
names and field sets are checked for collisions rather than silently merged. The output is
compiled with a real `tsc --strict`, and the compiled client is driven through the actual
ASGI assessment, explanation and timeline responses in the test suite.

## Move a core model between installations

A published version can be exported as a source-bound model bundle from its detail page
(**Export model bundle**) or through the authenticated API:

```bash
curl -H "Authorization: Bearer $TOKEN" \
  'http://127.0.0.1:8000/ontologies/1/bundle' \
  --output contracts.model.json
```

The same transfer is available without a running server for deployment pipelines:

```bash
aletheia bundle-export 1 --output contracts.model.json
aletheia bundle-import contracts.model.json --version 2.0.0 \
  --bind source-1=3 --actor release-pipeline
```

`--bind` maps every exported source key to a scanned data-source id and may be repeated.

The version 2 bundle contains the complete declaration model — objects, attributes,
relations, rules, mappings, axioms, event types, aggregates, cross-source links, workflows,
anchored knowledge and ontology-specific permission policies — with source coordinates as
data-source type, table and column names. It never contains connection strings, credentials,
source rows or instance history.

Select **Import model bundle** on the ontology list, choose the JSON file, and bind every
source in the file to a data source that has already been scanned in this installation.
The console preselects an unambiguous source with the same name. Enter the new version
label (name and domain are editable), then import.

Import always creates a **draft** and is atomic: a missing table, missing column, malformed
rule, duplicate code or ambiguous target leaves no ontology behind. Every mapping returns
to `pending` for review against the target source. A source-type change is reported as a
warning because tables and columns are resolved by name rather than by database id.

Version 1 `core-model` bundles remain importable. The bundle is validated structurally but
is not signed, so authenticate the transfer channel and review the imported draft before
publication. Runtime state — workflow instances, events, temporal observations, decisions,
conversations and source rows — never travels in either format.

**Export to standard vocabulary.** Against GB/T 48000.3—2026's requirement to adopt OWL/RDF,
an ontology exports in forms that external RDF tools can *reason about* rather than merely
read:

```bash
aletheia export 1 --format owl    > ontology.ttl   # owl:Class / rdfs:domain / rdfs:range
aletheia export 1 --format shacl  > shapes.ttl     # SHACL shapes, for a validator
aletheia export 1 --format jsonld > asset.jsonld   # platform vocabulary, more fields
```

The two vocabularies coexist rather than replace each other: `owl`/`shacl` use standard terms
and buy interoperability; `jsonld`/`turtle` use the platform's own terms and keep the fields
standard vocabulary has no word for (source tables, rule expressions, mapping confidence).
The SHACL shapes are **generated from the same declaration rather than written by hand** --
a hand-written copy drifts from the release gate, and the copy that drifts declares
constraints the platform does not enforce.

**Assess as of a past moment.** A compliance audit usually asks about the past:

```bash
aletheia assess 1 contract 1 --as-of 2026-01-31
```

It uses the values that were valid then, and the rules that were in force then. Assessing
against today's values answers a different question.

`aletheia assess` prints the verdict and the rules that failed; use `--verbose` for the
full evidence. Publishing is in the console under 本体 → 发布门禁 (the button is disabled
while any blocker gate fails, and the page lists each one), and `aletheia publish` does the
same from a terminal. Both are subject to the release gate, and **unreviewed
mappings cannot be skipped with `--force`** -- publishing on mappings nobody looked at
would make every verdict derived from them unaccountable.

## Run from source

```bash
git clone git@github.com:S0ra-ai/Aletheia-onto.git && cd Aletheia-onto
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
ONTOLOGY_ADMIN_PASSWORD=change-me-please .venv/bin/python -m uvicorn \
    ontology_platform.api:app --app-dir backend --host 127.0.0.1 --port 8000
```

Then:

- Health check `http://127.0.0.1:8000/health` → `{"status":"ok"}`
- API docs `http://127.0.0.1:8000/docs`

Every endpoint is served both bare and under `/v1` (`/ontologies/1` and
`/v1/ontologies/1`), through the same authorization middleware and the same policy
table. New integrations should pin `/v1`.

The default platform database is SQLite, so **no external database service is
needed**. If `ONTOLOGY_ADMIN_PASSWORD` is unset, a random admin password is generated
and printed to the startup log.

## Log in and ask one question

```bash
TOKEN=$(curl -fsS -X POST http://127.0.0.1:8000/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"change-me-please"}' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["token"])')

curl -fsS -X POST http://127.0.0.1:8000/demo/bootstrap \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d '{}'

curl -fsS -X POST http://127.0.0.1:8000/semantic/natural-language/query \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"question":"整体合规情况如何？","ontologyId":1,"useModel":false}'
```

Actual response from step 3 (no model key configured, so the local heuristic answers):

```json
{
  "answer": "合同 的批量决策一致性为 mixed。已评估 3 条：通过 2、复核 1、阻断 0、错误 0。",
  "intent": "decision_consistency",
  "confidence": 0.82
}
```

Answers are currently rendered in Chinese. Calling a protected endpoint without a
token returns `401`. CI re-runs this exact sequence on every push.

## Issue a service API key

An API key is an independent service credential, not a user session. It inherits the
capabilities of an existing role, can have a fixed lifetime, and can be revoked without
affecting any person or other key. Only its SHA-256 digest is stored; the complete secret
is returned once.

With an administrator session:

```bash
curl -fsS -X POST http://127.0.0.1:8000/auth/api-keys \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"name":"ci-release","roleCode":"ontology_engineer","expiresDays":90}'
```

Store the returned `key` in a secret manager and use it exactly like a session token:

```bash
curl -H "Authorization: Bearer $API_KEY" \
  'http://127.0.0.1:8000/auth/me'
```

`GET /auth/api-keys` lists names, prefixes, roles, expiry and last use without secrets;
`DELETE /auth/api-keys/{id}` revokes one immediately. The permission console provides the
same flow and displays the one-time secret in a copyable dialog. API keys cannot change a
password or perform session logout.

The same administration works without a running server:

```bash
aletheia api-key-create ci-release --role ontology_engineer --expires-days 90
aletheia api-key-list
aletheia api-key-revoke 1
```

The create command prints the complete secret once; subsequent list commands cannot
recover it.

## Create a custom role

A custom role is a named subset of the six route capabilities. It can then be assigned to
people, API keys and SSO groups like any built-in role.

```bash
curl -fsS -X POST http://127.0.0.1:8000/permissions/roles \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"code":"contract_reviewer","name":"Contract reviewer",
       "capabilities":["platform:read","governance:review"]}'
```

Use the returned `id` to replace its capability grants later:

```bash
curl -fsS -X PUT http://127.0.0.1:8000/permissions/roles/$ROLE_ID/capabilities \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"capabilities":["platform:read","platform:write","governance:review"]}'
```

The change applies to existing sessions and API keys on their next request; credentials do
not need to be reissued. Built-in roles reject this update. The permission console's **Roles**
tab shows each role's capabilities and edits custom roles.

Name, description and grants can be replaced atomically:

```bash
curl -fsS -X PUT http://127.0.0.1:8000/permissions/roles/$ROLE_ID \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"name":"Contract auditor","description":"Read and review contracts",
       "capabilities":["platform:read","governance:review"]}'
```

Deletion is refused while a user, active API key or SSO mapping still references the role:

```bash
curl -fsS -X DELETE http://127.0.0.1:8000/permissions/roles/$ROLE_ID \
  -H "Authorization: Bearer $TOKEN"
```

Deleting an unused role also removes its object policies and tool authorizations in the same
transaction. The response reports both counts. Built-in roles cannot be deleted.

## Manage user accounts

The permission console's **User accounts** tab lists usernames, display names, roles, status,
creation time and last sign-in. Administrators can create local accounts, enable or disable
them, and reset a password. Disabling or resetting a password revokes that account's existing
sessions immediately.

The same operations are available through the authenticated API:

```bash
curl -fsS -X POST http://127.0.0.1:8000/auth/users \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"username":"contract-analyst","password":"Change-me-2026!","roleCode":"analyst","displayName":"合同分析员"}'

curl -fsS -X POST http://127.0.0.1:8000/auth/users/contract-analyst/reset-password \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"newPassword":"Different-pass-2026!"}'
```

The server refuses to disable the account currently making the request. This is enforced on
the API, not only hidden in the console.

Assign a different role to an existing account without recreating it:

```bash
curl -fsS -X PATCH http://127.0.0.1:8000/auth/users/contract-analyst/role \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"roleCode":"contract_reviewer"}'
```

The bearer token already held by that account is authorized by the new role on its next
request. The server refuses a change that would remove `platform:admin` from the account
making the request.

Delete an account and all of its sessions:

```bash
curl -fsS -X DELETE http://127.0.0.1:8000/auth/users/contract-analyst \
  -H "Authorization: Bearer $TOKEN"
```

The response reports how many sessions were removed. Audit and business history retain the
username as evidence rather than referencing the deleted account. An account cannot delete
itself, and a service API key cannot perform this session-only action.

## Teach the model the words your colleagues use

The ontology detail page's **Business glossary** tab registers how people actually refer to
each object: colloquial names, abbreviations, former department terms, English names, pinyin
and common misspellings. A term is scoped to the object behind it, so deriving a new version
does not lose it, and a published version can be corrected without being reopened.

```bash
curl -fsS -X POST http://127.0.0.1:8000/ontologies/1/glossary \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"objectCode":"contract","term":"契约","kind":"synonym","weight":200}'
```

Preview the resolver with a sentence a colleague would really ask:

```bash
curl -fsS -G http://127.0.0.1:8000/ontologies/1/glossary/preview \
  -H "Authorization: Bearer $TOKEN" --data-urlencode 'q=这份契约什么时候到期？'
```

The answer names the object and whether the match came from the code, the canonical name, a
registered term or the source table. A phrase that matches nothing is reported as unmatched —
the preview never presents the default object as a hit. The same resolver runs the question
answering path, including recognising an alias before an instance number (`契约 #12`).

Terms are deliberately operational vocabulary, not model structure: they do not affect
verdicts, publication or a bundle. The table is audited and requires `platform:write` to change.

## Declare a reusable value type

Value types hold the business rule behind a field once: an enum of allowed states, a
pattern for a mobile number, a numeric range for a percentage. Attributes reference the
type instead of repeating a comment that drifts.

```bash
curl -fsS -X POST http://127.0.0.1:8000/ontologies/1/value-types \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"code":"ContractStatus","name":"Contract status","baseType":"string",
       "enumValues":["draft","active","closed"],"description":"Contract lifecycle"}'
```

Bind it to an attribute of a compatible storage type through the normal model editor or API:

```bash
curl -fsS -X PUT http://127.0.0.1:8000/ontologies/1/attributes/12 \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"code":"status","name":"Status","objectId":3,"sourceColumnId":42,
       "dataType":"text","valueTypeCode":"ContractStatus"}'
```

Value types are declarations: they are editable only on a draft/reviewing version, freeze on
publication, are copied by derivation and travel in a full-model bundle. Deleting or archiving
one that an attribute still uses is refused. Published TypeScript generation emits an enum as
a literal union and records pattern/range/length constraints in the field comment.

## Declare a metric definition

A metric records the one agreed way to compute a number: which object, aggregation, measure,
dimensions and row filter. The filter runs in the same sandbox as business rules, so it cannot
read another table or invoke an unapproved function.

```bash
curl -fsS -X POST http://127.0.0.1:8000/ontologies/1/metrics \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"code":"ActiveContractAmount","name":"Active contract amount",
       "objectCode":"contract","aggregation":"sum","measureAttributeCode":"amount",
       "dimensions":["status"],"filterExpression":"status == '\''active'\''"}'
```

The formula is frozen with the version and carried by derivation and full-model bundles.
Certification is separate governance: a reviewer may certify, deprecate or restore a metric on
a published version without changing its formula. Editing a certified formula returns it to
draft; deriving a version copies the definition as draft. Published TypeScript generation
exports `MetricCode`, `MetricDefinition` and the `METRICS` map.

## Declare a business operation

An operation is a versioned declaration of what the business may do to an object: its kind,
accepted and returned attributes, a sandboxed precondition and its review policy.

```bash
curl -fsS -X POST http://127.0.0.1:8000/ontologies/1/operation-types   -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json'   -d '{"code":"SubmitContract","name":"Submit for approval","objectCode":"contract",
       "operationType":"action","inputAttributes":["amount"],
       "preconditionExpression":"amount > 0","requiresReview":true,
       "reviewRole":"business_expert"}'
```

The operation freezes with the version, survives derivation and bundles, and appears in generated
TypeScript as `OperationCode`/`OperationDefinition`. The **Constraints** tab unifies business
rules, axioms and workflow guards; it is a view over those stores, not a fourth one.

## Let an agent model through MCP

Start the stdio MCP server against the same platform database:

```bash
aletheia --platform-db /absolute/path/platform.sqlite3 mcp --actor claude-code --role analyst
```

The agent can then list and scan data sources, generate a draft ontology, read the model
catalog, add or adjust objects/attributes/relations, declare value types and metrics, inspect
mapping evidence and review it. Publication requires `confirm: true`; bulk review requires
explicit mapping ids or `confirmAll: true`. See [MCP modelling](mcp.md) for the client
configuration and the full loop.

## Ask a grounded question

The analytics endpoint resolves a question to a declared metric (or an explicitly marked
inference), shows the plan and executes read-only SQL with the caller's row filter:

```bash
curl -fsS -X POST http://127.0.0.1:8000/ontologies/1/analytics/query \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"question":"有效合同金额是多少？","metricCode":"ActiveContractAmount","chartType":"bar"}'
```

The response includes the SQL, bound parameters, permission filter, rows and chart spec. Save
the complete query logic as a view, then run it again; it re-plans under the current role's
permissions. See [Grounded analytics](analytics.md) for the filter whitelist and boundaries.

## Frontend (optional)

```bash
cd frontend && npm install && npm run dev
```

## Edit an ontology draft

Open an ontology under **Ontology modelling**, then use **Add**, **Edit** or **Delete**
on its objects, attributes and relations tabs. Editing requires `platform:write` and a
draft version. Choose source tables from scanned metadata, and attribute columns from
the owning object's table. Attribute codes may differ from source columns and are
available to rules.

Codes and attribute ownership stay fixed after creation. Rebinding an object with
attributes or a custom resolver is refused. Derived attributes retain their expression
API at `/ontologies/{id}/objects/{code}/derived-attributes`. Editing an object or
attribute resets its mappings to pending, clears the reviewer and requires another
review before publication. Deletion returns `409` with the dependencies that must be
resolved first. It never cascades through other declarations or changes source data.

Authenticated HTTP clients can use the same API:

| Operation | Path |
|---|---|
| Available source tables, columns and declaration types | `GET /ontologies/{id}/model-catalog` |
| Create an object, attribute or relation | `POST /ontologies/{id}/{collection}` |
| Replace a declaration | `PUT /ontologies/{id}/{collection}/{elementId}` |
| Delete a declaration | `DELETE /ontologies/{id}/{collection}/{elementId}` |

Use `objects`, `attributes` or `relations` for `{collection}`.

For example, create an object with a table id from the source catalog:

```json
{"code": "enterprise_customer", "name": "Enterprise customer", "sourceTableId": 1, "description": "Customer account"}
```

Derive a new draft before changing a published version. Reviewing and deprecated
versions also reject edits.

## Review mappings before publication

On an editable version's detail page, select **Review this version’s mappings** to open
`/mapping?ontology={id}&status=pending` (add `/admin` in production). The shortcut requires
`governance:review`. Expand a row to read its source, target, evidence and prior review notes.
Review one pending row, or select pending rows on the current page and choose **Review N selected**.
Choose confirmed or rejected and optionally enter a note before submitting.

Changing the page, ontology or status filter clears the selection. A failed review keeps
the decision and note; refresh after a conflict to load the current queue and choose again.
Published and retired versions remain viewable but reject review writes. The **Confirm all pending**
and **Reject all pending** actions explicitly include every page, regardless of the status filter.

HTTP clients can send the same selected review:

```bash
curl -X POST -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"status":"confirmed","mappingIds":[1,2],"note":"Checked against source schema"}' \
  'http://127.0.0.1:8000/ontologies/1/mappings/review'
```

Use 1–200 unique positive IDs of pending mappings in this ontology. The service rejects
the entire selection with `409` if any ID is missing, foreign or already reviewed; no rows
or audit records are partially written. An empty selection is invalid. Omitting `mappingIds`
retains the existing all-pending operation. The result includes `reviewedCount`; the audit
records the authenticated reviewer, note and scope.

## Continue modelling from a published version

Open a published version and select **Derive a new version**. Enter a new version label,
then select **Create draft and compare**. This requires `governance:publish`, granted by
default to administrators and ontology engineers. Labels contain 1 to 50 characters and
need not follow semantic versioning. Surrounding spaces are removed, control characters
are refused, and the label must be unique for the ontology name. A failed request preserves
the input so it can be corrected and retried.

The draft retains declarations, rules, workflows, anchored knowledge and ontology-specific
permissions. Mappings return to pending. Instance workflow state, events, decisions and
conversations stay with the source version; data source bindings keep reading live data.
After creation, the console opens `/ontology/{newId}?tab=compare&base={sourceId}`.
Inspect the declarations, edit the draft's objects, attributes or relations, complete the
mapping review, then publish through the release gates.

Applications can use the same endpoint:

```bash
curl -X POST -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"version":"0.2.0"}' 'http://127.0.0.1:8000/ontologies/1/derive'
```

The result includes the new `id`, `sourceOntologyId`, `mappingCount` and per-category
`copiedCounts`. The audit actor comes from the authenticated identity.

## Review version changes before publication

On the ontology detail page, open **Version comparison** and choose a baseline version.
Changes run from the baseline to the current version. Expand a row for field values before
and after the change. Switch to **Review status** to inspect mappings reset to pending
without treating that reset as a changed model. The chosen baseline is kept in the URL:
`/ontology/2?tab=compare&base=1` (under `/admin` in production).

The same read-only, authenticated API is available to applications:

```bash
curl -H "Authorization: Bearer $TOKEN" \
  'http://127.0.0.1:8000/ontologies/2/compare?baseOntologyId=1&limit=20&offset=0'
```

Add `reviews=true` for review changes. `items` contains `kind`, `identity`, `change`,
`fields`, `before` and `after`; `summary` reports the full counts in both scopes, and
`pagination` describes the selected page. Declaration IDs and review notes are ignored.
Only administrators receive ontology-specific permission-policy differences; shared global
policies and runtime history are excluded. Comparison reads the platform database, so it
works while a source system is offline. It does not compare source instance values.
