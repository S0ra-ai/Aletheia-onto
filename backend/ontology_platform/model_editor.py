"""Transactional authoring of draft objects, attributes and relations.

These operations change declarations, never rows in the source system. Codes and
attribute ownership are stable identities; changing a binding invalidates its review.
Deletes refuse dependencies rather than silently cascading through a business model.
"""

from __future__ import annotations

import json
import re
from typing import Any

from .context import PlatformDb
from .database import connect, last_insert_id
from .ontology import summarize_ontology
from .relations import CARDINALITY_LABELS, KIND_LABELS
from .schema import dialect_of, quote_identifier, referencing_columns, table_exists
from .value_types import ValueTypeError, ensure_attribute_value_type

__all__ = [
    "ModelEditError",
    "auto_match_object_mappings",
    "delete_model_element",
    "model_catalog",
    "save_model_element",
]

_TABLES = {"objects": "business_object", "attributes": "business_attribute", "relations": "business_relation"}
_DATA_TYPES = {"text", "string", "integer", "number", "boolean", "date", "datetime", "json"}
_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


class ModelEditError(ValueError):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def _draft(conn: Any, ontology_id: int) -> None:
    # Serialize against publication before checking the status, including on SQLite
    # where a plain SELECT would not begin a write transaction.
    conn.execute("update ontology set status = status where id = ? and status = 'draft'", (ontology_id,))
    row = conn.execute("select status from ontology where id = ?", (ontology_id,)).fetchone()
    if row is None:
        raise ModelEditError(f"本体不存在: {ontology_id}", 404)
    if row["status"] != "draft":
        raise ModelEditError("模型编辑要求草案版本，请先派生新版本。", 409)


def _element(conn: Any, ontology_id: int, kind: str, element_id: int) -> dict[str, Any]:
    if kind == "attributes":
        row = conn.execute(
            "select a.* from business_attribute a join business_object o on o.id = a.object_id "
            "where a.id = ? and o.ontology_id = ?",
            (element_id, ontology_id),
        ).fetchone()
    else:
        row = conn.execute(
            f"select * from {_TABLES[kind]} where id = ? and ontology_id = ?", (element_id, ontology_id)
        ).fetchone()
    if row is None:
        raise ModelEditError(f"模型项不存在: {kind}/{element_id}", 404)
    return dict(row)


def model_catalog(platform_db: PlatformDb, ontology_id: int) -> dict[str, Any]:
    """Scanned source choices, without connection strings or sample values."""
    with connect(platform_db) as conn:
        if conn.execute("select id from ontology where id = ?", (ontology_id,)).fetchone() is None:
            raise ModelEditError(f"本体不存在: {ontology_id}", 404)
        tables = [
            dict(row)
            for row in conn.execute(
                "select st.id, st.table_name as name, st.primary_key as primaryKey, ds.name as source "
                "from source_table st join data_source ds on ds.id = st.data_source_id order by ds.id, st.id"
            ).fetchall()
        ]
        for table in tables:
            table["columns"] = [
                dict(row)
                for row in conn.execute(
                    "select id, column_name as name, data_type as dataType from source_column "
                    "where source_table_id = ? order by ordinal",
                    (table["id"],),
                ).fetchall()
            ]
    return {
        "tables": tables,
        "dataTypes": sorted(_DATA_TYPES),
        "cardinalities": list(CARDINALITY_LABELS),
        "relationKinds": list(KIND_LABELS),
    }


def auto_match_object_mappings(
    platform_db: PlatformDb,
    ontology_id: int,
    object_code: str,
    *,
    actor: str,
) -> dict[str, Any]:
    """Create pending column-to-attribute mappings for identical names.

    This is the object-level counterpart of the inference performed while drafting. It is
    deliberately narrow: only a source column whose name equals the attribute code (or the
    column the attribute is already bound to) is matched. A fuzzy guess would create mappings
    a reviewer has to disprove, which is slower than no mapping at all. Every created row is
    ``pending`` and therefore still gates publication.
    """
    with connect(platform_db) as conn:
        _draft(conn, ontology_id)
        owner = conn.execute(
            "select * from business_object where ontology_id = ? and code = ?",
            (ontology_id, object_code),
        ).fetchone()
        if owner is None:
            raise ModelEditError(f"业务对象不存在: {object_code}", 404)
        table = conn.execute(
            "select * from source_table where id = ?",
            (owner["source_table_id"],),
        ).fetchone()
        if table is None:
            raise ModelEditError(f"业务对象未绑定来源表: {object_code}")
        columns = [
            dict(row)
            for row in conn.execute(
                "select id, column_name, data_type from source_column where source_table_id = ? order by ordinal",
                (table["id"],),
            ).fetchall()
        ]
        attributes = [
            dict(row)
            for row in conn.execute(
                "select id, code, source_column_id, derived_expression from business_attribute "
                "where object_id = ? order by code",
                (owner["id"],),
            ).fetchall()
        ]
        mapped_targets = {
            row["target_ref"]
            for row in conn.execute(
                "select target_ref from semantic_mapping where ontology_id = ? and mapping_type = 'column_to_attribute'",
                (ontology_id,),
            ).fetchall()
        }
        by_name = {str(column["column_name"]).lower(): column for column in columns}
        by_id = {int(column["id"]): column for column in columns}
        matched: list[dict[str, Any]] = []
        unmatched: list[str] = []
        for attribute in attributes:
            if attribute["derived_expression"]:
                continue
            target_ref = f"business_object:{owner['id']}.attribute:{attribute['id']}"
            if target_ref in mapped_targets:
                continue
            column = None
            if attribute.get("source_column_id"):
                column = by_id.get(int(attribute["source_column_id"]))
            if column is None:
                column = by_name.get(str(attribute["code"]).lower())
            if column is None:
                unmatched.append(str(attribute["code"]))
                continue
            source_ref = f"table:{table['table_name']}.column:{column['column_name']}"
            _mapping(conn, ontology_id, target_ref, source_ref, "column_to_attribute")
            matched.append(
                {
                    "attributeCode": attribute["code"],
                    "sourceColumn": column["column_name"],
                }
            )
        conn.execute(
            "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
            (
                actor,
                "auto_match_object_mappings",
                "business_object",
                str(owner["id"]),
                json.dumps(
                    {
                        "ontologyId": ontology_id,
                        "objectCode": object_code,
                        "created": len(matched),
                        "unmatched": unmatched,
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        return {
            "ontologyId": ontology_id,
            "objectCode": object_code,
            "sourceTable": table["table_name"],
            "created": len(matched),
            "matched": matched,
            "unmatchedAttributes": unmatched,
        }


def _bound_table(conn: Any, table_id: int) -> dict[str, Any]:
    row = conn.execute("select * from source_table where id = ?", (table_id,)).fetchone()
    if row is None:
        raise ModelEditError(f"模型来源绑定不合法: source_table:{table_id}")
    return dict(row)


def _mapping(conn: Any, ontology_id: int, target: str, source: str, kind: str) -> None:
    """New or modified meanings must pass review again, including value mappings."""
    mappings = conn.execute(
        "select id from semantic_mapping where ontology_id = ? and target_ref = ?", (ontology_id, target)
    ).fetchall()
    if mappings:
        conn.execute(
            "update semantic_mapping set status = 'pending', reviewer = '', reviewed_at = null "
            "where ontology_id = ? and target_ref = ?",
            (ontology_id, target),
        )
        conn.execute(
            "update semantic_mapping set source_ref = ? where ontology_id = ? and target_ref = ? and mapping_type = ?",
            (source, ontology_id, target, kind),
        )
    else:
        conn.execute(
            "insert into semantic_mapping "
            "(ontology_id, mapping_type, source_ref, target_ref, confidence, status, evidence) "
            "values (?, ?, ?, ?, 1, 'pending', 'manual declaration')",
            (ontology_id, kind, source, target),
        )


def _audit(conn: Any, actor: str, action: str, kind: str, element_id: int, before: Any, after: Any) -> None:
    conn.execute(
        "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
        (
            actor,
            action,
            _TABLES[kind],
            str(element_id),
            json.dumps({"before": before, "after": after}, ensure_ascii=False, default=str),
        ),
    )


def save_model_element(
    platform_db: PlatformDb,
    ontology_id: int,
    kind: str,
    values: dict[str, Any],
    *,
    element_id: int | None = None,
    actor: str,
) -> dict[str, Any]:
    """Create or replace a declaration; identities stay fixed on update."""
    table = _TABLES[kind]
    code, name = str(values["code"]).strip(), str(values["name"]).strip()
    if not _IDENTIFIER.fullmatch(code):
        raise ModelEditError("模型编码需为字母或下划线开头的标识符，最长 64 字符。")
    if not name:
        raise ModelEditError("模型名称不能为空。")
    with connect(platform_db) as conn:
        _draft(conn, ontology_id)
        before = _element(conn, ontology_id, kind, element_id) if element_id is not None else None
        if before and before["code"] != code:
            raise ModelEditError("模型标识不可修改，请新建模型项。", 409)
        fields: dict[str, Any] = {"code": code, "name": name}
        source, target, mapping_kind = "", "", ""
        if kind == "objects":
            bound = _bound_table(conn, int(values["sourceTableId"]))
            fields.update(
                ontology_id=ontology_id,
                source_table_id=bound["id"],
                description=values.get("description", ""),
            )
            if (
                before
                and before["source_table_id"] != bound["id"]
                and (
                    before["resolver_spec"]
                    or conn.execute("select id from business_attribute where object_id = ?", (element_id,)).fetchone()
                )
            ):
                references = "attributes/resolver"
                raise ModelEditError(f"模型项仍被依赖: {references}", 409)
            source, mapping_kind = f"table:{bound['table_name']}", "table_to_object"
        elif kind == "attributes":
            owner = _element(conn, ontology_id, "objects", int(values["objectId"]))
            if before and (before["object_id"] != owner["id"] or before["derived_expression"]):
                raise ModelEditError("模型标识不可修改，请新建模型项。", 409)
            column_id = int(values["sourceColumnId"])
            column = conn.execute(
                "select * from source_column where id = ? and source_table_id = ?",
                (column_id, owner["source_table_id"]),
            ).fetchone()
            if column is None:
                raise ModelEditError(f"模型来源绑定不合法: source_column:{column_id}")
            collision = conn.execute(
                "select id from source_column where source_table_id = ? and column_name = ? and id <> ?",
                (owner["source_table_id"], code, column_id),
            ).fetchone()
            if collision:
                raise ModelEditError(f"模型属性编码与来源字段冲突: {code}")
            data_type = values["dataType"]
            if data_type not in _DATA_TYPES:
                raise ModelEditError(f"模型类型不支持: {data_type}")
            try:
                value_type_code = ensure_attribute_value_type(
                    conn,
                    ontology_id,
                    data_type,
                    values.get("valueTypeCode"),
                )
            except ValueTypeError as error:
                raise ModelEditError(str(error)) from error
            fields.update(
                object_id=owner["id"],
                source_column_id=column_id,
                data_type=data_type,
                required=int(values.get("required", False)),
                value_type_code=value_type_code,
            )
            bound = _bound_table(conn, owner["source_table_id"])
            source = f"table:{bound['table_name']}.column:{column['column_name']}"
            mapping_kind = "column_to_attribute"
        else:
            source_object = _element(conn, ontology_id, "objects", int(values["sourceObjectId"]))
            target_object = _element(conn, ontology_id, "objects", int(values["targetObjectId"]))
            cardinality, relation_kind = values["cardinality"], values["relationKind"]
            if cardinality not in CARDINALITY_LABELS or relation_kind not in KIND_LABELS:
                invalid_type = f"{cardinality}/{relation_kind}"
                raise ModelEditError(f"模型类型不支持: {invalid_type}")
            fields.update(
                ontology_id=ontology_id,
                source_object_id=source_object["id"],
                target_object_id=target_object["id"],
                cardinality=cardinality,
                relation_kind=relation_kind,
                relation_type=relation_kind,
                optional=int(values.get("optional", True)),
                inference_reason="manual declaration",
            )
            if before and (before["source_foreign_key_id"] or before["junction_table"]):
                # A manually changed declaration must not retain contradictory inferred provenance.
                fields.update(
                    source_foreign_key_id=None, junction_table="", junction_source_column="", junction_target_column=""
                )

        scope_column = "object_id" if kind == "attributes" else "ontology_id"
        duplicate = conn.execute(
            f"select id from {table} where {scope_column} = ? and code = ?",
            (fields[scope_column], code),
        ).fetchone()
        if duplicate and (before is None or duplicate["id"] != element_id):
            raise ModelEditError(f"模型项已存在: {code}", 409)
        columns = list(fields)
        if element_id is None:
            conn.execute(
                f"insert into {table} ({', '.join(columns)}) values ({', '.join('?' for _ in columns)})",
                tuple(fields.values()),
            )
            element_id = last_insert_id(conn)
        else:
            conn.execute(
                f"update {table} set {', '.join(f'{column} = ?' for column in columns)} where id = ?",
                (*fields.values(), element_id),
            )
        if mapping_kind:
            target = (
                f"business_object:{element_id}"
                if kind == "objects"
                else f"business_object:{fields['object_id']}.attribute:{element_id}"
            )
            _mapping(conn, ontology_id, target, source, mapping_kind)
        _audit(conn, actor, "save_model_element", kind, element_id, before, fields)
        return summarize_ontology(conn, ontology_id)


def _dependencies(conn: Any, ontology_id: int, kind: str, row: dict[str, Any]) -> list[str]:
    """Inspect FK references plus declarations whose references are semantic codes."""
    found = []
    dialect = dialect_of(conn.raw())
    for table, column in referencing_columns(conn.raw(), _TABLES[kind]):
        if conn.execute(
            f"select 1 from {quote_identifier(table, dialect)} where {quote_identifier(column, dialect)} = ?",
            (row["id"],),
        ).fetchone():
            found.append(f"{table}.{column}")
    codes = {row["code"]}
    if kind == "attributes" and row["source_column_id"]:
        source = conn.execute(
            "select column_name from source_column where id = ?", (row["source_column_id"],)
        ).fetchone()
        if source:
            codes.add(source["column_name"])
    # Stable codes can occur in expressions and axiom subjects.
    # Token matching prevents `id` from matching `customer_id`.
    token = re.compile(rf"(?<![A-Za-z0-9_])(?:{'|'.join(re.escape(code) for code in codes)})(?![A-Za-z0-9_])")
    for table, columns in {
        "business_rule": ("scope_object_code", "expression"),
        "business_attribute": ("derived_expression",),
        "business_object": ("parent_object_code",),
        "ontology_axiom": ("subject", "object"),
        "cross_object_aggregate": ("scope_object_code",),
        "cross_source_link": ("primary_object_code",),
        "workflow_definition": ("object_code",),
        "permission_policy": ("object_code",),
        "business_event_type": ("object_code",),
        "business_event": ("object_code",),
        "attribute_version": ("object_code", "attribute_code"),
        "knowledge_entry": ("object_code",),
    }.items():
        if not table_exists(conn.raw(), table):
            continue
        if kind != "objects" and table not in {
            "business_rule",
            "business_attribute",
            "ontology_axiom",
            "attribute_version",
        }:
            continue
        if table == "business_attribute":
            rows = conn.execute(
                "select a.* from business_attribute a join business_object o on o.id = a.object_id "
                "where o.ontology_id = ?",
                (ontology_id,),
            ).fetchall()
        else:
            # Ontology 0 is a wildcard policy and therefore also a dependency.
            scope = "ontology_id in (?, 0)" if table == "permission_policy" else "ontology_id = ?"
            rows = conn.execute(f"select * from {table} where {scope}", (ontology_id,)).fetchall()
        if any(
            token.search(str(item[column] or ""))
            for item in rows
            if not (table == _TABLES[kind] and item["id"] == row["id"])
            for column in columns
        ):
            found.append(table)
    return sorted(set(found))


def delete_model_element(
    platform_db: PlatformDb, ontology_id: int, kind: str, element_id: int, *, actor: str
) -> dict[str, Any]:
    with connect(platform_db) as conn:
        _draft(conn, ontology_id)
        before = _element(conn, ontology_id, kind, element_id)
        dependencies = _dependencies(conn, ontology_id, kind, before)
        if dependencies:
            raise ModelEditError(f"模型项仍被依赖: {', '.join(dependencies)}", 409)
        if kind != "relations":
            target = (
                f"business_object:{element_id}"
                if kind == "objects"
                else f"business_object:{before['object_id']}.attribute:{element_id}"
            )
            conn.execute("delete from semantic_mapping where ontology_id = ? and target_ref = ?", (ontology_id, target))
        conn.execute(f"delete from {_TABLES[kind]} where id = ?", (element_id,))
        _audit(conn, actor, "delete_model_element", kind, element_id, before, None)
        return summarize_ontology(conn, ontology_id)
