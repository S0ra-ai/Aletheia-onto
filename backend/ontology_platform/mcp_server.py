"""A local MCP server for modelling through an agent conversation.

The console is good for deliberate editing. An agent is better at the exploratory loop:
scan a database, draft an ontology, inspect what was inferred, adjust a few declarations,
define a metric, then ask a human to review and publish. This module exposes that loop over
the Model Context Protocol without creating a second modelling implementation: each tool calls
the same service functions the HTTP API and CLI use.

## Transport and trust boundary

This is the stdio transport: one JSON-RPC message per line on stdin/stdout. Nothing is ever
printed to stdout except protocol responses; diagnostics go to stderr, because a stray log line
on stdout is an unparseable protocol frame.

The server runs against a local platform database and therefore has the same authority as the
operator who starts it. It does not invent credentials. The actor is fixed at launch, and the
one destructive governance action -- publishing -- additionally requires ``confirm: true`` in
the tool arguments. Reading a bundle is safe; importing one creates a new draft and all
mappings return to review, exactly as the HTTP import does.

## Tools are the product's own workflow

`list_data_sources` -> `scan_data_source` -> `generate_ontology_draft` -> `model_catalog`
-> `save_model_element` -> `review_semantic_mapping` -> `publish_ontology` is the same
path the console follows. Exposing it as tools is what lets an agent perform quick modelling
without a human transcribing every field into a form.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Callable

from .analytics import (
    create_bookmark,
    execute_query,
    list_bookmarks,
    plan_query,
    run_bookmark,
)
from .codegen import generate_typescript
from .constraint_catalog import list_constraints
from .context import PlatformDb
from .database import connect
from .governance import (
    bulk_review_semantic_mappings,
    list_semantic_mappings,
    publish_ontology,
    review_semantic_mapping,
)
from .metadata import list_data_sources, scan_data_source
from .metric_definitions import (
    certify_metric,
    create_metric,
    deprecate_metric,
    list_metrics,
    restore_metric,
)
from .model_editor import (
    auto_match_object_mappings,
    delete_model_element,
    model_catalog,
    save_model_element,
)
from .ontology import generate_ontology_draft, list_ontologies, summarize_ontology
from .ontology_bundle import export_ontology_bundle, import_ontology_bundle
from .operation_execution import list_operation_bindings, preflight_operation
from .operation_types import (
    create_operation,
    delete_operation,
    list_operations,
    update_operation,
)
from .rule_sandbox import validate_rule_expression
from .value_types import create_value_type, list_value_types

__all__ = ["MCP_PROTOCOL_VERSION", "MCPServer", "serve"]

MCP_PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "aletheia-ontology"
SERVER_VERSION = "0.1.0"


class JSONRPCError(Exception):
    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


class MCPToolError(Exception):
    """A tool ran and refused; the agent should read the sentence and adjust."""


def _schema(properties: dict[str, Any], required: tuple[str, ...] = ()) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(required),
        "additionalProperties": False,
    }


def _str(description: str, *, enum: tuple[str, ...] | None = None) -> dict[str, Any]:
    result: dict[str, Any] = {"type": "string", "description": description}
    if enum:
        result["enum"] = list(enum)
    return result


def _int(description: str, *, minimum: int = 1) -> dict[str, Any]:
    return {"type": "integer", "description": description, "minimum": minimum}


def _bool(description: str) -> dict[str, Any]:
    return {"type": "boolean", "description": description}


def _obj(description: str) -> dict[str, Any]:
    return {"type": "object", "description": description, "additionalProperties": True}


def _array(description: str, items: dict[str, Any]) -> dict[str, Any]:
    return {"type": "array", "description": description, "items": items}


def _analytics_query_schema(*, include_chart: bool = False) -> dict[str, Any]:
    properties: dict[str, Any] = {
        "ontologyId": _int("Ontology id."),
        "question": _str("Business question in natural language."),
        "metricCode": _str("Use this governed metric; omitted lets the server choose."),
        "objectCode": _str("Object to query; omitted lets the server resolve it."),
        "aggregation": _str("Optional aggregation override."),
        "measureAttributeCode": _str("Optional measure attribute override."),
        "dimensions": _array("Optional grouping attribute codes.", {"type": "string"}),
        "limit": _int("Maximum result rows.", minimum=1),
    }
    if include_chart:
        properties["chartType"] = _str("kpi, bar, line or table.")
    return _schema(properties, ("ontologyId", "question"))


def _operation_schema(*, update: bool = False) -> dict[str, Any]:
    properties: dict[str, Any] = {
        "ontologyId": _int("Ontology id."),
        "name": _str("Business operation name."),
        "objectCode": _str("Object the operation acts on."),
        "operationType": _str(
            "Operation kind.",
            enum=("create", "update", "delete", "transition", "query", "action"),
        ),
        "description": _str("What the operation means."),
        "inputAttributes": _array("Accepted attribute codes.", {"type": "string"}),
        "outputAttributes": _array("Returned attribute codes.", {"type": "string"}),
        "preconditionExpression": _str("Sandboxed precondition."),
        "requiresReview": _bool("Whether the operation needs human review."),
        "reviewRole": _str("Role that reviews the operation."),
        "enabled": _bool("Whether the declared operation is enabled."),
    }
    required: tuple[str, ...] = ("ontologyId", "name", "objectCode", "operationType")
    if update:
        properties["operationId"] = _int("Operation id.")
        required = ("ontologyId", "operationId", "name", "objectCode", "operationType")
    else:
        properties["code"] = _str("Stable operation code.")
        required = ("ontologyId", "code", "name", "objectCode", "operationType")
    return _schema(properties, required)


TOOLS: tuple[dict[str, Any], ...] = (
    {
        "name": "list_data_sources",
        "description": "List registered data sources with credentials redacted.",
        "inputSchema": _schema(
            {
                "limit": _int("Maximum rows to return; omitted means all."),
                "offset": _int("Rows to skip.", minimum=0),
            }
        ),
    },
    {
        "name": "scan_data_source",
        "description": "Refresh scanned tables, columns, keys and profiles for one source.",
        "inputSchema": _schema({"dataSourceId": _int("Data source id.")}, ("dataSourceId",)),
    },
    {
        "name": "generate_ontology_draft",
        "description": "Infer a draft ontology from an already scanned data source.",
        "inputSchema": _schema(
            {
                "dataSourceId": _int("Data source id."),
                "name": _str("Ontology name; omitted uses the source domain."),
                "domain": _str("Business domain."),
                "blueprintId": _str("Industry blueprint id, when one should be pinned."),
            },
            ("dataSourceId",),
        ),
    },
    {
        "name": "list_ontologies",
        "description": "List ontology versions with object counts and status.",
        "inputSchema": _schema(
            {
                "limit": _int("Maximum rows to return; omitted means all."),
                "offset": _int("Rows to skip.", minimum=0),
            }
        ),
    },
    {
        "name": "get_ontology",
        "description": "Read one ontology with objects, attributes, relations, mappings, rules, value types and metrics.",
        "inputSchema": _schema({"ontologyId": _int("Ontology id.")}, ("ontologyId",)),
    },
    {
        "name": "model_catalog",
        "description": "List scanned tables and columns that a draft declaration may bind to.",
        "inputSchema": _schema({"ontologyId": _int("Ontology id.")}, ("ontologyId",)),
    },
    {
        "name": "auto_match_object_mappings",
        "description": (
            "Create pending column-to-attribute mappings for one object where the source "
            "column name and attribute code are identical, or the attribute is already bound "
            "to that column. Every created mapping still requires review."
        ),
        "inputSchema": _schema(
            {"ontologyId": _int("Ontology id."), "objectCode": _str("Business object code.")},
            ("ontologyId", "objectCode"),
        ),
    },
    {
        "name": "save_model_element",
        "description": "Create or update a draft object, attribute or relation through the governed model editor.",
        "inputSchema": _schema(
            {
                "ontologyId": _int("Ontology id."),
                "kind": _str("Declaration kind.", enum=("objects", "attributes", "relations")),
                "values": _obj("Fields accepted by the model editor for this kind."),
                "elementId": _int("Existing element id; omit to create."),
            },
            ("ontologyId", "kind", "values"),
        ),
    },
    {
        "name": "delete_model_element",
        "description": "Delete an unreferenced declaration from a draft.",
        "inputSchema": _schema(
            {
                "ontologyId": _int("Ontology id."),
                "kind": _str("Declaration kind.", enum=("objects", "attributes", "relations")),
                "elementId": _int("Element id."),
            },
            ("ontologyId", "kind", "elementId"),
        ),
    },
    {
        "name": "list_value_types",
        "description": "List reusable semantic value types for one ontology.",
        "inputSchema": _schema({"ontologyId": _int("Ontology id.")}, ("ontologyId",)),
    },
    {
        "name": "create_value_type",
        "description": "Declare a reusable enum, pattern, range or length value type on a draft.",
        "inputSchema": _schema(
            {
                "ontologyId": _int("Ontology id."),
                "code": _str("Stable value-type code."),
                "name": _str("Business name."),
                "baseType": _str(
                    "Storage base type.",
                    enum=("string", "text", "integer", "number", "boolean", "date", "datetime"),
                ),
                "description": _str("What the type means."),
                "exampleValue": _str("Example value."),
                "enumValues": _array("Closed string values.", {"type": "string"}),
                "pattern": _str("Full-string regular expression."),
                "minValue": {"type": "number", "description": "Numeric minimum."},
                "maxValue": {"type": "number", "description": "Numeric maximum."},
                "minLength": _int("Minimum text length.", minimum=0),
                "maxLength": _int("Maximum text length.", minimum=0),
            },
            ("ontologyId", "code", "name", "baseType"),
        ),
    },
    {
        "name": "list_metrics",
        "description": "List governed metric definitions for one ontology.",
        "inputSchema": _schema(
            {
                "ontologyId": _int("Ontology id."),
                "objectCode": _str("Only metrics for this object."),
                "status": _str("Only this certification status.", enum=("draft", "certified", "deprecated")),
            },
            ("ontologyId",),
        ),
    },
    {
        "name": "create_metric",
        "description": "Declare one metric formula on a draft; its filter runs in the rule sandbox.",
        "inputSchema": _schema(
            {
                "ontologyId": _int("Ontology id."),
                "code": _str("Stable metric code."),
                "name": _str("Business name."),
                "objectCode": _str("Object the metric is about."),
                "aggregation": _str("Aggregation.", enum=("count", "count_distinct", "sum", "avg", "min", "max")),
                "measureAttributeCode": _str("Measure attribute; omit for count."),
                "dimensions": _array("Grouping attribute codes.", {"type": "string"}),
                "filterExpression": _str("Sandboxed row filter."),
                "description": _str("What business question this number answers."),
            },
            ("ontologyId", "code", "name", "objectCode", "aggregation"),
        ),
    },
    {
        "name": "certify_metric",
        "description": "Certify a draft metric with an optional review note.",
        "inputSchema": _schema(
            {
                "ontologyId": _int("Ontology id."),
                "metricId": _int("Metric id."),
                "note": _str("Review basis."),
            },
            ("ontologyId", "metricId"),
        ),
    },
    {
        "name": "deprecate_metric",
        "description": "Deprecate a metric without deleting its history.",
        "inputSchema": _schema(
            {
                "ontologyId": _int("Ontology id."),
                "metricId": _int("Metric id."),
                "note": _str("Reason for deprecation."),
            },
            ("ontologyId", "metricId"),
        ),
    },
    {
        "name": "restore_metric",
        "description": "Restore a deprecated metric to draft for re-certification.",
        "inputSchema": _schema(
            {
                "ontologyId": _int("Ontology id."),
                "metricId": _int("Metric id."),
                "note": _str("Reason for restoration."),
            },
            ("ontologyId", "metricId"),
        ),
    },
    {
        "name": "list_semantic_mappings",
        "description": "List the review queue: source-to-object, column-to-attribute and value mappings.",
        "inputSchema": _schema(
            {
                "ontologyId": _int("Ontology id."),
                "status": _str("pending, confirmed or rejected."),
                "limit": _int("Maximum rows to return; omitted means all."),
                "offset": _int("Rows to skip.", minimum=0),
            },
            ("ontologyId",),
        ),
    },
    {
        "name": "review_semantic_mapping",
        "description": "Review one mapping after inspecting its evidence.",
        "inputSchema": _schema(
            {
                "mappingId": _int("Mapping id."),
                "status": _str("Decision.", enum=("confirmed", "rejected")),
                "note": _str("Review note."),
            },
            ("mappingId", "status"),
        ),
    },
    {
        "name": "review_semantic_mappings",
        "description": "Review an explicit set of pending mappings, or all pending only when confirmAll is true.",
        "inputSchema": _schema(
            {
                "ontologyId": _int("Ontology id."),
                "status": _str("Decision.", enum=("confirmed", "rejected")),
                "mappingIds": _array("Pending mapping ids.", {"type": "integer"}),
                "confirmAll": _bool("Explicitly review every pending mapping in the ontology."),
                "note": _str("Review note."),
            },
            ("ontologyId", "status"),
        ),
    },
    {
        "name": "validate_rule_expression",
        "description": "Check rule syntax and referenced names without saving anything.",
        "inputSchema": _schema(
            {
                "expression": _str("Rule expression."),
                "availableNames": _array("Attribute names visible to the expression.", {"type": "string"}),
            },
            ("expression",),
        ),
    },
    {
        "name": "export_ontology_bundle",
        "description": "Export a published ontology as a portable full-model bundle.",
        "inputSchema": _schema({"ontologyId": _int("Ontology id.")}, ("ontologyId",)),
    },
    {
        "name": "import_ontology_bundle",
        "description": "Import a bundle as a new draft and bind its sources by key.",
        "inputSchema": _schema(
            {
                "bundle": _obj("Bundle returned by export_ontology_bundle."),
                "version": _str("New draft version label."),
                "sourceBindings": _obj("Mapping of source key to target data-source id."),
                "name": _str("Override ontology name."),
                "domain": _str("Override business domain."),
            },
            ("bundle", "version"),
        ),
    },
    {
        "name": "list_operation_types",
        "description": "List declared business operations, their accepted/returned attributes and preconditions.",
        "inputSchema": _schema({"ontologyId": _int("Ontology id.")}, ("ontologyId",)),
    },
    {
        "name": "create_operation_type",
        "description": "Declare a business operation on a draft, with attributes, a sandboxed precondition and review policy.",
        "inputSchema": _operation_schema(),
    },
    {
        "name": "update_operation_type",
        "description": "Update a business operation declaration on a draft.",
        "inputSchema": _operation_schema(update=True),
    },
    {
        "name": "delete_operation_type",
        "description": "Delete a draft business operation declaration.",
        "inputSchema": _schema(
            {"ontologyId": _int("Ontology id."), "operationId": _int("Operation id.")},
            ("ontologyId", "operationId"),
        ),
    },
    {
        "name": "list_constraints",
        "description": "List rule, axiom and workflow-guard constraints for one ontology.",
        "inputSchema": _schema({"ontologyId": _int("Ontology id.")}, ("ontologyId",)),
    },
    {
        "name": "list_operation_bindings",
        "description": (
            "List declared operations beside the source API that would execute each one, "
            "distinguishing an exact object.operation binding from a code-only candidate."
        ),
        "inputSchema": _schema({"ontologyId": _int("Ontology id.")}, ("ontologyId",)),
    },
    {
        "name": "preflight_operation",
        "description": (
            "Evaluate an operation's inputs and sandboxed precondition without sending its "
            "HTTP request or database write; returns binding status and every gap."
        ),
        "inputSchema": _schema(
            {
                "ontologyId": _int("Ontology id."),
                "operationId": _int("Operation id."),
                "values": _obj("Input attribute values keyed by attribute code."),
                "instanceId": _str("Optional instance whose current values seed the context."),
            },
            ("ontologyId", "operationId"),
        ),
    },
    {
        "name": "generate_typescript",
        "description": "Generate the TypeScript model and SDK for a published ontology.",
        "inputSchema": _schema({"ontologyId": _int("Ontology id.")}, ("ontologyId",)),
    },
    {
        "name": "plan_analytics_query",
        "description": (
            "Turn a business question into a visible, permission-aware query plan and SQL without executing it."
        ),
        "inputSchema": _analytics_query_schema(),
    },
    {
        "name": "run_analytics_query",
        "description": "Plan and execute a read-only analytical query, returning rows and a chart spec.",
        "inputSchema": _analytics_query_schema(include_chart=True),
    },
    {
        "name": "list_analytics_bookmarks",
        "description": "List saved analytical views and their stored query plans.",
        "inputSchema": _schema({"ontologyId": _int("Ontology id.")}, ("ontologyId",)),
    },
    {
        "name": "save_analytics_bookmark",
        "description": "Save a grounded question, SQL plan and chart as a reusable bookmark.",
        "inputSchema": _schema(
            {
                "ontologyId": _int("Ontology id."),
                "name": _str("Bookmark name."),
                "question": _str("Business question."),
                "metricCode": _str("Metric to use; omitted infers one."),
                "chartType": _str("kpi, bar, line or table."),
                "limit": _int("Row limit.", minimum=1),
            },
            ("ontologyId", "name"),
        ),
    },
    {
        "name": "run_analytics_bookmark",
        "description": "Re-plan and execute a saved analytical view with the current role's permissions.",
        "inputSchema": _schema(
            {"ontologyId": _int("Ontology id."), "bookmarkId": _int("Bookmark id.")},
            ("ontologyId", "bookmarkId"),
        ),
    },
    {
        "name": "publish_ontology",
        "description": "Publish after review; requires confirm=true and refuses unless the release gates pass.",
        "inputSchema": _schema(
            {
                "ontologyId": _int("Ontology id."),
                "confirm": _bool("Explicit confirmation that the agent should publish now."),
                "force": _bool("Override non-blocking? Force is recorded in the audit log."),
            },
            ("ontologyId", "confirm"),
        ),
    },
)


class MCPServer:
    def __init__(
        self,
        platform_db: PlatformDb,
        actor: str = "mcp",
        role_code: str = "analyst",
    ) -> None:
        self.platform_db = platform_db
        self.actor = actor
        self.role_code = role_code
        self._handlers: dict[str, Callable[[dict[str, Any]], Any]] = {
            "list_data_sources": self._list_data_sources,
            "scan_data_source": self._scan_data_source,
            "generate_ontology_draft": self._generate_ontology_draft,
            "list_ontologies": self._list_ontologies,
            "get_ontology": self._get_ontology,
            "model_catalog": self._model_catalog,
            "auto_match_object_mappings": self._auto_match_object_mappings,
            "save_model_element": self._save_model_element,
            "delete_model_element": self._delete_model_element,
            "list_value_types": self._list_value_types,
            "create_value_type": self._create_value_type,
            "list_metrics": self._list_metrics,
            "create_metric": self._create_metric,
            "certify_metric": self._certify_metric,
            "deprecate_metric": self._deprecate_metric,
            "restore_metric": self._restore_metric,
            "list_semantic_mappings": self._list_semantic_mappings,
            "review_semantic_mapping": self._review_semantic_mapping,
            "review_semantic_mappings": self._review_semantic_mappings,
            "validate_rule_expression": self._validate_rule_expression,
            "export_ontology_bundle": self._export_ontology_bundle,
            "import_ontology_bundle": self._import_ontology_bundle,
            "list_operation_types": self._list_operation_types,
            "create_operation_type": self._create_operation_type,
            "update_operation_type": self._update_operation_type,
            "delete_operation_type": self._delete_operation_type,
            "list_constraints": self._list_constraints,
            "list_operation_bindings": self._list_operation_bindings,
            "preflight_operation": self._preflight_operation,
            "generate_typescript": self._generate_typescript,
            "plan_analytics_query": self._plan_analytics_query,
            "run_analytics_query": self._run_analytics_query,
            "list_analytics_bookmarks": self._list_analytics_bookmarks,
            "save_analytics_bookmark": self._save_analytics_bookmark,
            "run_analytics_bookmark": self._run_analytics_bookmark,
            "publish_ontology": self._publish_ontology,
        }

    def dispatch(self, request: Any) -> dict[str, Any] | None:
        if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
            return self._error(None, -32600, "Invalid Request")
        method = request.get("method")
        if not isinstance(method, str):
            return self._error(request.get("id"), -32600, "Invalid Request")
        request_id = request.get("id")
        if request_id is None and method.startswith("notifications/"):
            return None
        try:
            if method == "initialize":
                return self._result(request_id, self._initialize())
            if method == "ping":
                return self._result(request_id, {})
            if method == "tools/list":
                return self._result(request_id, {"tools": list(TOOLS)})
            if method == "tools/call":
                return self._result(request_id, self._call_tool(request.get("params")))
            if method == "shutdown":
                return self._result(request_id, None)
            raise JSONRPCError(-32601, f"Method not found: {method}")
        except JSONRPCError as error:
            return self._error(request_id, error.code, error.message, error.data)
        except Exception as error:  # last-resort protocol boundary
            return self._error(request_id, -32603, "Internal error", {"message": str(error)})

    @staticmethod
    def _result(request_id: Any, result: Any) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    @staticmethod
    def _error(request_id: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
        error: dict[str, Any] = {"code": code, "message": message}
        if data is not None:
            error["data"] = data
        return {"jsonrpc": "2.0", "id": request_id, "error": error}

    @staticmethod
    def _initialize() -> dict[str, Any]:
        return {
            "protocolVersion": MCP_PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        }

    def _call_tool(self, params: Any) -> dict[str, Any]:
        if not isinstance(params, dict):
            raise JSONRPCError(-32602, "tools/call requires an object")
        name = params.get("name")
        if not isinstance(name, str) or name not in self._handlers:
            raise JSONRPCError(-32602, f"Unknown tool: {name}")
        arguments = params.get("arguments", {})
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            raise JSONRPCError(-32602, "Tool arguments must be an object")
        try:
            payload = self._handlers[name](arguments)
        except JSONRPCError:
            raise
        except Exception as error:
            return {
                "content": [{"type": "text", "text": str(error)}],
                "isError": True,
            }
        return {
            "content": [
                {
                    "type": "text",
                    "text": json.dumps(payload, ensure_ascii=False, default=str),
                }
            ],
            "isError": False,
        }

    @staticmethod
    def _required(arguments: dict[str, Any], name: str) -> Any:
        if name not in arguments:
            raise MCPToolError(f"Missing required argument: {name}")
        return arguments[name]

    @staticmethod
    def _optional_int(arguments: dict[str, Any], name: str) -> int | None:
        value = arguments.get(name)
        return None if value is None else int(value)

    # -- source and draft -------------------------------------------------

    def _list_data_sources(self, arguments: dict[str, Any]) -> Any:
        return list_data_sources(
            self.platform_db,
            limit=self._optional_int(arguments, "limit"),
            offset=self._optional_int(arguments, "offset"),
        )

    def _scan_data_source(self, arguments: dict[str, Any]) -> Any:
        return scan_data_source(self.platform_db, int(self._required(arguments, "dataSourceId")))

    def _generate_ontology_draft(self, arguments: dict[str, Any]) -> Any:
        return generate_ontology_draft(
            self.platform_db,
            int(self._required(arguments, "dataSourceId")),
            name=arguments.get("name"),
            domain=arguments.get("domain"),
            blueprint_id=arguments.get("blueprintId"),
        )

    def _list_ontologies(self, arguments: dict[str, Any]) -> Any:
        return list_ontologies(
            self.platform_db,
            limit=self._optional_int(arguments, "limit"),
            offset=self._optional_int(arguments, "offset"),
        )

    def _get_ontology(self, arguments: dict[str, Any]) -> Any:
        ontology_id = int(self._required(arguments, "ontologyId"))
        with connect(self.platform_db) as conn:
            return summarize_ontology(conn, ontology_id)

    def _model_catalog(self, arguments: dict[str, Any]) -> Any:
        return model_catalog(self.platform_db, int(self._required(arguments, "ontologyId")))

    def _auto_match_object_mappings(self, arguments: dict[str, Any]) -> Any:
        return auto_match_object_mappings(
            self.platform_db,
            int(self._required(arguments, "ontologyId")),
            str(self._required(arguments, "objectCode")),
            actor=self.actor,
        )

    def _save_model_element(self, arguments: dict[str, Any]) -> Any:
        return save_model_element(
            self.platform_db,
            int(self._required(arguments, "ontologyId")),
            str(self._required(arguments, "kind")),
            dict(self._required(arguments, "values")),
            element_id=self._optional_int(arguments, "elementId"),
            actor=self.actor,
        )

    def _delete_model_element(self, arguments: dict[str, Any]) -> Any:
        return delete_model_element(
            self.platform_db,
            int(self._required(arguments, "ontologyId")),
            str(self._required(arguments, "kind")),
            int(self._required(arguments, "elementId")),
            actor=self.actor,
        )

    # -- value types and metrics -----------------------------------------

    def _list_value_types(self, arguments: dict[str, Any]) -> Any:
        return list_value_types(self.platform_db, int(self._required(arguments, "ontologyId")))

    def _create_value_type(self, arguments: dict[str, Any]) -> Any:
        return create_value_type(
            self.platform_db,
            int(self._required(arguments, "ontologyId")),
            code=str(self._required(arguments, "code")),
            name=str(self._required(arguments, "name")),
            base_type=str(self._required(arguments, "baseType")),
            description=str(arguments.get("description") or ""),
            example_value=str(arguments.get("exampleValue") or ""),
            enum_values=arguments.get("enumValues") or [],
            pattern=str(arguments.get("pattern") or ""),
            min_value=arguments.get("minValue"),
            max_value=arguments.get("maxValue"),
            min_length=arguments.get("minLength"),
            max_length=arguments.get("maxLength"),
            actor=self.actor,
        )

    def _list_metrics(self, arguments: dict[str, Any]) -> Any:
        return list_metrics(
            self.platform_db,
            int(self._required(arguments, "ontologyId")),
            object_code=str(arguments.get("objectCode") or ""),
            status=str(arguments.get("status") or ""),
        )

    def _create_metric(self, arguments: dict[str, Any]) -> Any:
        return create_metric(
            self.platform_db,
            int(self._required(arguments, "ontologyId")),
            code=str(self._required(arguments, "code")),
            name=str(self._required(arguments, "name")),
            object_code=str(self._required(arguments, "objectCode")),
            aggregation=str(self._required(arguments, "aggregation")),
            measure_attribute_code=str(arguments.get("measureAttributeCode") or ""),
            dimensions=arguments.get("dimensions") or [],
            filter_expression=str(arguments.get("filterExpression") or ""),
            description=str(arguments.get("description") or ""),
            actor=self.actor,
        )

    def _certify_metric(self, arguments: dict[str, Any]) -> Any:
        return certify_metric(
            self.platform_db,
            int(self._required(arguments, "ontologyId")),
            int(self._required(arguments, "metricId")),
            note=str(arguments.get("note") or ""),
            actor=self.actor,
        )

    def _deprecate_metric(self, arguments: dict[str, Any]) -> Any:
        return deprecate_metric(
            self.platform_db,
            int(self._required(arguments, "ontologyId")),
            int(self._required(arguments, "metricId")),
            note=str(arguments.get("note") or ""),
            actor=self.actor,
        )

    def _restore_metric(self, arguments: dict[str, Any]) -> Any:
        return restore_metric(
            self.platform_db,
            int(self._required(arguments, "ontologyId")),
            int(self._required(arguments, "metricId")),
            note=str(arguments.get("note") or ""),
            actor=self.actor,
        )

    # -- review and delivery ---------------------------------------------

    def _list_semantic_mappings(self, arguments: dict[str, Any]) -> Any:
        return list_semantic_mappings(
            self.platform_db,
            int(self._required(arguments, "ontologyId")),
            str(arguments.get("status") or "") or None,
            limit=self._optional_int(arguments, "limit"),
            offset=self._optional_int(arguments, "offset"),
        )

    def _review_semantic_mapping(self, arguments: dict[str, Any]) -> Any:
        return review_semantic_mapping(
            self.platform_db,
            int(self._required(arguments, "mappingId")),
            str(self._required(arguments, "status")),
            self.actor,
            str(arguments.get("note") or ""),
        )

    def _review_semantic_mappings(self, arguments: dict[str, Any]) -> Any:
        ontology_id = int(self._required(arguments, "ontologyId"))
        mapping_ids = arguments.get("mappingIds")
        if mapping_ids is not None and not isinstance(mapping_ids, list):
            raise MCPToolError("mappingIds must be an array of integers")
        if mapping_ids is None and arguments.get("confirmAll") is not True:
            raise MCPToolError(
                "Refusing to review every pending mapping without confirmAll=true. "
                "Pass explicit mappingIds after reading the queue."
            )
        return bulk_review_semantic_mappings(
            self.platform_db,
            ontology_id,
            str(self._required(arguments, "status")),
            self.actor,
            str(arguments.get("note") or ""),
            mapping_ids=[int(value) for value in mapping_ids] if mapping_ids else None,
        )

    def _validate_rule_expression(self, arguments: dict[str, Any]) -> Any:
        names = arguments.get("availableNames")
        return validate_rule_expression(
            str(self._required(arguments, "expression")),
            names if isinstance(names, list) else None,
        )

    def _export_ontology_bundle(self, arguments: dict[str, Any]) -> Any:
        return export_ontology_bundle(self.platform_db, int(self._required(arguments, "ontologyId")))

    def _import_ontology_bundle(self, arguments: dict[str, Any]) -> Any:
        bindings = arguments.get("sourceBindings") or {}
        if not isinstance(bindings, dict):
            raise MCPToolError("sourceBindings must be an object of sourceKey -> dataSourceId")
        return import_ontology_bundle(
            self.platform_db,
            dict(self._required(arguments, "bundle")),
            version=str(self._required(arguments, "version")),
            source_bindings={str(key): int(value) for key, value in bindings.items()},
            actor=self.actor,
            name=arguments.get("name"),
            domain=arguments.get("domain"),
        )

    def _list_operation_types(self, arguments: dict[str, Any]) -> Any:
        return list_operations(self.platform_db, int(self._required(arguments, "ontologyId")))

    def _create_operation_type(self, arguments: dict[str, Any]) -> Any:
        return create_operation(
            self.platform_db,
            int(self._required(arguments, "ontologyId")),
            code=str(self._required(arguments, "code")),
            name=str(self._required(arguments, "name")),
            object_code=str(self._required(arguments, "objectCode")),
            operation_type=str(self._required(arguments, "operationType")),
            description=str(arguments.get("description") or ""),
            input_attributes=arguments.get("inputAttributes") or [],
            output_attributes=arguments.get("outputAttributes") or [],
            precondition_expression=str(arguments.get("preconditionExpression") or ""),
            requires_review=bool(arguments.get("requiresReview", False)),
            review_role=str(arguments.get("reviewRole") or ""),
            enabled=bool(arguments.get("enabled", True)),
            actor=self.actor,
        )

    def _update_operation_type(self, arguments: dict[str, Any]) -> Any:
        return update_operation(
            self.platform_db,
            int(self._required(arguments, "ontologyId")),
            int(self._required(arguments, "operationId")),
            name=str(self._required(arguments, "name")),
            object_code=str(self._required(arguments, "objectCode")),
            operation_type=str(self._required(arguments, "operationType")),
            description=str(arguments.get("description") or ""),
            input_attributes=arguments.get("inputAttributes") or [],
            output_attributes=arguments.get("outputAttributes") or [],
            precondition_expression=str(arguments.get("preconditionExpression") or ""),
            requires_review=bool(arguments.get("requiresReview", False)),
            review_role=str(arguments.get("reviewRole") or ""),
            enabled=bool(arguments.get("enabled", True)),
            actor=self.actor,
        )

    def _delete_operation_type(self, arguments: dict[str, Any]) -> Any:
        return delete_operation(
            self.platform_db,
            int(self._required(arguments, "ontologyId")),
            int(self._required(arguments, "operationId")),
            actor=self.actor,
        )

    def _list_constraints(self, arguments: dict[str, Any]) -> Any:
        return list_constraints(self.platform_db, int(self._required(arguments, "ontologyId")))

    def _list_operation_bindings(self, arguments: dict[str, Any]) -> Any:
        return list_operation_bindings(self.platform_db, int(self._required(arguments, "ontologyId")))

    def _preflight_operation(self, arguments: dict[str, Any]) -> Any:
        values = arguments.get("values") or {}
        if not isinstance(values, dict):
            raise MCPToolError("values must be an object keyed by attribute code")
        return preflight_operation(
            self.platform_db,
            int(self._required(arguments, "ontologyId")),
            int(self._required(arguments, "operationId")),
            values=dict(values),
            instance_id=str(arguments.get("instanceId") or ""),
            actor=self.actor,
        )

    def _generate_typescript(self, arguments: dict[str, Any]) -> Any:
        ontology_id = int(self._required(arguments, "ontologyId"))
        return {"ontologyId": ontology_id, "source": generate_typescript(self.platform_db, ontology_id)}

    def _plan_analytics_query(self, arguments: dict[str, Any]) -> Any:
        return plan_query(
            self.platform_db,
            int(self._required(arguments, "ontologyId")),
            str(self._required(arguments, "question")),
            role_code=self.role_code,
            metric_code=str(arguments.get("metricCode") or ""),
            object_code=str(arguments.get("objectCode") or ""),
            aggregation=str(arguments.get("aggregation") or ""),
            measure_attribute_code=str(arguments.get("measureAttributeCode") or ""),
            dimensions=arguments.get("dimensions") or [],
            limit=int(arguments.get("limit") or 200),
        )

    def _run_analytics_query(self, arguments: dict[str, Any]) -> Any:
        return execute_query(
            self.platform_db,
            int(self._required(arguments, "ontologyId")),
            str(self._required(arguments, "question")),
            role_code=self.role_code,
            metric_code=str(arguments.get("metricCode") or ""),
            object_code=str(arguments.get("objectCode") or ""),
            aggregation=str(arguments.get("aggregation") or ""),
            measure_attribute_code=str(arguments.get("measureAttributeCode") or ""),
            dimensions=arguments.get("dimensions") or [],
            limit=int(arguments.get("limit") or 200),
            chart_type=str(arguments.get("chartType") or ""),
        )

    def _list_analytics_bookmarks(self, arguments: dict[str, Any]) -> Any:
        return {
            "items": list_bookmarks(
                self.platform_db,
                int(self._required(arguments, "ontologyId")),
            )
        }

    def _save_analytics_bookmark(self, arguments: dict[str, Any]) -> Any:
        return create_bookmark(
            self.platform_db,
            int(self._required(arguments, "ontologyId")),
            name=str(self._required(arguments, "name")),
            question=str(arguments.get("question") or ""),
            role_code=self.role_code,
            metric_code=str(arguments.get("metricCode") or ""),
            chart_type=str(arguments.get("chartType") or ""),
            limit=int(arguments.get("limit") or 200),
            actor=self.actor,
        )

    def _run_analytics_bookmark(self, arguments: dict[str, Any]) -> Any:
        return run_bookmark(
            self.platform_db,
            int(self._required(arguments, "ontologyId")),
            int(self._required(arguments, "bookmarkId")),
            role_code=self.role_code,
        )

    def _publish_ontology(self, arguments: dict[str, Any]) -> Any:
        if arguments.get("confirm") is not True:
            raise MCPToolError("Publishing requires confirm=true. Review the mappings and release gates first.")
        return publish_ontology(
            self.platform_db,
            int(self._required(arguments, "ontologyId")),
            self.actor,
            force=bool(arguments.get("force", False)),
        )


def serve(
    platform_db: PlatformDb,
    *,
    actor: str = "mcp",
    role_code: str = "analyst",
    stdin: Any = None,
    stdout: Any = None,
) -> int:
    """Run the line-delimited JSON-RPC loop until stdin closes."""
    input_stream = stdin or sys.stdin
    output_stream = stdout or sys.stdout
    server = MCPServer(platform_db, actor, role_code)
    for raw_line in input_stream:
        line = raw_line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError as error:
            response: dict[str, Any] | None = MCPServer._error(None, -32700, "Parse error", {"message": str(error)})
        else:
            response = server.dispatch(request)
        if response is not None:
            output_stream.write(json.dumps(response, ensure_ascii=False, default=str) + "\n")
            output_stream.flush()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="aletheia-mcp",
        description="Run the Aletheia ontology-modelling MCP server over stdio.",
    )
    parser.add_argument(
        "--platform-db",
        required=True,
        help="Path to the platform database. The server has the same authority as this operator.",
    )
    parser.add_argument(
        "--actor",
        default="mcp",
        help="Actor recorded in audits for model edits, reviews and publication.",
    )
    parser.add_argument(
        "--role",
        default="analyst",
        help="Platform role whose data permissions govern analytical queries.",
    )
    args = parser.parse_args(argv)
    return serve(args.platform_db, actor=args.actor, role_code=args.role)


if __name__ == "__main__":
    raise SystemExit(main())
