# Ontology modelling over MCP

> Let an agent scan a database, draft and adjust an ontology, define metrics, review mappings and ask for publication -- through the same governed services as the console.

Back to [English README](../README.md) · [中文](mcp.zh-CN.md)

## Start the server

The server uses the stdio transport: JSON-RPC 2.0, one message per line, protocol version
`2024-11-05`. It writes diagnostics to stderr and nothing but protocol frames to stdout.

```bash
aletheia --platform-db /absolute/path/platform.sqlite3 mcp --actor claude-code
```

The same server can be launched without the CLI wrapper:

```bash
python -m ontology_platform.mcp_server \
  --platform-db /absolute/path/platform.sqlite3 --actor claude-code
```

Register it in an MCP client with absolute paths:

```json
{
  "mcpServers": {
    "aletheia": {
      "command": "/absolute/path/.venv/bin/aletheia",
      "args": [
        "--platform-db", "/absolute/path/platform.sqlite3",
        "mcp", "--actor", "claude-code", "--role", "analyst"
      ]
    }
  }
}
```

## The modelling loop

| Step | Tool | What it does |
|---|---|---|
| 1 | `list_data_sources` | Lists registered sources with credentials redacted |
| 2 | `scan_data_source` | Refreshes tables, columns, keys and profiles |
| 3 | `generate_ontology_draft` | Infers a draft ontology from the scanned metadata |
| 4 | `get_ontology` / `model_catalog` | Reads the inferred model and the source fields available for binding |
| 5 | `save_model_element` / `delete_model_element` | Adjusts objects, attributes and relations with dependency checks and audit |
| 6 | `create_value_type` / `create_metric` | Declares reusable semantic types and governed metric formulas |
| 7 | `list_semantic_mappings` / `review_semantic_mapping` | Reads evidence and records review decisions |
| 8 | `publish_ontology` | Publishes only with `confirm: true` and only after the release gates pass |

The remaining tools cover the same delivery surface: `certify_metric`, `deprecate_metric`,
`restore_metric`, `validate_rule_expression`, `export_ontology_bundle`,
`import_ontology_bundle`, `generate_typescript`, and the analytics tools
`plan_analytics_query`, `run_analytics_query`, `list_analytics_bookmarks`,
`save_analytics_bookmark` and `run_analytics_bookmark`. The analytics tools use the role passed
with `--role` for object and row-level data permissions.

The MCP surface additionally exposes `auto_match_object_mappings`, which creates pending
mappings for one object only where a source column name matches the attribute code or the
attribute is already bound to that column. It also exposes `list_operation_types`, `create_operation_type`,
`update_operation_type`, `delete_operation_type` and `list_constraints`. Two newer tools connect
declarations to execution: `list_operation_bindings` shows whether an operation has an exact
`object.operation` source-API match, and `preflight_operation` evaluates inputs and the sandboxed
precondition, reporting binding gaps and review requirements without sending an HTTP request or
writing to a database. The catalog contains 36 tools; `tools/list` is authoritative.

## Tool catalog

**Discover and model**

| Tool | What it does |
|---|---|
| `list_data_sources` | List registered sources with credentials redacted |
| `scan_data_source` | Refresh tables, columns, keys and profiles |
| `generate_ontology_draft` | Infer a draft from an already scanned source |
| `list_ontologies` | List versions with object counts and status |
| `get_ontology` | Read objects, attributes, relations, mappings, rules, value types and metrics |
| `model_catalog` | List scanned tables and columns a declaration may bind to |
| `save_model_element` | Create or update a draft object, attribute or relation |
| `delete_model_element` | Delete an unreferenced declaration from a draft |
| `auto_match_object_mappings` | Create pending mappings for identical names or an existing column binding |

**Types, metrics and operations**

| Tool | What it does |
|---|---|
| `list_value_types` | List reusable semantic value types |
| `create_value_type` | Declare an enum, pattern, range or length type |
| `list_metrics` | List governed metric definitions |
| `create_metric` | Declare a metric formula with a sandboxed filter |
| `certify_metric` | Certify a metric with an optional note |
| `deprecate_metric` | Deprecate a metric without deleting its history |
| `restore_metric` | Return a deprecated metric to draft |
| `list_operation_types` | List declared business operations |
| `create_operation_type` | Declare an operation with attributes, precondition and review policy |
| `update_operation_type` | Update a draft operation |
| `delete_operation_type` | Delete a draft operation |
| `list_operation_bindings` | Distinguish an exact `object.operation` API match from a code-only candidate |
| `preflight_operation` | Evaluate inputs and the sandboxed precondition without executing the API |
| `list_constraints` | List rules, axioms and workflow guards in one catalog |

**Review and deliver**

| Tool | What it does |
|---|---|
| `list_semantic_mappings` | Read the source/column/value mapping review queue |
| `review_semantic_mapping` | Review one mapping after inspecting evidence |
| `review_semantic_mappings` | Review explicit IDs, or all pending only with `confirmAll: true` |
| `validate_rule_expression` | Check syntax and referenced names without saving |
| `export_ontology_bundle` | Export a published ontology as a portable bundle |
| `import_ontology_bundle` | Import a bundle as a new draft and bind sources by key |
| `generate_typescript` | Generate the TypeScript model and SDK |
| `publish_ontology` | Publish only with `confirm: true` and passing gates |

**Grounded analytics**

| Tool | What it does |
|---|---|
| `plan_analytics_query` | Turn a question into a visible permission-aware plan and SQL |
| `run_analytics_query` | Execute a read-only plan and return rows plus a chart spec |
| `list_analytics_bookmarks` | List saved views and their query plans |
| `save_analytics_bookmark` | Save a grounded question, plan and chart |
| `run_analytics_bookmark` | Re-plan and execute under the current role |

## Examples an agent can follow

```text
List my data sources, scan the contract database, then generate a draft ontology.
Inspect the inferred objects. Rename the object `t_contract` to `Contract` only if its
source table really represents a contract. Add a numeric metric named
ActiveContractAmount over the contract amount, filtered to active contracts. Show me the
pending mappings and their evidence before reviewing anything.
```

Every write uses the launch actor in the audit trail. The tool that reviews all pending
mappings refuses unless `confirmAll: true` is supplied; otherwise it requires explicit
`mappingIds`. The publication tool refuses unless `confirm: true` is supplied.

## Trust boundary

This server is a local operator tool, not a remote multi-user endpoint. It opens the platform
database directly and therefore has the same authority as the operator who starts it. It does
not accept credentials from the agent, does not expose connection-string passwords, and does
not implement a second permission model. If an agent should have narrower authority, point it
at a platform database the operator has already scoped, or expose the HTTP API through a
separately authenticated integration instead.

## Diagnostics

`tools/list` is the authoritative discovery surface; a client should not hard-code the catalog.
Tool failures are returned as `isError: true` with the platform's own actionable sentence, so
an agent can correct the request instead of guessing. Invalid JSON receives JSON-RPC error
`-32700`; an unknown method receives `-32601`; unknown tools and malformed arguments receive
`-32602`.
