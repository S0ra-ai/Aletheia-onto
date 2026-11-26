"""Read-only comparison of versioned declarations by their business identities.

Database IDs change on derivation. Review resets also change without changing a
declaration, so they are reported separately. Runtime records and global policies
do not belong to either version and are never included.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from contextlib import suppress
from typing import Any

from .config import clamp_page_size
from .context import PlatformDb
from .database import connect
from .events import workflow_event_type
from .pagination import page_block
from .schema import dialect_of, table_exists

__all__ = ["compare_ontology_versions"]

# Explicit allowlists keep storage/provenance columns out of the comparison.
# In particular, object status is reset on derivation; rule status affects execution.
_OBJECT = "code name description source_table_id resolver_spec parent_object_code"
_ATTRIBUTE = "code name data_type required source_column_id derived_expression unit"
_RELATION = (
    "code name relation_type source_foreign_key_id cardinality relation_kind optional "
    "inference_reason junction_table junction_source_column junction_target_column"
)
_EVENT = "object_code code name category payload_fields description"
_RULE = (
    "code name rule_type scope_object_code expression severity natural_language status "
    "priority category effective_start effective_end depends_on overrides"
)
_METRIC = "code name description object_code aggregation measure_attribute_code dimensions filter_expression"
_OPERATION = (
    "code name description object_code operation_type input_attributes output_attributes "
    "precondition_expression requires_review review_role enabled"
)
_FLAT = (
    ("rules", "business_rule", ("code",), _RULE),
    (
        "aggregates",
        "cross_object_aggregate",
        ("scope_object_code", "name"),
        "scope_object_code name function target_table target_column group_column value_column "
        "exclude_self self_column filter_column filter_value description target_data_source_id",
    ),
    ("axioms", "ontology_axiom", ("code",), "code kind subject object note"),
    (
        "crossSourceLinks",
        "cross_source_link",
        ("name",),
        "name primary_object_code secondary_data_source_id secondary_table match_keys "
        "prefix merge_strategy require_unique description",
    ),
    (
        "permissionPolicies",
        "permission_policy",
        ("role_id", "object_code"),
        "role_id object_code can_read can_write can_execute can_delete filter_expression description",
    ),
)
_JSON_FIELDS = {
    "resolver_spec",
    "depends_on",
    "payload_fields",
    "match_keys",
    "dimensions",
    "input_attributes",
    "output_attributes",
}
_TARGET = re.compile(r"business_object:(\d+)(?:\.attribute:(\d+))?")
_KINDS = (
    "ontology",
    "objects",
    "attributes",
    "relations",
    "mappings",
    "rules",
    "aggregates",
    "axioms",
    "eventTypes",
    "crossSourceLinks",
    "workflows",
    "workflowStates",
    "workflowTransitions",
    "knowledgeDocuments",
    "knowledgeEntries",
    "permissionPolicies",
    "metrics",
    "operationTypes",
)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def _camel(value: str) -> str:
    first, *rest = value.split("_")
    return first + "".join(part.title() for part in rest)


def _fields(row: dict[str, Any], columns: str) -> dict[str, Any]:
    result = {}
    for column in columns.split():
        value = row.get(column)
        if column in _JSON_FIELDS and value:
            # Preserve invalid JSON too, so the comparison can expose it.
            with suppress(ValueError, TypeError):
                value = json.loads(value)
        result[_camel(column)] = value
    return json.loads(_json(result))


def _rows(conn: Any, table: str, column: str, value: int) -> list[dict[str, Any]]:
    if not table_exists(conn, table):
        return []
    return [dict(row) for row in conn.execute(f"select * from {table} where {column} = ? order by id", (value,))]


class _Snapshot:
    def __init__(self) -> None:
        self.declarations: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        self.reviews: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)

    def add(self, kind: str, identity: list[Any], fields: dict[str, Any], *, review: bool = False) -> None:
        records = self.reviews if review else self.declarations
        records[(kind, _json(identity))].append(fields)


def _snapshot(conn: Any, ontology: dict[str, Any], *, include_permissions: bool) -> _Snapshot:
    oid = int(ontology["id"])
    snapshot = _Snapshot()
    snapshot.add("ontology", [], _fields(ontology, "name domain"))
    objects = _rows(conn, "business_object", "ontology_id", oid)
    codes = {row["id"]: row["code"] for row in objects}
    attributes = [
        dict(row)
        for row in conn.execute(
            "select a.* from business_attribute a join business_object o on o.id = a.object_id "
            "where o.ontology_id = ? order by a.id",
            (oid,),
        )
    ]
    attribute_codes = {row["id"]: row["code"] for row in attributes}
    for row in objects:
        snapshot.add("objects", [row["code"]], _fields(row, _OBJECT))
    for row in attributes:
        owner = codes[row["object_id"]]
        snapshot.add("attributes", [owner, row["code"]], {"objectCode": owner, **_fields(row, _ATTRIBUTE)})
    for row in _rows(conn, "business_relation", "ontology_id", oid):
        snapshot.add(
            "relations",
            [row["code"]],
            {
                **_fields(row, _RELATION),
                "sourceObjectCode": codes.get(row["source_object_id"], row["source_object_id"]),
                "targetObjectCode": codes.get(row["target_object_id"], row["target_object_id"]),
            },
        )
    for kind, table, identity_columns, column_names in _FLAT:
        if kind == "permissionPolicies" and not include_permissions:
            continue
        for row in _rows(conn, table, "ontology_id", oid):
            snapshot.add(kind, [row.get(column) for column in identity_columns], _fields(row, column_names))
    for row in _rows(conn, "business_metric", "ontology_id", oid):
        snapshot.add("metrics", [row["code"]], _fields(row, _METRIC))
        snapshot.add(
            "metrics",
            [row["code"]],
            {"status": row["status"], "certificationNote": row["certification_note"]},
            review=True,
        )
    for row in _rows(conn, "business_operation", "ontology_id", oid):
        snapshot.add("operationTypes", [row["code"]], _fields(row, _OPERATION))

    for row in _rows(conn, "semantic_mapping", "ontology_id", oid):
        target: Any = row["target_ref"]
        match = _TARGET.fullmatch(target) if row["mapping_type"] in {"table_to_object", "column_to_attribute"} else None
        if match:
            target = {"objectCode": codes.get(int(match[1]), f"business_object:{match[1]}")}
            if match[2]:
                target["attributeCode"] = attribute_codes.get(int(match[2]), f"attribute:{match[2]}")
        identity = [row["mapping_type"], target]
        fields = {"mappingType": row["mapping_type"], "sourceRef": row["source_ref"], "target": target}
        if row["mapping_type"] == "value_to_state":
            try:
                evidence = json.loads(row["evidence"])
            except (TypeError, ValueError):
                evidence = {}
            value = evidence.get("sourceValue") if isinstance(evidence, dict) else None
            fields["sourceValue"] = value
            identity = [row["mapping_type"], row["source_ref"], value]
        snapshot.add("mappings", identity, {**fields, "confidence": row["confidence"]})
        snapshot.add("mappings", identity, {"status": row["status"]}, review=True)

    event_types = {
        (row["object_code"], row["code"]): _fields(row, _EVENT)
        for row in _rows(conn, "business_event_type", "ontology_id", oid)
    }
    implicit_events: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in _rows(conn, "workflow_definition", "ontology_id", oid):
        owner = row["object_code"]
        workflow_events = [workflow_event_type(owner, "init")]
        snapshot.add("workflows", [owner], _fields(row, "object_code name description initial_state status"))
        for state in _rows(conn, "workflow_state", "workflow_id", row["id"]):
            snapshot.add(
                "workflowStates",
                [owner, state["code"]],
                {"objectCode": owner, **_fields(state, "code name description is_terminal color sort_order")},
            )
        for transition in _rows(conn, "workflow_transition", "workflow_id", row["id"]):
            workflow_events.append(workflow_event_type(owner, transition["action_code"], transition["name"]))
            snapshot.add(
                "workflowTransitions",
                [owner, transition["from_state"], transition["action_code"]],
                {
                    "objectCode": owner,
                    **_fields(
                        transition,
                        "from_state to_state action_code name guard_expression requires_review review_role sort_order",
                    ),
                },
            )
        for event in workflow_events:
            implicit_events[(owner, event.code)].append(
                {
                    "objectCode": owner,
                    "code": event.code,
                    "name": event.name,
                    "category": event.category,
                    "payloadFields": event.payload_fields,
                    "description": event.description,
                },
            )
    # Several states can use the same action code with different labels. Its
    # first runtime occurrence must not determine the version comparison.
    for event_identity, candidates in implicit_events.items():
        if event_identity not in event_types or event_types[event_identity] in candidates:
            event_types[event_identity] = min(candidates, key=_json)
        # An explicitly customized event type still takes precedence.
    for event_identity, event_fields in event_types.items():
        snapshot.add("eventTypes", list(event_identity), event_fields)
    for row in _rows(conn, "knowledge_document", "ontology_id", oid):
        identity = [row["content_hash"]]
        snapshot.add("knowledgeDocuments", identity, _fields(row, "title source_name content_hash chunk_count"))
        snapshot.add("knowledgeDocuments", identity, {"status": row["status"]}, review=True)
        for entry in _rows(conn, "knowledge_entry", "document_id", row["id"]):
            key = [*identity, entry["ordinal"]]
            snapshot.add(
                "knowledgeEntries", key, _fields(entry, "ordinal citation heading content object_code rule_code")
            )
            snapshot.add("knowledgeEntries", key, {"status": entry["status"]}, review=True)
    return snapshot


def _changes(
    before: dict[tuple[str, str], list[dict[str, Any]]],
    after: dict[tuple[str, str], list[dict[str, Any]]],
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    items = []
    counts = {"added": 0, "removed": 0, "modified": 0, "unchanged": 0}
    for kind, identity in sorted(before.keys() | after.keys()):
        # Keep duplicates instead of overwriting them, including repeated legacy mappings.
        left_counts = Counter(_json(record) for record in before.get((kind, identity), []))
        right_counts = Counter(_json(record) for record in after.get((kind, identity), []))
        counts["unchanged"] += sum((left_counts & right_counts).values())
        left = [json.loads(record) for record in sorted((left_counts - right_counts).elements())]
        right = [json.loads(record) for record in sorted((right_counts - left_counts).elements())]
        for index in range(max(len(left), len(right))):
            old = left[index] if index < len(left) else None
            new = right[index] if index < len(right) else None
            change = "added" if old is None else "removed" if new is None else "modified"
            fields = sorted(
                key
                for key in (old or {}).keys() | (new or {}).keys()
                if old is None or new is None or old.get(key) != new.get(key)
            )
            counts[change] += 1
            items.append(
                {
                    "id": f"{kind}:{identity}:{index}",
                    "kind": kind,
                    "identity": json.loads(identity),
                    "change": change,
                    "fields": fields,
                    "before": old,
                    "after": new,
                }
            )
    return items, counts


def compare_ontology_versions(
    platform_db: PlatformDb,
    ontology_id: int,
    base_ontology_id: int,
    *,
    reviews: bool = False,
    include_permissions: bool = False,
    limit: int | None = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """Compare one consistent platform snapshot; never access live source data.

    Callers must authorize permission-policy disclosure separately. The HTTP
    layer only includes it for administrators, like the policies endpoint.
    """
    with connect(platform_db) as conn:
        # PostgreSQL READ COMMITTED would otherwise mix multiple model edits;
        # SQLite SELECTs alone do not start a transaction at all.
        conn.execute(
            {
                "sqlite": "begin",
                "postgresql": "set transaction isolation level repeatable read, read only",
                "mysql": "start transaction with consistent snapshot, read only",
            }[dialect_of(conn)]
        )
        versions = []
        for oid in (base_ontology_id, ontology_id):
            row = conn.execute("select * from ontology where id = ?", (oid,)).fetchone()
            if row is None:
                raise ValueError(f"本体不存在: {oid}")
            versions.append(dict(row))
        base, current = versions
        old = _snapshot(conn, base, include_permissions=include_permissions)
        new = _snapshot(conn, current, include_permissions=include_permissions)
    declarations, declaration_counts = _changes(old.declarations, new.declarations)
    review_changes, review_counts = _changes(old.reviews, new.reviews)
    items = review_changes if reviews else declarations
    page_size = clamp_page_size(limit)
    start = max(0, int(offset or 0))
    page = items[start : start + page_size]
    return {
        "base": _fields(base, "id name domain version status"),
        "target": _fields(current, "id name domain version status"),
        "summary": {"declarations": declaration_counts, "reviews": review_counts},
        "reviews": reviews,
        "permissionsIncluded": include_permissions,
        "kinds": [kind for kind in _KINDS if kind != "permissionPolicies" or include_permissions],
        "items": page,
        "pagination": page_block(limit=page_size, offset=start, total=len(items), returned=len(page)),
    }
