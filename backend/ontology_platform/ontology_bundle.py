"""Portable, source-bound model bundles.

The JSON-LD export is for external vocabulary tools. It is not a complete round trip:
it has no stable source binding coordinates for a different installation and omits the
rule-evaluation and review fields the platform needs internally. This module owns the
platform's own migration format.

The bundle contains declarations, never credentials or instance rows. Source bindings
are logical coordinates (data-source key, table, column); the importer resolves them
against names in a target installation rather than carrying database ids across. The
result is a draft and every mapping returns to `pending`: importing a shape is not the
same act as approving how it maps to a new source.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

from .aggregation import AggregateSpec
from .axioms import AxiomSpec, check_axioms_in_connection
from .context import PlatformDb
from .database import connect, last_insert_id
from .entity_resolution import CrossSourceLink, MatchKey
from .events import EventType
from .governance import (
    VALID_RULE_SEVERITIES,
    VALID_RULE_STATUSES,
    VALID_RULE_TYPES,
    append_review_note,
    validate_version_label,
)
from .metric_definitions import AGGREGATIONS
from .operation_types import OPERATION_TYPES
from .relations import CARDINALITIES, MAPPING_TABLE_TO_OBJECT, MAPPING_TYPES, RELATION_KINDS
from .schema import table_exists
from .semantic_kernel import validate_rule_expression
from .type_hierarchy import inherited_rule_scopes
from .value_types import validate_value_type

BUNDLE_FORMAT = "aletheia.model-bundle"
BUNDLE_FORMAT_VERSION = 2
CORE_BUNDLE_FORMAT_VERSION = 1
FULL_BUNDLE_SCOPE = "full-model"
CORE_BUNDLE_SCOPE = "core-model"

MAX_OBJECTS = 2_000
MAX_VALUE_TYPES = 2_000
MAX_METRICS = 5_000
MAX_OPERATION_TYPES = 5_000
MAX_ATTRIBUTES = 20_000
MAX_RELATIONS = 10_000
MAX_RULES = 5_000
MAX_MAPPINGS = 50_000
MAX_SOURCES = 100
MAX_AXIOMS = 5_000
MAX_EVENT_TYPES = 20_000
MAX_AGGREGATES = 10_000
MAX_CROSS_SOURCE_LINKS = 5_000
MAX_WORKFLOWS = 2_000
MAX_WORKFLOW_STATES = 20_000
MAX_WORKFLOW_TRANSITIONS = 50_000
MAX_PERMISSION_POLICIES = 20_000
MAX_KNOWLEDGE_DOCUMENTS = 2_000
MAX_KNOWLEDGE_ENTRIES = 100_000


class BundleError(ValueError):
    """A bundle or its target binding cannot be used."""

    def __init__(self, message: str, *, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def _invalid(reason: str) -> BundleError:
    return BundleError(f"模型包格式无效: {reason}")


def _items(bundle: dict[str, Any], name: str, limit: int) -> list[dict[str, Any]]:
    value = bundle.get(name, [])
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise _invalid(f"{name} 必须是对象数组")
    if len(value) > limit:
        raise BundleError(f"模型包超过导入上限：{name} 最多 {limit} 项。")
    return value


def _text(
    value: Any,
    field: str,
    *,
    required: bool = True,
    limit: int = 255,
    multiline: bool = False,
) -> str:
    if value is None and not required:
        return ""
    if not isinstance(value, str):
        raise _invalid(f"{field} 必须是字符串")
    normalized = value.strip()
    if required and not normalized:
        raise _invalid(f"{field} 不能为空")
    controls = r"[\x00-\x1f\x7f-\x9f]" if not multiline else r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]"
    if len(normalized) > limit or re.search(controls, value):
        raise _invalid(f"{field} 超过 {limit} 字符或包含不允许的控制字符")
    return normalized


def _json_list(value: Any, field: str) -> list[str]:
    if value in (None, ""):
        return []
    if isinstance(value, list):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError) as error:
            raise _invalid(f"{field} 不是有效 JSON 数组") from error
    else:
        raise _invalid(f"{field} 必须是数组")
    if not isinstance(parsed, list) or not all(isinstance(item, str) for item in parsed):
        raise _invalid(f"{field} 必须只包含字符串")
    return [item.strip() for item in parsed if item.strip()]


def _json_items(value: Any, field: str) -> list[Any]:
    if value in (None, ""):
        return []
    if isinstance(value, list):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError) as error:
            raise _invalid(f"{field} 不是有效 JSON 数组") from error
    else:
        raise _invalid(f"{field} 必须是数组")
    if not isinstance(parsed, list):
        raise _invalid(f"{field} 必须是数组")
    return parsed


def _source_key(ds_id: int) -> str:
    return f"source-{ds_id}"


def _boolean(value: Any, field: str) -> bool:
    if not isinstance(value, bool):
        raise _invalid(f"{field} 必须是布尔值")
    return value


def _parse_mapping_source(source_ref: str, mapping_type: str) -> tuple[str, str]:
    if mapping_type == "value_to_state":
        table, separator, column = source_ref.rpartition(".")
        return (table, column) if separator else (source_ref, "")
    if source_ref.startswith("table:"):
        value = source_ref.removeprefix("table:")
        table, separator, column = value.partition(".column:")
        return table, column if separator else ""
    return source_ref, ""


def _target_codes(row: Any, objects: dict[int, str], attributes: dict[int, str]) -> tuple[str, str]:
    object_id = attribute_id = 0
    for part in str(row["target_ref"]).split("."):
        kind, separator, value = part.partition(":")
        if not separator or not value.isdigit():
            continue
        if kind == "business_object":
            object_id = int(value)
        elif kind == "attribute":
            attribute_id = int(value)
    return objects.get(object_id, ""), attributes.get(attribute_id, "")


def export_ontology_bundle(platform_db: PlatformDb, ontology_id: int) -> dict[str, Any]:
    """Project a published model into source coordinates, without source data."""
    with connect(platform_db) as conn:
        ontology = conn.execute("select * from ontology where id = ?", (ontology_id,)).fetchone()
        if ontology is None:
            raise BundleError(f"本体不存在: {ontology_id}", status=404)
        if ontology["status"] != "published":
            raise BundleError(
                f"本体 {ontology_id} 当前为 {ontology['status']}，仅已发布本体可导出模型包。",
                status=409,
            )

        object_rows = conn.execute(
            """
            select bo.*, st.table_name, st.data_source_id, ds.name as data_source_name,
                   ds.source_type as data_source_type
            from business_object bo
            left join source_table st on st.id = bo.source_table_id
            left join data_source ds on ds.id = st.data_source_id
            where bo.ontology_id = ?
            order by bo.id
            """,
            (ontology_id,),
        ).fetchall()
        attribute_rows = conn.execute(
            """
            select ba.*, bo.code as object_code, st.table_name, st.data_source_id,
                   ds.name as data_source_name, ds.source_type as data_source_type,
                   sc.column_name
            from business_attribute ba
            join business_object bo on bo.id = ba.object_id
            left join source_column sc on sc.id = ba.source_column_id
            left join source_table st on st.id = sc.source_table_id
            left join data_source ds on ds.id = st.data_source_id
            where bo.ontology_id = ?
            order by bo.id, ba.id
            """,
            (ontology_id,),
        ).fetchall()
        relation_rows = conn.execute(
            """
            select br.*, so.code as source_code, tobj.code as target_code,
                   fk.column_name as foreign_key_column,
                   st.table_name as foreign_key_table, st.data_source_id,
                   ds.name as data_source_name, ds.source_type as data_source_type
            from business_relation br
            join business_object so on so.id = br.source_object_id
            join business_object tobj on tobj.id = br.target_object_id
            left join source_foreign_key fk on fk.id = br.source_foreign_key_id
            left join source_table st on st.id = fk.source_table_id
            left join data_source ds on ds.id = st.data_source_id
            where br.ontology_id = ?
            order by br.id
            """,
            (ontology_id,),
        ).fetchall()
        rule_rows = conn.execute(
            "select * from business_rule where ontology_id = ? order by code", (ontology_id,)
        ).fetchall()
        mapping_rows = conn.execute(
            "select * from semantic_mapping where ontology_id = ? order by id", (ontology_id,)
        ).fetchall()
        value_type_rows = (
            conn.execute(
                "select * from business_value_type where ontology_id = ? order by code",
                (ontology_id,),
            ).fetchall()
            if table_exists(conn, "business_value_type")
            else []
        )
        metric_rows = (
            conn.execute(
                "select * from business_metric where ontology_id = ? order by object_code, code",
                (ontology_id,),
            ).fetchall()
            if table_exists(conn, "business_metric")
            else []
        )
        operation_rows = (
            conn.execute(
                "select * from business_operation where ontology_id = ? order by object_code, code",
                (ontology_id,),
            ).fetchall()
            if table_exists(conn, "business_operation")
            else []
        )
        axiom_rows = (
            conn.execute("select * from ontology_axiom where ontology_id = ? order by code", (ontology_id,)).fetchall()
            if table_exists(conn, "ontology_axiom")
            else []
        )
        event_rows = (
            conn.execute(
                "select * from business_event_type where ontology_id = ? order by object_code, code",
                (ontology_id,),
            ).fetchall()
            if table_exists(conn, "business_event_type")
            else []
        )
        aggregate_rows = (
            conn.execute(
                """
                select a.*, ds.name as data_source_name, ds.source_type as data_source_type
                from cross_object_aggregate a
                left join data_source ds on ds.id = a.target_data_source_id
                where a.ontology_id = ?
                order by a.scope_object_code, a.name
                """,
                (ontology_id,),
            ).fetchall()
            if table_exists(conn, "cross_object_aggregate")
            else []
        )
        cross_source_rows = (
            conn.execute(
                """
                select c.*, ds.name as data_source_name, ds.source_type as data_source_type
                from cross_source_link c
                left join data_source ds on ds.id = c.secondary_data_source_id
                where c.ontology_id = ?
                order by c.name
                """,
                (ontology_id,),
            ).fetchall()
            if table_exists(conn, "cross_source_link")
            else []
        )
        workflow_rows = (
            conn.execute(
                "select * from workflow_definition where ontology_id = ? order by object_code",
                (ontology_id,),
            ).fetchall()
            if table_exists(conn, "workflow_definition")
            else []
        )
        permission_rows = (
            conn.execute(
                """
                select p.*, r.code as role_code
                from permission_policy p
                join permission_role r on r.id = p.role_id
                where p.ontology_id = ?
                order by r.code, p.object_code
                """,
                (ontology_id,),
            ).fetchall()
            if table_exists(conn, "permission_policy") and table_exists(conn, "permission_role")
            else []
        )
        knowledge_document_rows = (
            conn.execute(
                "select * from knowledge_document where ontology_id = ? order by id", (ontology_id,)
            ).fetchall()
            if table_exists(conn, "knowledge_document")
            else []
        )

        sources: dict[int, dict[str, Any]] = {}
        object_codes = {int(row["id"]): row["code"] for row in object_rows}
        attribute_codes = {int(row["id"]): row["code"] for row in attribute_rows}

        def register(ds_id: Any, ds_name: Any, ds_type: Any, table: Any) -> None:
            if ds_id is None or not table:
                return
            entry = sources.setdefault(
                int(ds_id),
                {
                    "key": _source_key(int(ds_id)),
                    "name": str(ds_name or ""),
                    "sourceType": str(ds_type or ""),
                    "tables": set(),
                },
            )
            entry["tables"].add(str(table))

        for row in object_rows:
            register(row["data_source_id"], row["data_source_name"], row["data_source_type"], row["table_name"])
        for row in attribute_rows:
            register(row["data_source_id"], row["data_source_name"], row["data_source_type"], row["table_name"])
        for row in relation_rows:
            register(row["data_source_id"], row["data_source_name"], row["data_source_type"], row["foreign_key_table"])
        for row in aggregate_rows:
            if int(row["target_data_source_id"] or 0):
                register(
                    row["target_data_source_id"],
                    row["data_source_name"],
                    row["data_source_type"],
                    row["target_table"],
                )
        for row in cross_source_rows:
            register(
                row["secondary_data_source_id"],
                row["data_source_name"],
                row["data_source_type"],
                row["secondary_table"],
            )

        source_by_id = {ds_id: item["key"] for ds_id, item in sources.items()}

        objects = []
        for row in object_rows:
            source = (
                {"sourceKey": source_by_id[int(row["data_source_id"])], "table": row["table_name"]}
                if row["data_source_id"] is not None and row["table_name"]
                else None
            )
            objects.append(
                {
                    "code": row["code"],
                    "name": row["name"],
                    "description": row["description"],
                    "parentObjectCode": row["parent_object_code"] or "",
                    "resolverSpec": row["resolver_spec"] or "",
                    "source": source,
                }
            )

        attributes = []
        for row in attribute_rows:
            source = (
                {
                    "sourceKey": source_by_id[int(row["data_source_id"])],
                    "table": row["table_name"],
                    "column": row["column_name"],
                }
                if row["data_source_id"] is not None and row["table_name"] and row["column_name"]
                else None
            )
            attributes.append(
                {
                    "objectCode": row["object_code"],
                    "code": row["code"],
                    "name": row["name"],
                    "dataType": row["data_type"],
                    "required": bool(row["required"]),
                    "derivedExpression": row["derived_expression"] or "",
                    "unit": row["unit"] or "",
                    "valueTypeCode": dict(row).get("value_type_code") or "",
                    "source": source,
                }
            )

        value_types = [
            {
                "code": row["code"],
                "name": row["name"],
                "baseType": row["base_type"],
                "description": row["description"] or "",
                "exampleValue": row["example_value"] or "",
                "enumValues": json.loads(row["enum_values"] or "[]"),
                "pattern": row["pattern"] or "",
                "minValue": row["min_value"],
                "maxValue": row["max_value"],
                "minLength": row["min_length"],
                "maxLength": row["max_length"],
                "status": row["status"],
            }
            for row in value_type_rows
        ]
        metrics = [
            {
                "code": row["code"],
                "name": row["name"],
                "description": row["description"] or "",
                "objectCode": row["object_code"],
                "aggregation": row["aggregation"],
                "measureAttributeCode": row["measure_attribute_code"] or "",
                "dimensions": json.loads(row["dimensions"] or "[]"),
                "filterExpression": row["filter_expression"] or "",
                "status": row["status"],
                "certificationNote": row["certification_note"] or "",
                "certifiedBy": row["certified_by"] or "",
                "certifiedAt": str(row["certified_at"]) if row["certified_at"] is not None else "",
            }
            for row in metric_rows
        ]
        operation_types = [
            {
                "code": row["code"],
                "name": row["name"],
                "description": row["description"] or "",
                "objectCode": row["object_code"],
                "operationType": row["operation_type"],
                "inputAttributes": json.loads(row["input_attributes"] or "[]"),
                "outputAttributes": json.loads(row["output_attributes"] or "[]"),
                "preconditionExpression": row["precondition_expression"] or "",
                "requiresReview": bool(row["requires_review"]),
                "reviewRole": row["review_role"] or "",
                "enabled": bool(row["enabled"]),
            }
            for row in operation_rows
        ]

        relations = []
        for row in relation_rows:
            source = (
                {
                    "sourceKey": source_by_id[int(row["data_source_id"])],
                    "table": row["foreign_key_table"],
                    "column": row["foreign_key_column"],
                }
                if row["data_source_id"] is not None and row["foreign_key_table"] and row["foreign_key_column"]
                else None
            )
            relations.append(
                {
                    "code": row["code"],
                    "name": row["name"],
                    "sourceObjectCode": row["source_code"],
                    "targetObjectCode": row["target_code"],
                    "relationType": row["relation_type"],
                    "cardinality": row["cardinality"],
                    "relationKind": row["relation_kind"],
                    "optional": bool(row["optional"]),
                    "inferenceReason": row["inference_reason"] or "",
                    "junctionTable": row["junction_table"] or "",
                    "junctionSourceColumn": row["junction_source_column"] or "",
                    "junctionTargetColumn": row["junction_target_column"] or "",
                    "sourceForeignKey": source,
                }
            )

        rules = []
        for row in rule_rows:
            rules.append(
                {
                    "code": row["code"],
                    "name": row["name"],
                    "ruleType": row["rule_type"],
                    "scopeObjectCode": row["scope_object_code"],
                    "expression": row["expression"],
                    "severity": row["severity"],
                    "naturalLanguage": row["natural_language"],
                    "status": row["status"],
                    "priority": row["priority"],
                    "category": row["category"],
                    "effectiveStart": row["effective_start"],
                    "effectiveEnd": row["effective_end"],
                    "dependsOn": _json_list(row["depends_on"], "depends_on"),
                    "overrides": row["overrides"] or "",
                }
            )

        mappings = []
        for row in mapping_rows:
            table, column = _parse_mapping_source(row["source_ref"], row["mapping_type"])
            object_code, attribute_code = _target_codes(row, object_codes, attribute_codes)
            mappings.append(
                {
                    "mappingType": row["mapping_type"],
                    "sourceTable": table,
                    "sourceColumn": column,
                    "targetObjectCode": object_code,
                    "targetAttributeCode": attribute_code,
                    "stateName": row["target_ref"] if row["mapping_type"] == "value_to_state" else "",
                    "confidence": float(row["confidence"]),
                    "evidence": row["evidence"] or "",
                }
            )

        axioms = [
            {
                "code": row["code"],
                "kind": row["kind"],
                "subject": row["subject"],
                "object": row["object"],
                "note": row["note"],
            }
            for row in axiom_rows
        ]
        event_types = [
            {
                "objectCode": row["object_code"],
                "code": row["code"],
                "name": row["name"],
                "category": row["category"],
                "payloadFields": _json_list(row["payload_fields"], "payload_fields"),
                "description": row["description"],
            }
            for row in event_rows
        ]
        aggregates = []
        for row in aggregate_rows:
            target_source_id = int(row["target_data_source_id"] or 0)
            if target_source_id and not row["data_source_name"]:
                raise BundleError(f"聚合 {row['name']} 指向的数据源不存在，无法导出模型包。")
            aggregates.append(
                {
                    "scopeObjectCode": row["scope_object_code"],
                    "name": row["name"],
                    "function": row["function"],
                    "targetTable": row["target_table"],
                    "targetColumn": row["target_column"],
                    "groupColumn": row["group_column"],
                    "valueColumn": row["value_column"],
                    "excludeSelf": bool(row["exclude_self"]),
                    "selfColumn": row["self_column"],
                    "filterColumn": row["filter_column"],
                    "filterValue": row["filter_value"],
                    "description": row["description"],
                    "targetSourceKey": _source_key(target_source_id) if target_source_id else "",
                }
            )
        cross_source_links = []
        for row in cross_source_rows:
            if not row["data_source_name"]:
                raise BundleError(f"跨源对应 {row['name']} 指向的数据源不存在，无法导出模型包。")
            cross_source_links.append(
                {
                    "name": row["name"],
                    "primaryObjectCode": row["primary_object_code"],
                    "secondarySourceKey": _source_key(int(row["secondary_data_source_id"])),
                    "secondaryTable": row["secondary_table"],
                    "matchKeys": _json_items(row["match_keys"], "match_keys"),
                    "prefix": row["prefix"],
                    "mergeStrategy": row["merge_strategy"],
                    "requireUnique": bool(row["require_unique"]),
                    "description": row["description"],
                }
            )
        workflows = []
        for definition in workflow_rows:
            states = conn.execute(
                "select * from workflow_state where workflow_id = ? order by sort_order, id",
                (int(definition["id"]),),
            ).fetchall()
            transitions = conn.execute(
                "select * from workflow_transition where workflow_id = ? order by sort_order, id",
                (int(definition["id"]),),
            ).fetchall()
            workflows.append(
                {
                    "objectCode": definition["object_code"],
                    "name": definition["name"],
                    "description": definition["description"],
                    "initialState": definition["initial_state"],
                    "status": definition["status"],
                    "states": [
                        {
                            "code": row["code"],
                            "name": row["name"],
                            "description": row["description"],
                            "terminal": bool(row["is_terminal"]),
                            "color": row["color"],
                            "sortOrder": row["sort_order"],
                        }
                        for row in states
                    ],
                    "transitions": [
                        {
                            "fromState": row["from_state"],
                            "toState": row["to_state"],
                            "actionCode": row["action_code"],
                            "name": row["name"],
                            "guardExpression": row["guard_expression"],
                            "requiresReview": bool(row["requires_review"]),
                            "reviewRole": row["review_role"],
                            "sortOrder": row["sort_order"],
                        }
                        for row in transitions
                    ],
                }
            )
        permission_policies = [
            {
                "roleCode": row["role_code"],
                "objectCode": row["object_code"],
                "canRead": bool(row["can_read"]),
                "canWrite": bool(row["can_write"]),
                "canExecute": bool(row["can_execute"]),
                "canDelete": bool(row["can_delete"]),
                "filterExpression": row["filter_expression"],
                "description": row["description"],
            }
            for row in permission_rows
        ]
        knowledge_documents = []
        for document in knowledge_document_rows:
            entries = conn.execute(
                "select * from knowledge_entry where document_id = ? and ontology_id = ? order by ordinal, id",
                (int(document["id"]), ontology_id),
            ).fetchall()
            knowledge_documents.append(
                {
                    "title": document["title"],
                    "sourceName": document["source_name"],
                    "contentHash": document["content_hash"],
                    "chunkCount": int(document["chunk_count"]),
                    "status": document["status"],
                    "uploadedBy": document["uploaded_by"],
                    "entries": [
                        {
                            "ordinal": int(row["ordinal"]),
                            "citation": row["citation"],
                            "heading": row["heading"],
                            "content": row["content"],
                            "objectCode": row["object_code"],
                            "ruleCode": row["rule_code"],
                            "status": row["status"],
                            "reviewer": row["reviewer"],
                            "reviewedAt": str(row["reviewed_at"]) if row["reviewed_at"] is not None else "",
                            "tokenSummary": row["token_summary"],
                        }
                        for row in entries
                    ],
                }
            )

        return {
            "format": BUNDLE_FORMAT,
            "formatVersion": BUNDLE_FORMAT_VERSION,
            "exportedAt": datetime.now(timezone.utc).isoformat(),
            "scope": FULL_BUNDLE_SCOPE,
            "ontology": {
                "name": ontology["name"],
                "domain": ontology["domain"],
                "version": ontology["version"],
            },
            "sources": [
                {**item, "tables": sorted(item["tables"])}
                for item in sorted(sources.values(), key=lambda entry: entry["key"])
            ],
            "objects": objects,
            "attributes": attributes,
            "valueTypes": value_types,
            "metrics": metrics,
            "operationTypes": operation_types,
            "relations": relations,
            "rules": rules,
            "mappings": mappings,
            "axioms": axioms,
            "eventTypes": event_types,
            "aggregates": aggregates,
            "crossSourceLinks": cross_source_links,
            "workflows": workflows,
            "permissionPolicies": permission_policies,
            "knowledgeDocuments": knowledge_documents,
            "counts": {
                "sources": len(sources),
                "objects": len(objects),
                "valueTypes": len(value_types),
                "metrics": len(metrics),
                "operationTypes": len(operation_types),
                "attributes": len(attributes),
                "relations": len(relations),
                "rules": len(rules),
                "mappings": len(mappings),
                "axioms": len(axioms),
                "eventTypes": len(event_types),
                "aggregates": len(aggregates),
                "crossSourceLinks": len(cross_source_links),
                "workflows": len(workflows),
                "permissionPolicies": len(permission_policies),
                "knowledgeDocuments": len(knowledge_documents),
                "knowledgeEntries": sum(len(item["entries"]) for item in knowledge_documents),
            },
        }


def _resolve_source(
    source: Any,
    table_ids: dict[tuple[str, str], int],
    column_ids: dict[tuple[str, str, str], int],
    *,
    object_code: str,
    require_column: bool = False,
) -> tuple[int | None, int | None]:
    if source is None:
        return None, None
    if not isinstance(source, dict):
        raise _invalid(f"{object_code}.source 必须是对象")
    key = _text(source.get("sourceKey"), f"{object_code}.sourceKey")
    table = _text(source.get("table"), f"{object_code}.table")
    table_id = table_ids.get((key, table))
    if table_id is None:
        raise BundleError(f"目标数据源中找不到表 {table}（来源 {key}），模型包未导入。", status=409)
    if not require_column:
        return table_id, None
    column = _text(source.get("column"), f"{object_code}.column")
    column_id = column_ids.get((key, table, column))
    if column_id is None:
        raise BundleError(f"目标表 {table} 中找不到字段 {column}，模型包未导入。", status=409)
    return table_id, column_id


def import_ontology_bundle(
    platform_db: PlatformDb,
    bundle: dict[str, Any],
    *,
    version: str,
    source_bindings: dict[str, int],
    actor: str,
    name: str | None = None,
    domain: str | None = None,
) -> dict[str, Any]:
    """Import declarations as a new draft, resolving source names atomically."""
    if not isinstance(bundle, dict):
        raise BundleError("模型包格式无效: 根节点必须是对象")
    if bundle.get("format") != BUNDLE_FORMAT:
        raise BundleError("模型包格式无效: format/formatVersion 不是本平台支持的模型包版本")
    format_version = bundle.get("formatVersion")
    scope = bundle.get("scope")
    if not (
        (format_version == CORE_BUNDLE_FORMAT_VERSION and scope == CORE_BUNDLE_SCOPE)
        or (format_version == BUNDLE_FORMAT_VERSION and scope == FULL_BUNDLE_SCOPE)
    ):
        raise BundleError("模型包格式无效: format/formatVersion/scope 不是本平台支持的模型包版本")
    full_model = scope == FULL_BUNDLE_SCOPE

    source_items = _items(bundle, "sources", MAX_SOURCES)
    objects = _items(bundle, "objects", MAX_OBJECTS)
    value_types = _items(bundle, "valueTypes", MAX_VALUE_TYPES) if full_model else []
    metrics = _items(bundle, "metrics", MAX_METRICS) if full_model else []
    operation_types = _items(bundle, "operationTypes", MAX_OPERATION_TYPES) if full_model else []
    attributes = _items(bundle, "attributes", MAX_ATTRIBUTES)
    relations = _items(bundle, "relations", MAX_RELATIONS)
    rules = _items(bundle, "rules", MAX_RULES)
    mappings = _items(bundle, "mappings", MAX_MAPPINGS)
    axioms = _items(bundle, "axioms", MAX_AXIOMS) if full_model else []
    event_types = _items(bundle, "eventTypes", MAX_EVENT_TYPES) if full_model else []
    aggregates = _items(bundle, "aggregates", MAX_AGGREGATES) if full_model else []
    cross_source_links = _items(bundle, "crossSourceLinks", MAX_CROSS_SOURCE_LINKS) if full_model else []
    workflows = _items(bundle, "workflows", MAX_WORKFLOWS) if full_model else []
    permission_policies = _items(bundle, "permissionPolicies", MAX_PERMISSION_POLICIES) if full_model else []
    knowledge_documents = _items(bundle, "knowledgeDocuments", MAX_KNOWLEDGE_DOCUMENTS) if full_model else []
    if not objects:
        raise BundleError("模型包格式无效: 模型包没有业务对象")

    version = validate_version_label(version)
    metadata = bundle.get("ontology")
    if not isinstance(metadata, dict):
        raise BundleError("模型包格式无效: ontology 必须是对象")
    target_name = _text(name if name is not None else metadata.get("name"), "name")
    target_domain = _text(domain if domain is not None else metadata.get("domain"), "domain")

    source_keys: list[str] = []
    source_types: dict[str, str] = {}
    source_tables: dict[str, set[str]] = {}
    for item in source_items:
        key = _text(item.get("key"), "sources.key")
        if key in source_types:
            raise _invalid(f"来源键重复: {key}")
        source_keys.append(key)
        source_types[key] = _text(item.get("sourceType"), f"{key}.sourceType", required=False)
        tables = item.get("tables")
        if not isinstance(tables, list) or not all(isinstance(value, str) and value.strip() for value in tables):
            raise _invalid(f"{key}.tables 必须是字符串数组")
        source_tables[key] = {value.strip() for value in tables}

    if set(source_bindings) != set(source_keys):
        missing = sorted(set(source_keys) - set(source_bindings))
        extra = sorted(set(source_bindings) - set(source_keys))
        details = []
        if missing:
            details.append(f"未绑定: {', '.join(missing)}")
        if extra:
            details.append(f"多出的绑定: {', '.join(extra)}")
        raise BundleError(f"模型包来源绑定不完整。{'；'.join(details)}")
    if any(type(value) is not int or value <= 0 for value in source_bindings.values()):
        raise BundleError("模型包格式无效: sourceBindings 的值必须是正整数数据源 ID")

    object_codes = [_text(item.get("code"), "objects.code") for item in objects]
    if len(set(object_codes)) != len(object_codes):
        raise BundleError("模型包格式无效: 业务对象编码重复")
    object_set = set(object_codes)
    object_sources: dict[str, tuple[str, str] | None] = {}
    normalized_objects: list[dict[str, Any]] = []
    for item, code in zip(objects, object_codes, strict=True):
        parent = _text(item.get("parentObjectCode"), f"{code}.parentObjectCode", required=False)
        if parent and parent not in object_set:
            raise _invalid(f"{code}.parentObjectCode 指向不存在的对象 {parent}")
        source = item.get("source")
        if source is not None:
            key = _text(source.get("sourceKey"), f"{code}.sourceKey")
            table = _text(source.get("table"), f"{code}.table")
            if key not in source_types:
                raise _invalid(f"{code}.sourceKey 不在 sources 中")
            object_sources[code] = (key, table)
        else:
            object_sources[code] = None
        normalized_objects.append(
            {
                "code": code,
                "name": _text(item.get("name"), f"{code}.name"),
                "description": _text(
                    item.get("description"),
                    f"{code}.description",
                    required=False,
                    limit=4000,
                    multiline=True,
                ),
                "parentObjectCode": parent,
                "resolverSpec": _text(
                    item.get("resolverSpec"),
                    f"{code}.resolverSpec",
                    required=False,
                    limit=20_000,
                    multiline=True,
                ),
                "source": source,
            }
        )

    attribute_keys: set[tuple[str, str]] = set()
    value_type_codes: set[str] = set()
    normalized_value_types: list[dict[str, Any]] = []
    for item in value_types:
        validated = validate_value_type(
            code=item.get("code"),
            name=item.get("name"),
            base_type=item.get("baseType"),
            description=item.get("description", ""),
            example_value=item.get("exampleValue", ""),
            enum_values=item.get("enumValues", []),
            pattern=item.get("pattern", ""),
            min_value=item.get("minValue"),
            max_value=item.get("maxValue"),
            min_length=item.get("minLength"),
            max_length=item.get("maxLength"),
            status=item.get("status", "active"),
        )
        if validated["code"] in value_type_codes:
            raise _invalid(f"值类型编码重复: {validated['code']}")
        value_type_codes.add(validated["code"])
        normalized_value_types.append(validated)
    value_type_bases = {item["code"]: item["base_type"] for item in normalized_value_types}

    normalized_attributes: list[dict[str, Any]] = []
    attribute_sources: dict[tuple[str, str], tuple[str, str, str] | None] = {}
    for item in attributes:
        object_code = _text(item.get("objectCode"), "attributes.objectCode")
        code = _text(item.get("code"), "attributes.code")
        if object_code not in object_set:
            raise _invalid(f"属性 {object_code}.{code} 的所属对象不存在")
        if (object_code, code) in attribute_keys:
            raise _invalid(f"属性编码重复: {object_code}.{code}")
        attribute_keys.add((object_code, code))
        source = item.get("source")
        if source is not None:
            if object_sources[object_code] is None:
                raise _invalid(f"属性 {object_code}.{code} 绑定了来源，但所属对象未绑定")
            key = _text(source.get("sourceKey"), f"{object_code}.{code}.sourceKey")
            table = _text(source.get("table"), f"{object_code}.{code}.table")
            column = _text(source.get("column"), f"{object_code}.{code}.column")
            if object_sources[object_code] != (key, table):
                raise _invalid(f"属性 {object_code}.{code} 的来源表与所属对象不一致")
            attribute_sources[(object_code, code)] = (key, table, column)
        else:
            attribute_sources[(object_code, code)] = None
        normalized_attributes.append(
            {
                "objectCode": object_code,
                "code": code,
                "name": _text(item.get("name"), f"{object_code}.{code}.name"),
                "dataType": _text(item.get("dataType"), f"{object_code}.{code}.dataType"),
                "required": _boolean(item.get("required", False), f"{object_code}.{code}.required"),
                "derivedExpression": _text(
                    item.get("derivedExpression"),
                    f"{object_code}.{code}.derivedExpression",
                    required=False,
                    limit=20_000,
                    multiline=True,
                ),
                "unit": _text(item.get("unit"), f"{object_code}.{code}.unit", required=False),
                "valueTypeCode": _text(
                    item.get("valueTypeCode"),
                    f"{object_code}.{code}.valueTypeCode",
                    required=False,
                ),
                "source": source,
            }
        )

    for item in normalized_attributes:
        code = item["valueTypeCode"]
        if not code:
            continue
        if code not in value_type_bases:
            raise _invalid(f"属性 {item['objectCode']}.{item['code']} 引用了未声明的值类型 {code}")
        storage = str(item["dataType"]).lower()
        base = value_type_bases[code]
        compatible = (
            (storage in {"string", "text"} and base in {"string", "text"})
            or (storage == "integer" and base == "integer")
            or (storage == "number" and base in {"integer", "number"})
            or (storage == "boolean" and base == "boolean")
            or (storage == "date" and base == "date")
            or (storage == "datetime" and base == "datetime")
        )
        if not compatible:
            raise _invalid(f"属性 {item['objectCode']}.{item['code']} 的类型 {storage} 与值类型 {code}（{base}）不兼容")

    attributes_by_object: dict[str, dict[str, dict[str, Any]]] = {}
    for item in normalized_attributes:
        attributes_by_object.setdefault(item["objectCode"], {})[item["code"]] = item
    metric_codes: set[str] = set()
    normalized_metrics: list[dict[str, Any]] = []
    for item in metrics:
        code = _text(item.get("code"), "metrics.code")
        if code in metric_codes:
            raise _invalid(f"指标编码重复: {code}")
        metric_codes.add(code)
        object_code = _text(item.get("objectCode"), f"{code}.objectCode")
        if object_code not in object_set:
            raise _invalid(f"指标 {code} 指向不存在的业务对象")
        aggregation = _text(item.get("aggregation"), f"{code}.aggregation")
        if aggregation not in AGGREGATIONS:
            raise _invalid(f"指标 {code} 的聚合方式不受支持")
        measure = _text(
            item.get("measureAttributeCode"),
            f"{code}.measureAttributeCode",
            required=False,
        )
        owner_attributes = attributes_by_object.get(object_code, {})
        if aggregation == "count":
            if measure:
                raise _invalid(f"指标 {code} 的 count 聚合不应指定度量属性")
        elif not measure:
            raise _invalid(f"指标 {code} 的 {aggregation} 聚合必须指定度量属性")
        if measure and measure not in owner_attributes:
            raise _invalid(f"指标 {code} 的度量属性不存在: {object_code}.{measure}")
        data_type = str(owner_attributes.get(measure, {}).get("dataType") or "").lower()
        if aggregation in {"sum", "avg"} and data_type not in {"integer", "number"}:
            raise _invalid(f"指标 {code} 的度量属性必须是数值类型")
        if aggregation in {"min", "max"} and data_type not in {"integer", "number", "date", "datetime"}:
            raise _invalid(f"指标 {code} 的度量属性必须是数值或日期类型")
        dimensions = _json_list(item.get("dimensions"), f"{code}.dimensions")
        if len(dimensions) > 12:
            raise _invalid(f"指标 {code} 的维度最多 12 个")
        if len(dimensions) != len(set(dimensions)):
            raise _invalid(f"指标 {code} 的维度重复")
        for dimension in dimensions:
            if dimension not in owner_attributes:
                raise _invalid(f"指标 {code} 的维度不存在: {object_code}.{dimension}")
        expression = _text(
            item.get("filterExpression"),
            f"{code}.filterExpression",
            required=False,
            limit=4000,
            multiline=True,
        )
        if expression:
            validation = validate_rule_expression(expression, owner_attributes.keys())
            if not validation["valid"]:
                raise _invalid(f"指标 {code} 的过滤表达式不可执行: {validation['error']}")
            unknown = validation.get("unknownNames") or []
            if unknown:
                raise _invalid(f"指标 {code} 的过滤表达式引用了不存在的属性: {'、'.join(unknown)}")
        normalized_metrics.append(
            {
                "code": code,
                "name": _text(item.get("name"), f"{code}.name"),
                "description": _text(
                    item.get("description", ""),
                    f"{code}.description",
                    required=False,
                    limit=4000,
                    multiline=True,
                ),
                "objectCode": object_code,
                "aggregation": aggregation,
                "measureAttributeCode": measure,
                "dimensions": dimensions,
                "filterExpression": expression,
            }
        )

    operation_codes: set[str] = set()
    normalized_operations: list[dict[str, Any]] = []
    for item in operation_types:
        code = _text(item.get("code"), "operationTypes.code")
        if code in operation_codes:
            raise _invalid(f"操作编码重复: {code}")
        operation_codes.add(code)
        object_code = _text(item.get("objectCode"), f"{code}.objectCode")
        if object_code not in object_set:
            raise _invalid(f"操作 {code} 指向不存在的业务对象")
        operation_type = _text(item.get("operationType"), f"{code}.operationType")
        if operation_type not in OPERATION_TYPES:
            raise _invalid(f"操作 {code} 的类型不受支持")
        owner_attributes = attributes_by_object.get(object_code, {})
        inputs = _json_list(item.get("inputAttributes"), f"{code}.inputAttributes")
        outputs = _json_list(item.get("outputAttributes"), f"{code}.outputAttributes")
        if len(inputs) != len(set(inputs)) or len(outputs) != len(set(outputs)):
            raise _invalid(f"操作 {code} 的输入或输出属性重复")
        for attribute in [*inputs, *outputs]:
            if attribute not in owner_attributes:
                raise _invalid(f"操作 {code} 引用了不存在的属性: {object_code}.{attribute}")
        precondition = _text(
            item.get("preconditionExpression"),
            f"{code}.preconditionExpression",
            required=False,
            limit=4000,
            multiline=True,
        )
        if precondition:
            validation = validate_rule_expression(precondition, owner_attributes.keys())
            if not validation["valid"]:
                raise _invalid(f"操作 {code} 的前置条件不可执行: {validation['error']}")
            unknown = validation.get("unknownNames") or []
            if unknown:
                raise _invalid(f"操作 {code} 的前置条件引用了不存在的属性: {'、'.join(unknown)}")
        normalized_operations.append(
            {
                "code": code,
                "name": _text(item.get("name"), f"{code}.name"),
                "description": _text(
                    item.get("description", ""),
                    f"{code}.description",
                    required=False,
                    limit=4000,
                    multiline=True,
                ),
                "objectCode": object_code,
                "operationType": operation_type,
                "inputAttributes": inputs,
                "outputAttributes": outputs,
                "preconditionExpression": precondition,
                "requiresReview": _boolean(item.get("requiresReview", False), f"{code}.requiresReview"),
                "reviewRole": _text(item.get("reviewRole"), f"{code}.reviewRole", required=False),
                "enabled": _boolean(item.get("enabled", True), f"{code}.enabled"),
            }
        )

    relation_codes: set[str] = set()
    normalized_relations: list[dict[str, Any]] = []
    for item in relations:
        code = _text(item.get("code"), "relations.code")
        if code in relation_codes:
            raise _invalid(f"关系编码重复: {code}")
        relation_codes.add(code)
        source_code = _text(item.get("sourceObjectCode"), f"{code}.sourceObjectCode")
        target_code = _text(item.get("targetObjectCode"), f"{code}.targetObjectCode")
        if source_code not in object_set or target_code not in object_set:
            raise _invalid(f"关系 {code} 指向不存在的业务对象")
        cardinality = _text(item.get("cardinality"), f"{code}.cardinality")
        kind = _text(item.get("relationKind"), f"{code}.relationKind")
        if cardinality not in CARDINALITIES or kind not in RELATION_KINDS:
            raise _invalid(f"关系 {code} 的基数或关系类型不受支持")
        source = item.get("sourceForeignKey")
        if source is not None:
            key = _text(source.get("sourceKey"), f"{code}.sourceForeignKey.sourceKey")
            table = _text(source.get("table"), f"{code}.sourceForeignKey.table")
            column = _text(source.get("column"), f"{code}.sourceForeignKey.column")
            if key not in source_types:
                raise _invalid(f"关系 {code} 的外键来源不在 sources 中")
            source = {"sourceKey": key, "table": table, "column": column}
        normalized_relations.append(
            {
                "code": code,
                "name": _text(item.get("name"), f"{code}.name"),
                "sourceObjectCode": source_code,
                "targetObjectCode": target_code,
                "relationType": _text(item.get("relationType"), f"{code}.relationType"),
                "cardinality": cardinality,
                "relationKind": kind,
                "optional": _boolean(item.get("optional", True), f"{code}.optional"),
                "inferenceReason": _text(
                    item.get("inferenceReason"),
                    f"{code}.inferenceReason",
                    required=False,
                    limit=4000,
                    multiline=True,
                ),
                "junctionTable": _text(item.get("junctionTable"), f"{code}.junctionTable", required=False),
                "junctionSourceColumn": _text(
                    item.get("junctionSourceColumn"), f"{code}.junctionSourceColumn", required=False
                ),
                "junctionTargetColumn": _text(
                    item.get("junctionTargetColumn"), f"{code}.junctionTargetColumn", required=False
                ),
                "sourceForeignKey": source,
            }
        )

    normalized_rules: list[dict[str, Any]] = []
    rule_codes: set[str] = set()
    for item in rules:
        code = _text(item.get("code"), "rules.code")
        if code in rule_codes:
            raise _invalid(f"规则编码重复: {code}")
        rule_codes.add(code)
        scope = _text(item.get("scopeObjectCode"), f"{code}.scopeObjectCode")
        if scope not in object_set:
            raise _invalid(f"规则 {code} 的适用对象不存在")
        rule_type = _text(item.get("ruleType"), f"{code}.ruleType")
        severity = _text(item.get("severity"), f"{code}.severity")
        status = _text(item.get("status"), f"{code}.status")
        if rule_type not in VALID_RULE_TYPES or severity not in VALID_RULE_SEVERITIES:
            raise _invalid(f"规则 {code} 的类型或严重级别不受支持")
        if status not in VALID_RULE_STATUSES:
            raise _invalid(f"规则 {code} 的状态不受支持")
        expression = _text(item.get("expression"), f"{code}.expression", limit=20_000, multiline=True)
        validation = validate_rule_expression(expression)
        if not validation["valid"]:
            raise _invalid(f"规则 {code} 的表达式不可执行: {validation['error']}")
        normalized_rules.append(
            {
                "code": code,
                "name": _text(item.get("name"), f"{code}.name"),
                "ruleType": rule_type,
                "scopeObjectCode": scope,
                "expression": expression,
                "severity": severity,
                "naturalLanguage": _text(
                    item.get("naturalLanguage"),
                    f"{code}.naturalLanguage",
                    required=False,
                    limit=4000,
                    multiline=True,
                ),
                "status": status,
                "priority": int(item.get("priority", 0)),
                "category": _text(item.get("category"), f"{code}.category", required=False),
                "effectiveStart": _text(item.get("effectiveStart"), f"{code}.effectiveStart", required=False) or None,
                "effectiveEnd": _text(item.get("effectiveEnd"), f"{code}.effectiveEnd", required=False) or None,
                "dependsOn": _json_list(item.get("dependsOn"), f"{code}.dependsOn"),
                "overrides": _text(item.get("overrides"), f"{code}.overrides", required=False),
            }
        )

    normalized_mappings: list[dict[str, Any]] = []
    for item in mappings:
        mapping_type = _text(item.get("mappingType"), "mappings.mappingType")
        if mapping_type not in MAPPING_TYPES:
            raise _invalid(f"映射类型不受支持: {mapping_type}")
        table = _text(item.get("sourceTable"), "mappings.sourceTable")
        column = _text(item.get("sourceColumn"), "mappings.sourceColumn", required=False)
        target_object = _text(item.get("targetObjectCode"), "mappings.targetObjectCode", required=False)
        target_attribute = _text(item.get("targetAttributeCode"), "mappings.targetAttributeCode", required=False)
        state_name = _text(item.get("stateName"), "mappings.stateName", required=False)
        if target_object and target_object not in object_set:
            raise _invalid(f"映射目标对象不存在: {target_object}")
        if target_attribute and (target_object, target_attribute) not in attribute_keys:
            raise _invalid(f"映射目标属性不存在: {target_object}.{target_attribute}")
        if mapping_type == MAPPING_TABLE_TO_OBJECT and not target_object:
            raise BundleError("模型包格式无效: 表映射缺少目标对象")
        if mapping_type == "column_to_attribute" and (not target_object or not target_attribute or not column):
            raise BundleError("模型包格式无效: 字段映射缺少来源字段或目标属性")
        if mapping_type == "value_to_state" and (not column or not state_name):
            raise BundleError("模型包格式无效: 值域映射缺少来源字段或语义状态")
        confidence = float(item.get("confidence", 0))
        if not 0 <= confidence <= 1:
            raise BundleError("模型包格式无效: 映射置信度必须在 0 到 1 之间")
        normalized_mappings.append(
            {
                "mappingType": mapping_type,
                "sourceTable": table,
                "sourceColumn": column,
                "targetObjectCode": target_object,
                "targetAttributeCode": target_attribute,
                "stateName": state_name,
                "confidence": confidence,
                "evidence": _text(
                    item.get("evidence"),
                    "mappings.evidence",
                    required=False,
                    limit=20_000,
                    multiline=True,
                ),
            }
        )

    normalized_axioms: list[dict[str, Any]] = []
    axiom_codes = set()
    for item in axioms:
        code = _text(item.get("code"), "axioms.code")
        if code in axiom_codes:
            raise _invalid(f"公理编码重复: {code}")
        axiom_codes.add(code)
        spec = AxiomSpec(
            code=code,
            kind=_text(item.get("kind"), f"{code}.kind"),
            subject=_text(item.get("subject"), f"{code}.subject", limit=500),
            object=_text(item.get("object"), f"{code}.object", required=False, limit=500),
            note=_text(item.get("note"), f"{code}.note", required=False, limit=4000, multiline=True),
        )
        normalized_axioms.append(
            {"code": spec.code, "kind": spec.kind, "subject": spec.subject, "object": spec.object, "note": spec.note}
        )

    normalized_event_types: list[dict[str, Any]] = []
    event_keys: set[tuple[str, str]] = set()
    for item in event_types:
        object_code = _text(item.get("objectCode"), "eventTypes.objectCode")
        if object_code not in object_set:
            raise _invalid(f"事件类型所属对象不存在: {object_code}")
        payload_fields = _json_list(item.get("payloadFields"), f"{object_code}.payloadFields")
        event = EventType(
            code=_text(item.get("code"), f"{object_code}.event.code"),
            name=_text(item.get("name"), f"{object_code}.event.name"),
            object_code=object_code,
            category=_text(item.get("category"), f"{object_code}.event.category"),
            payload_fields=payload_fields,
            description=_text(
                item.get("description"),
                f"{object_code}.event.description",
                required=False,
                limit=4000,
                multiline=True,
            ),
        ).validate()
        if (object_code, event.code) in event_keys:
            raise _invalid(f"事件类型重复: {object_code}.{event.code}")
        event_keys.add((object_code, event.code))
        normalized_event_types.append(
            {
                "objectCode": object_code,
                "code": event.code,
                "name": event.name,
                "category": event.category,
                "payloadFields": event.payload_fields,
                "description": event.description,
            }
        )

    normalized_aggregates: list[dict[str, Any]] = []
    aggregate_keys: set[tuple[str, str]] = set()
    for item in aggregates:
        scope = _text(item.get("scopeObjectCode"), "aggregates.scopeObjectCode")
        if scope not in object_set:
            raise _invalid(f"聚合适用对象不存在: {scope}")
        aggregate_spec = AggregateSpec(
            name=_text(item.get("name"), f"{scope}.aggregate.name"),
            function=_text(item.get("function"), f"{scope}.aggregate.function"),
            target_table=_text(item.get("targetTable"), f"{scope}.aggregate.targetTable"),
            target_column=_text(item.get("targetColumn"), f"{scope}.aggregate.targetColumn"),
            group_column=_text(item.get("groupColumn"), f"{scope}.aggregate.groupColumn"),
            value_column=_text(item.get("valueColumn"), f"{scope}.aggregate.valueColumn", required=False),
            exclude_self=_boolean(item.get("excludeSelf", False), f"{scope}.aggregate.excludeSelf"),
            self_column=_text(item.get("selfColumn"), f"{scope}.aggregate.selfColumn", required=False),
            filter_column=_text(item.get("filterColumn"), f"{scope}.aggregate.filterColumn", required=False),
            filter_value=_text(
                item.get("filterValue"),
                f"{scope}.aggregate.filterValue",
                required=False,
                limit=500,
                multiline=True,
            ),
        ).validate()
        target_source_key = _text(item.get("targetSourceKey"), f"{scope}.aggregate.targetSourceKey", required=False)
        if target_source_key and target_source_key not in source_types:
            raise _invalid(f"聚合 {aggregate_spec.name} 的目标来源不在 sources 中")
        aggregate_key = (scope, aggregate_spec.name)
        if aggregate_key in aggregate_keys:
            raise _invalid(f"聚合重复: {scope}.{aggregate_spec.name}")
        aggregate_keys.add(aggregate_key)
        normalized_aggregates.append(
            {
                "scopeObjectCode": scope,
                "spec": aggregate_spec,
                "targetSourceKey": target_source_key,
                "description": _text(
                    item.get("description"),
                    f"{scope}.aggregate.description",
                    required=False,
                    limit=4000,
                    multiline=True,
                ),
            }
        )

    normalized_cross_source: list[dict[str, Any]] = []
    link_names = set()
    for item in cross_source_links:
        name = _text(item.get("name"), "crossSourceLinks.name")
        if name in link_names:
            raise _invalid(f"跨源对应重名: {name}")
        link_names.add(name)
        primary = _text(item.get("primaryObjectCode"), f"{name}.primaryObjectCode")
        if primary not in object_set:
            raise _invalid(f"跨源对应的主对象不存在: {primary}")
        source_key = _text(item.get("secondarySourceKey"), f"{name}.secondarySourceKey")
        if source_key not in source_types:
            raise _invalid(f"跨源对应的副源不在 sources 中: {source_key}")
        match_keys = []
        for raw_key in _json_items(item.get("matchKeys"), f"{name}.matchKeys"):
            if not isinstance(raw_key, dict):
                raise _invalid(f"{name}.matchKeys 必须包含对象")
            try:
                match_keys.append(
                    MatchKey(
                        primary_column=_text(raw_key.get("primaryColumn"), f"{name}.primaryColumn"),
                        secondary_column=_text(raw_key.get("secondaryColumn"), f"{name}.secondaryColumn"),
                        normalize=_boolean(raw_key.get("normalize", True), f"{name}.normalize"),
                    )
                )
            except TypeError as error:
                raise _invalid(f"{name}.matchKeys 使用了旧格式") from error
        cross_link = CrossSourceLink(
            name=name,
            primary_object_code=primary,
            secondary_data_source_id=0,
            secondary_table=_text(item.get("secondaryTable"), f"{name}.secondaryTable"),
            match_keys=match_keys,
            prefix=_text(item.get("prefix"), f"{name}.prefix", required=False),
            merge_strategy=_text(item.get("mergeStrategy"), f"{name}.mergeStrategy"),
            require_unique=_boolean(item.get("requireUnique", True), f"{name}.requireUnique"),
            description=_text(
                item.get("description"),
                f"{name}.description",
                required=False,
                limit=4000,
                multiline=True,
            ),
        )
        normalized_cross_source.append(
            {
                "link": cross_link,
                "secondarySourceKey": source_key,
            }
        )

    normalized_workflows: list[dict[str, Any]] = []
    workflow_objects = set()
    for item in workflows:
        object_code = _text(item.get("objectCode"), "workflows.objectCode")
        if object_code not in object_set:
            raise _invalid(f"工作流对象不存在: {object_code}")
        if object_code in workflow_objects:
            raise _invalid(f"同一对象只能有一个工作流: {object_code}")
        workflow_objects.add(object_code)
        raw_states = _items(item, "states", MAX_WORKFLOW_STATES)
        states = []
        codes = set()
        for state in raw_states:
            state_code = _text(state.get("code"), f"{object_code}.workflow.state.code")
            if state_code in codes:
                raise _invalid(f"工作流状态重复: {object_code}.{state_code}")
            codes.add(state_code)
            states.append(
                {
                    "code": state_code,
                    "name": _text(state.get("name"), f"{object_code}.{state_code}.name"),
                    "description": _text(
                        state.get("description"),
                        f"{object_code}.{state_code}.description",
                        required=False,
                        limit=4000,
                        multiline=True,
                    ),
                    "terminal": _boolean(state.get("terminal", False), f"{object_code}.{state_code}.terminal"),
                    "color": _text(state.get("color"), f"{object_code}.{state_code}.color", required=False)
                    or "#666666",
                    "sortOrder": int(state.get("sortOrder", 0)),
                }
            )
        initial = _text(item.get("initialState"), f"{object_code}.workflow.initialState")
        if initial not in codes:
            raise _invalid(f"工作流初始状态不存在: {object_code}.{initial}")
        raw_transitions = _items(item, "transitions", MAX_WORKFLOW_TRANSITIONS)
        transitions = []
        transition_keys = set()
        for transition in raw_transitions:
            from_state = _text(transition.get("fromState"), f"{object_code}.transition.fromState")
            to_state = _text(transition.get("toState"), f"{object_code}.transition.toState")
            action = _text(transition.get("actionCode"), f"{object_code}.transition.actionCode")
            if from_state not in codes or to_state not in codes:
                raise _invalid(f"工作流流转指向不存在的状态: {object_code}.{from_state}->{to_state}")
            if (from_state, action) in transition_keys:
                raise _invalid(f"工作流流转动作重复: {object_code}.{from_state}.{action}")
            transition_keys.add((from_state, action))
            guard = _text(
                transition.get("guardExpression"),
                f"{object_code}.{action}.guardExpression",
                required=False,
                limit=20_000,
                multiline=True,
            )
            if guard:
                validation = validate_rule_expression(guard)
                if not validation["valid"]:
                    raise _invalid(f"工作流守卫不可执行: {object_code}.{action}: {validation['error']}")
            transitions.append(
                {
                    "fromState": from_state,
                    "toState": to_state,
                    "actionCode": action,
                    "name": _text(transition.get("name"), f"{object_code}.{action}.name"),
                    "guardExpression": guard,
                    "requiresReview": _boolean(
                        transition.get("requiresReview", False), f"{object_code}.{action}.requiresReview"
                    ),
                    "reviewRole": _text(
                        transition.get("reviewRole"), f"{object_code}.{action}.reviewRole", required=False
                    ),
                    "sortOrder": int(transition.get("sortOrder", 0)),
                }
            )
        normalized_workflows.append(
            {
                "objectCode": object_code,
                "name": _text(item.get("name"), f"{object_code}.workflow.name"),
                "description": _text(
                    item.get("description"),
                    f"{object_code}.workflow.description",
                    required=False,
                    limit=4000,
                    multiline=True,
                ),
                "initialState": initial,
                "status": _text(item.get("status"), f"{object_code}.workflow.status"),
                "states": states,
                "transitions": transitions,
            }
        )

    normalized_policies: list[dict[str, Any]] = []
    policy_keys = set()
    for item in permission_policies:
        role_code = _text(item.get("roleCode"), "permissionPolicies.roleCode")
        object_code = _text(item.get("objectCode"), "permissionPolicies.objectCode")
        if object_code and object_code not in object_set:
            raise _invalid(f"权限策略对象不存在: {object_code}")
        if (role_code, object_code) in policy_keys:
            raise _invalid(f"权限策略重复: {role_code}/{object_code}")
        policy_keys.add((role_code, object_code))
        normalized_policies.append(
            {
                "roleCode": role_code,
                "objectCode": object_code,
                "canRead": _boolean(item.get("canRead", False), "permissionPolicies.canRead"),
                "canWrite": _boolean(item.get("canWrite", False), "permissionPolicies.canWrite"),
                "canExecute": _boolean(item.get("canExecute", False), "permissionPolicies.canExecute"),
                "canDelete": _boolean(item.get("canDelete", False), "permissionPolicies.canDelete"),
                "filterExpression": _text(
                    item.get("filterExpression"),
                    "permissionPolicies.filterExpression",
                    required=False,
                    limit=20_000,
                    multiline=True,
                ),
                "description": _text(
                    item.get("description"),
                    "permissionPolicies.description",
                    required=False,
                    limit=4000,
                    multiline=True,
                ),
            }
        )

    normalized_documents: list[dict[str, Any]] = []
    document_hashes = set()
    total_entries = 0
    for item in knowledge_documents:
        content_hash = _text(item.get("contentHash"), "knowledgeDocuments.contentHash", limit=128)
        if content_hash in document_hashes:
            raise _invalid(f"知识文档内容重复: {content_hash}")
        document_hashes.add(content_hash)
        document_status = _text(item.get("status"), "knowledgeDocuments.status")
        if document_status not in {"pending", "confirmed", "rejected"}:
            raise _invalid(f"知识文档状态不受支持: {document_status}")
        raw_entries = _items(item, "entries", MAX_KNOWLEDGE_ENTRIES)
        total_entries += len(raw_entries)
        if total_entries > MAX_KNOWLEDGE_ENTRIES:
            raise BundleError(f"模型包超过导入上限：knowledgeEntries 最多 {MAX_KNOWLEDGE_ENTRIES} 项。")
        entries = []
        for entry in raw_entries:
            status = _text(entry.get("status"), "knowledgeEntries.status")
            if status not in {"pending", "confirmed", "rejected"}:
                raise _invalid(f"知识条目状态不受支持: {status}")
            object_code = _text(entry.get("objectCode"), "knowledgeEntries.objectCode", required=False)
            rule_code = _text(entry.get("ruleCode"), "knowledgeEntries.ruleCode", required=False)
            if object_code and object_code not in object_set:
                raise _invalid(f"知识条目锚定的对象不存在: {object_code}")
            if rule_code and rule_code not in rule_codes:
                raise _invalid(f"知识条目锚定的规则不存在: {rule_code}")
            if status == "confirmed" and not (object_code or rule_code):
                raise BundleError("确认知识条目前必须指定锚定的业务对象或规则。")
            entries.append(
                {
                    "ordinal": int(entry.get("ordinal", 0)),
                    "citation": _text(entry.get("citation"), "knowledgeEntries.citation"),
                    "heading": _text(entry.get("heading"), "knowledgeEntries.heading", required=False),
                    "content": _text(
                        entry.get("content"),
                        "knowledgeEntries.content",
                        limit=1_000_000,
                        multiline=True,
                    ),
                    "objectCode": object_code,
                    "ruleCode": rule_code,
                    "status": status,
                    "reviewer": _text(entry.get("reviewer"), "knowledgeEntries.reviewer", required=False),
                    "reviewedAt": _text(entry.get("reviewedAt"), "knowledgeEntries.reviewedAt", required=False) or None,
                    "tokenSummary": _text(
                        entry.get("tokenSummary"),
                        "knowledgeEntries.tokenSummary",
                        required=False,
                        limit=20_000,
                        multiline=True,
                    )
                    or "{}",
                }
            )
        normalized_documents.append(
            {
                "title": _text(item.get("title"), "knowledgeDocuments.title", limit=500),
                "sourceName": _text(item.get("sourceName"), "knowledgeDocuments.sourceName", required=False, limit=500),
                "contentHash": content_hash,
                "chunkCount": int(item.get("chunkCount", len(entries))),
                "status": document_status,
                "uploadedBy": _text(item.get("uploadedBy"), "knowledgeDocuments.uploadedBy", required=False),
                "entries": entries,
            }
        )

    with connect(platform_db) as conn:
        existing = conn.execute(
            "select id from ontology where name = ? and version = ?", (target_name, version)
        ).fetchone()
        if existing is not None:
            raise BundleError(f"本体版本已存在: {target_name} {version}", status=409)

        table_ids: dict[tuple[str, str], int] = {}
        column_ids: dict[tuple[str, str, str], int] = {}
        warnings: list[str] = []
        for key in source_keys:
            data_source_id = source_bindings[key]
            data_source = conn.execute("select * from data_source where id = ?", (data_source_id,)).fetchone()
            if data_source is None:
                raise BundleError(f"数据源不存在: {data_source_id}", status=404)
            expected_type = source_types[key]
            if expected_type and expected_type != data_source["source_type"]:
                warnings.append(
                    f"来源 {key} 的类型由 {expected_type} 变为 {data_source['source_type']}；已按表名和字段名重新绑定。"
                )
            for table in sorted(source_tables[key]):
                row = conn.execute(
                    "select id from source_table where data_source_id = ? and table_name = ?",
                    (data_source_id, table),
                ).fetchone()
                if row is None:
                    raise BundleError(f"目标数据源中找不到表 {table}（来源 {key}），模型包未导入。", status=409)
                source_table_id = int(row["id"])
                table_ids[(key, table)] = source_table_id
                for column_row in conn.execute(
                    "select id, column_name from source_column where source_table_id = ?", (source_table_id,)
                ).fetchall():
                    column_ids[(key, table, column_row["column_name"])] = int(column_row["id"])

        # Reject every dangling coordinate before the ontology row is written.
        for item in normalized_attributes:
            _resolve_source(
                item["source"],
                table_ids,
                column_ids,
                object_code=f"{item['objectCode']}.{item['code']}",
                require_column=True,
            )
        for item in normalized_relations:
            _resolve_source(
                item["sourceForeignKey"],
                table_ids,
                column_ids,
                object_code=f"{item['code']}.sourceForeignKey",
                require_column=True,
            )
        for item in normalized_objects:
            _resolve_source(
                item["source"],
                table_ids,
                column_ids,
                object_code=item["code"],
            )

        conn.execute(
            "insert into ontology (name, domain, version, status) values (?, ?, ?, 'draft')",
            (target_name, target_domain, version),
        )
        ontology_id = last_insert_id(conn)

        for item in normalized_value_types:
            conn.execute(
                """
                insert into business_value_type (
                    ontology_id, code, name, base_type, description, example_value,
                    enum_values, pattern, min_value, max_value, min_length, max_length, status
                ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ontology_id,
                    item["code"],
                    item["name"],
                    item["base_type"],
                    item["description"],
                    item["example_value"],
                    json.dumps(item["enum_values"], ensure_ascii=False),
                    item["pattern"],
                    item["min_value"],
                    item["max_value"],
                    item["min_length"],
                    item["max_length"],
                    item["status"],
                ),
            )

        object_ids: dict[str, int] = {}
        for item in normalized_objects:
            table_id, _ = _resolve_source(
                item["source"],
                table_ids,
                column_ids,
                object_code=item["code"],
            )
            if table_id is None:
                raise _invalid(f"业务对象 {item['code']} 的 source 必须包含表")
            conn.execute(
                """
                insert into business_object (
                    ontology_id, code, name, description, source_table_id,
                    resolver_spec, parent_object_code, status
                ) values (?, ?, ?, ?, ?, ?, ?, 'draft')
                """,
                (
                    ontology_id,
                    item["code"],
                    item["name"],
                    item["description"],
                    table_id,
                    item["resolverSpec"],
                    item["parentObjectCode"],
                ),
            )
            object_ids[item["code"]] = last_insert_id(conn)

        attribute_ids: dict[tuple[str, str], int] = {}
        for item in normalized_attributes:
            _, column_id = _resolve_source(
                item["source"],
                table_ids,
                column_ids,
                object_code=f"{item['objectCode']}.{item['code']}",
                require_column=True,
            )
            if column_id is None:
                raise _invalid(f"属性 {item['objectCode']}.{item['code']} 的 source 必须包含字段")
            conn.execute(
                """
                insert into business_attribute (
                    object_id, code, name, data_type, required, source_column_id,
                    derived_expression, unit, value_type_code
                ) values (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    object_ids[item["objectCode"]],
                    item["code"],
                    item["name"],
                    item["dataType"],
                    1 if item["required"] else 0,
                    column_id,
                    item["derivedExpression"],
                    item["unit"],
                    item["valueTypeCode"],
                ),
            )
            attribute_ids[(item["objectCode"], item["code"])] = last_insert_id(conn)

        for item in normalized_metrics:
            conn.execute(
                """
                insert into business_metric (
                    ontology_id, code, name, description, object_code, aggregation,
                    measure_attribute_code, dimensions, filter_expression, status,
                    certification_note, certified_by, certified_at, created_by, created_at, updated_at
                ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft', '', '', null, ?, current_timestamp, current_timestamp)
                """,
                (
                    ontology_id,
                    item["code"],
                    item["name"],
                    item["description"],
                    item["objectCode"],
                    item["aggregation"],
                    item["measureAttributeCode"],
                    json.dumps(item["dimensions"], ensure_ascii=False),
                    item["filterExpression"],
                    actor,
                ),
            )

        for item in normalized_operations:
            conn.execute(
                """
                insert into business_operation (
                    ontology_id, code, name, description, object_code, operation_type,
                    input_attributes, output_attributes, precondition_expression,
                    requires_review, review_role, enabled, created_by, created_at, updated_at
                ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, current_timestamp, current_timestamp)
                """,
                (
                    ontology_id,
                    item["code"],
                    item["name"],
                    item["description"],
                    item["objectCode"],
                    item["operationType"],
                    json.dumps(item["inputAttributes"], ensure_ascii=False),
                    json.dumps(item["outputAttributes"], ensure_ascii=False),
                    item["preconditionExpression"],
                    1 if item["requiresReview"] else 0,
                    item["reviewRole"],
                    1 if item["enabled"] else 0,
                    actor,
                ),
            )

        for item in normalized_relations:
            _, foreign_key_id = _resolve_source(
                item["sourceForeignKey"],
                table_ids,
                column_ids,
                object_code=f"{item['code']}.sourceForeignKey",
                require_column=True,
            )
            if item["sourceForeignKey"] is not None:
                source = item["sourceForeignKey"]
                resolved_table = table_ids[(source["sourceKey"], source["table"])]
                foreign_key_row = conn.execute(
                    "select id from source_foreign_key where source_table_id = ? and column_name = ?",
                    (resolved_table, source["column"]),
                ).fetchone()
                resolved_foreign_key_id = int(foreign_key_row["id"]) if foreign_key_row else None
                if resolved_foreign_key_id is None:
                    warnings.append(
                        f"关系 {item['code']} 的目标库未声明外键 "
                        f"{source['table']}.{source['column']}；关系已保留，外键元数据为空。"
                    )
                foreign_key_id = resolved_foreign_key_id
            conn.execute(
                """
                insert into business_relation (
                    ontology_id, source_object_id, target_object_id, code, name,
                    relation_type, source_foreign_key_id, cardinality, relation_kind,
                    optional, inference_reason, junction_table, junction_source_column,
                    junction_target_column
                ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ontology_id,
                    object_ids[item["sourceObjectCode"]],
                    object_ids[item["targetObjectCode"]],
                    item["code"],
                    item["name"],
                    item["relationType"],
                    foreign_key_id,
                    item["cardinality"],
                    item["relationKind"],
                    1 if item["optional"] else 0,
                    item["inferenceReason"],
                    item["junctionTable"],
                    item["junctionSourceColumn"],
                    item["junctionTargetColumn"],
                ),
            )

        for item in normalized_rules:
            conn.execute(
                """
                insert into business_rule (
                    ontology_id, code, name, rule_type, scope_object_code, expression,
                    severity, natural_language, status, priority, category,
                    effective_start, effective_end, depends_on, overrides
                ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ontology_id,
                    item["code"],
                    item["name"],
                    item["ruleType"],
                    item["scopeObjectCode"],
                    item["expression"],
                    item["severity"],
                    item["naturalLanguage"],
                    item["status"],
                    item["priority"],
                    item["category"],
                    item["effectiveStart"],
                    item["effectiveEnd"],
                    json.dumps(item["dependsOn"], ensure_ascii=False),
                    item["overrides"],
                ),
            )

        inserted_rules = {
            row["code"]: row
            for row in conn.execute(
                "select code, scope_object_code from business_rule where ontology_id = ?", (ontology_id,)
            ).fetchall()
        }
        for item in normalized_rules:
            for dependency in item["dependsOn"]:
                if dependency == item["code"] or dependency not in inserted_rules:
                    raise _invalid(f"规则 {item['code']} 依赖了不存在或自身的规则 {dependency}")
            override = item["overrides"]
            if override:
                if override == item["code"] or override not in inserted_rules:
                    raise _invalid(f"规则 {item['code']} 覆盖了不存在或自身的规则 {override}")
                ancestry = inherited_rule_scopes(conn, ontology_id, item["scopeObjectCode"])[1:]
                if inserted_rules[override]["scope_object_code"] not in ancestry:
                    raise _invalid(f"规则 {item['code']} 不能覆盖上级链之外的规则 {override}")

        attribute_coordinates: dict[tuple[str, str], set[str]] = {}
        for coordinate in attribute_sources.values():
            if coordinate is not None:
                source_key, table, column = coordinate
                attribute_coordinates.setdefault((table, column), set()).add(source_key)
        for item in normalized_mappings:
            mapping_source_key: str | None = None
            if item["targetObjectCode"]:
                source = object_sources[item["targetObjectCode"]]
                mapping_source_key = source[0] if source else None
            if mapping_source_key is None:
                candidates = attribute_coordinates.get((item["sourceTable"], item["sourceColumn"]), set())
                if len(candidates) > 1:
                    raise BundleError(
                        f"模型包格式无效: 值域映射 {item['sourceTable']}.{item['sourceColumn']}"
                        " 在多个来源中同名，无法确定目标数据源"
                    )
                mapping_source_key = next(iter(candidates), None)
            if mapping_source_key is None:
                raise _invalid(f"无法确定映射 {item['sourceTable']}.{item['sourceColumn']} 的来源数据源")
            if (mapping_source_key, item["sourceTable"]) not in table_ids:
                raise BundleError(
                    f"目标数据源中找不到表 {item['sourceTable']}（来源 {mapping_source_key}），模型包未导入。",
                    status=409,
                )
            if (
                item["sourceColumn"]
                and (mapping_source_key, item["sourceTable"], item["sourceColumn"]) not in column_ids
            ):
                raise BundleError(
                    f"目标表 {item['sourceTable']} 中找不到字段 {item['sourceColumn']}，模型包未导入。",
                    status=409,
                )
            if item["mappingType"] == MAPPING_TABLE_TO_OBJECT:
                source_ref = f"table:{item['sourceTable']}"
                target_ref = f"business_object:{object_ids[item['targetObjectCode']]}"
            elif item["mappingType"] == "column_to_attribute":
                source_ref = f"table:{item['sourceTable']}.column:{item['sourceColumn']}"
                target_ref = (
                    f"business_object:{object_ids[item['targetObjectCode']]}"
                    f".attribute:{attribute_ids[(item['targetObjectCode'], item['targetAttributeCode'])]}"
                )
            else:
                source_ref = f"{item['sourceTable']}.{item['sourceColumn']}"
                target_ref = item["stateName"]
            conn.execute(
                """
                insert into semantic_mapping (
                    ontology_id, mapping_type, source_ref, target_ref, confidence,
                    status, evidence
                ) values (?, ?, ?, ?, ?, 'pending', ?)
                """,
                (
                    ontology_id,
                    item["mappingType"],
                    source_ref,
                    target_ref,
                    item["confidence"],
                    append_review_note(item["evidence"], "由模型包导入，需按目标数据源重新审核。"),
                ),
            )

        package_tables = {"cross_object_aggregate", "business_event_type", "ontology_axiom"}
        package_tables.update({"cross_source_link", "workflow_definition", "permission_policy", "permission_role"})
        package_tables.add("knowledge_document")
        if full_model:
            missing_tables = sorted(name for name in package_tables if not table_exists(conn, name))
            if missing_tables:
                raise BundleError("目标平台缺少完整模型包所需的功能表: " + "、".join(missing_tables), status=409)

        for item in normalized_aggregates:
            resolved_aggregate: AggregateSpec = item["spec"]
            target_source_key = item["targetSourceKey"]
            target_source_id = 0
            if target_source_key:
                target_source_id = source_bindings[target_source_key]
                if (target_source_key, resolved_aggregate.target_table) not in table_ids:
                    raise BundleError(
                        f"目标数据源中找不到聚合表 {resolved_aggregate.target_table}"
                        f"（来源 {target_source_key}），模型包未导入。",
                        status=409,
                    )
            conn.execute(
                """
                insert into cross_object_aggregate (
                    ontology_id, scope_object_code, name, function, target_table,
                    target_column, group_column, value_column, exclude_self,
                    self_column, filter_column, filter_value, description,
                    target_data_source_id
                ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ontology_id,
                    item["scopeObjectCode"],
                    resolved_aggregate.name,
                    resolved_aggregate.function,
                    resolved_aggregate.target_table,
                    resolved_aggregate.target_column,
                    resolved_aggregate.group_column,
                    resolved_aggregate.value_column,
                    1 if resolved_aggregate.exclude_self else 0,
                    resolved_aggregate.self_column,
                    resolved_aggregate.filter_column,
                    resolved_aggregate.filter_value,
                    item["description"],
                    target_source_id,
                ),
            )

        for item in normalized_cross_source:
            link: CrossSourceLink = item["link"]
            source_key = item["secondarySourceKey"]
            secondary_source_id = source_bindings[source_key]
            if (source_key, link.secondary_table) not in table_ids:
                raise BundleError(
                    f"目标数据源中找不到跨源表 {link.secondary_table}（来源 {source_key}），模型包未导入。",
                    status=409,
                )
            resolved_link = CrossSourceLink(
                name=link.name,
                primary_object_code=link.primary_object_code,
                secondary_data_source_id=secondary_source_id,
                secondary_table=link.secondary_table,
                match_keys=link.match_keys,
                prefix=link.prefix,
                merge_strategy=link.merge_strategy,
                require_unique=link.require_unique,
                description=link.description,
            ).validate()
            conn.execute(
                """
                insert into cross_source_link (
                    ontology_id, name, primary_object_code, secondary_data_source_id,
                    secondary_table, match_keys, prefix, merge_strategy,
                    require_unique, description
                ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ontology_id,
                    resolved_link.name,
                    resolved_link.primary_object_code,
                    resolved_link.secondary_data_source_id,
                    resolved_link.secondary_table,
                    json.dumps([key.to_json() for key in resolved_link.match_keys], ensure_ascii=False),
                    resolved_link.prefix,
                    resolved_link.merge_strategy,
                    1 if resolved_link.require_unique else 0,
                    resolved_link.description,
                ),
            )

        for item in normalized_event_types:
            conn.execute(
                """
                insert into business_event_type (
                    ontology_id, object_code, code, name, category, payload_fields, description
                ) values (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ontology_id,
                    item["objectCode"],
                    item["code"],
                    item["name"],
                    item["category"],
                    json.dumps(item["payloadFields"], ensure_ascii=False),
                    item["description"],
                ),
            )

        for item in normalized_axioms:
            conn.execute(
                "insert into ontology_axiom (ontology_id, code, kind, subject, object, note) values (?, ?, ?, ?, ?, ?)",
                (
                    ontology_id,
                    item["code"],
                    item["kind"],
                    item["subject"],
                    item["object"],
                    item["note"],
                ),
            )
        if normalized_axioms:
            axiom_check = check_axioms_in_connection(conn, ontology_id)
            if not axiom_check["satisfied"]:
                detail = "；".join(item["detail"] for item in axiom_check["violations"])
                raise BundleError(f"导入后的模型违反公理: {detail}")

        for workflow in normalized_workflows:
            conn.execute(
                """
                insert into workflow_definition (
                    ontology_id, object_code, name, description, initial_state, status
                ) values (?, ?, ?, ?, ?, ?)
                """,
                (
                    ontology_id,
                    workflow["objectCode"],
                    workflow["name"],
                    workflow["description"],
                    workflow["initialState"],
                    workflow["status"],
                ),
            )
            workflow_id = last_insert_id(conn)
            for state in workflow["states"]:
                conn.execute(
                    """
                    insert into workflow_state (
                        workflow_id, code, name, description, is_terminal, color, sort_order
                    ) values (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        workflow_id,
                        state["code"],
                        state["name"],
                        state["description"],
                        1 if state["terminal"] else 0,
                        state["color"],
                        state["sortOrder"],
                    ),
                )
            for transition in workflow["transitions"]:
                conn.execute(
                    """
                    insert into workflow_transition (
                        workflow_id, from_state, to_state, action_code, name,
                        guard_expression, requires_review, review_role, sort_order
                    ) values (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        workflow_id,
                        transition["fromState"],
                        transition["toState"],
                        transition["actionCode"],
                        transition["name"],
                        transition["guardExpression"],
                        1 if transition["requiresReview"] else 0,
                        transition["reviewRole"],
                        transition["sortOrder"],
                    ),
                )

        for policy in normalized_policies:
            role = conn.execute("select id from permission_role where code = ?", (policy["roleCode"],)).fetchone()
            if role is None:
                raise BundleError(f"目标环境缺少权限角色 {policy['roleCode']}，模型包未导入。", status=409)
            conn.execute(
                """
                insert into permission_policy (
                    role_id, object_code, can_read, can_write, can_execute, can_delete,
                    filter_expression, description, ontology_id
                ) values (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(role["id"]),
                    policy["objectCode"],
                    1 if policy["canRead"] else 0,
                    1 if policy["canWrite"] else 0,
                    1 if policy["canExecute"] else 0,
                    1 if policy["canDelete"] else 0,
                    policy["filterExpression"],
                    policy["description"],
                    ontology_id,
                ),
            )

        for document in normalized_documents:
            conn.execute(
                """
                insert into knowledge_document (
                    ontology_id, title, source_name, content_hash, chunk_count, status, uploaded_by
                ) values (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ontology_id,
                    document["title"],
                    document["sourceName"],
                    document["contentHash"],
                    document["chunkCount"],
                    document["status"],
                    document["uploadedBy"],
                ),
            )
            document_id = last_insert_id(conn)
            for entry in document["entries"]:
                conn.execute(
                    """
                    insert into knowledge_entry (
                        document_id, ontology_id, ordinal, citation, heading, content,
                        object_code, rule_code, status, reviewer, reviewed_at, token_summary
                    ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        document_id,
                        ontology_id,
                        entry["ordinal"],
                        entry["citation"],
                        entry["heading"],
                        entry["content"],
                        entry["objectCode"],
                        entry["ruleCode"],
                        entry["status"],
                        entry["reviewer"],
                        entry["reviewedAt"],
                        entry["tokenSummary"],
                    ),
                )

        counts = {
            "sources": len(source_keys),
            "objects": len(normalized_objects),
            "attributes": len(normalized_attributes),
            "valueTypes": len(normalized_value_types),
            "metrics": len(normalized_metrics),
            "operationTypes": len(normalized_operations),
            "relations": len(normalized_relations),
            "rules": len(normalized_rules),
            "mappings": len(normalized_mappings),
            "axioms": len(normalized_axioms),
            "eventTypes": len(normalized_event_types),
            "aggregates": len(normalized_aggregates),
            "crossSourceLinks": len(normalized_cross_source),
            "workflows": len(normalized_workflows),
            "permissionPolicies": len(normalized_policies),
            "knowledgeDocuments": len(normalized_documents),
            "knowledgeEntries": sum(len(item["entries"]) for item in normalized_documents),
        }
        conn.execute(
            "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
            (
                actor,
                "import_ontology_bundle",
                "ontology",
                str(ontology_id),
                json.dumps(
                    {
                        "name": target_name,
                        "version": version,
                        "sourceBundleOntology": metadata.get("version"),
                        **counts,
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        return {
            "ontologyId": ontology_id,
            "name": target_name,
            "domain": target_domain,
            "version": version,
            "status": "draft",
            "counts": counts,
            "sourceBindings": source_bindings,
            "warnings": warnings,
        }
