# Grounded analytics and saved views

> Questions resolve to the ontology and a metric before SQL is generated; the plan, the caller's row filter, the rows and the chart are one visible chain.

Back to [English README](../README.md) · [中文](analytics.zh-CN.md)

## The query chain

The console and the `run_analytics_query` MCP tool share one implementation:

```text
question
  -> object + governed metric (or an explicitly marked inference)
  -> business names mapped to scanned source columns
  -> parameterised read-only SQL
  + the role's capability and row-level filter
  -> rows
  -> chart specification
  -> optional bookmark with the query logic
```

No caller-supplied SQL is accepted. Identifiers come from scanned metadata and are quoted by
the source dialect; literals become bound parameters. A filter that calls a function, mentions a
derived attribute with no storage column, or uses a node outside the whitelist is refused —
widening a row filter silently would be a data leak.

## API

| Operation | Path |
|---|---|
| Build a plan without reading data | `POST /ontologies/{id}/analytics/plan` |
| Plan and execute | `POST /ontologies/{id}/analytics/query` |
| List saved views | `GET /ontologies/{id}/analytics/bookmarks` |
| Save a view | `POST /ontologies/{id}/analytics/bookmarks` |
| Re-plan and run a view | `POST /ontologies/{id}/analytics/bookmarks/{viewId}/run` |
| Delete a view | `DELETE /ontologies/{id}/analytics/bookmarks/{viewId}` |

```bash
curl -fsS -X POST http://127.0.0.1:8000/ontologies/1/analytics/query \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"question":"有效合同金额是多少？","metricCode":"ActiveContractAmount","chartType":"bar"}'
```

The response carries `plan.sql`, `plan.parameters`, `plan.permissionFilterExpression`,
`plan.explanation`, `rows`, `rowCount`, `truncated` and `chart`. A question the platform cannot
ground returns `requiresClarification: true`, a reason and suggestions instead of a guessed
number.

## Supported filter expressions

The compiled expression is deliberately smaller than SQL:

- comparisons: `==`, `!=`, `<`, `<=`, `>`, `>=`
- boolean composition: `and`, `or`, `not`
- arithmetic: `+`, `-`, `*`, `/`, `%`
- strings, numbers, booleans and `null`
- business attribute names, mapped to scanned source columns

There are no joins, subqueries, function calls or raw identifiers. A number that needs a join
should be declared as a metric over the object that owns the measure, or materialised through a
controlled aggregate.

## Chart bookmarks

A saved view stores the question, the metric code, the generated plan (including SQL and
parameters) and a chart specification. Running it re-plans under the current role's permissions
instead of replaying a stale SQL string — a policy change must not be bypassed by an old
bookmark.

Only the creator or an administrator may delete a view. Creation and deletion are audited.

## MCP

The same capability is exposed to an agent as `plan_analytics_query`, `run_analytics_query`,
`list_analytics_bookmarks`, `save_analytics_bookmark` and `run_analytics_bookmark`. Start the
server with the role whose object and row permissions should govern the query:

```bash
aletheia --platform-db /absolute/path/platform.sqlite3 mcp \
  --actor claude-code --role analyst
```

## Current boundary

Only SQL adapters that implement `query_rows` can execute a plan. REST and file sources can be
modelled and queried through their existing object APIs, but this analytical path does not
invent a query language for them. The planner also does not infer joins or arbitrary filters
from prose; those must be declared in a metric or expressed through a metric filter.
