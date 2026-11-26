"""Auditable metric definitions: one agreed way to compute a business number.

An attribute says where a value is stored. A metric says which values, from which rows, are
combined to answer a question: active contracts, total signed amount, average approval time.
Without a declaration, every dashboard and every answer invents its own filter, and two
screens showing different numbers are both "right" while nobody can say why they differ.

## Definitions are versioned; certification is governance

The formula -- object, aggregation, measure, dimensions and filter -- belongs to the ontology
version. It freezes on publication, is copied by derivation and travels in a full-model
bundle. Certification is a separate fact: a reviewer certifies a definition without changing
its shape. That is why certification, deprecation and restoration are allowed on an already
published version, while editing the formula is not. Deriving a new version resets a metric to
``draft``, because a formula copied into a new version has not been certified in that context.

## The filter runs in the same sandbox as rules

The filter expression is not SQL. It is validated by the rule sandbox with the object's
attribute names, so a metric can use the same business vocabulary as a rule and cannot smuggle
in a statement that reads another table, calls a function that was not whitelisted, or bypasses
the platform's permission boundary.
"""

from __future__ import annotations

import json
import re
from typing import Any

from .auth import format_moment, utc_now
from .context import PlatformDb
from .database import connect, last_insert_id
from .model_lifecycle import require_editable_model
from .rule_sandbox import validate_rule_expression
from .schema import SchemaBundle

__all__ = [
    "AGGREGATIONS",
    "MAX_DIMENSIONS",
    "METRIC_STATUSES",
    "SCHEMA",
    "MetricError",
    "certify_metric",
    "create_metric",
    "delete_metric",
    "deprecate_metric",
    "init_metric_schema",
    "list_metrics",
    "metric_row",
    "restore_metric",
    "update_metric",
]

AGGREGATIONS: tuple[str, ...] = ("count", "count_distinct", "sum", "avg", "min", "max")
METRIC_STATUSES: tuple[str, ...] = ("draft", "certified", "deprecated")
MAX_DIMENSIONS = 12

_AGGREGATION_SET = frozenset(AGGREGATIONS)
_STATUS_SET = frozenset(METRIC_STATUSES)
_NUMERIC_TYPES = frozenset({"integer", "number"})
_ORDERED_TYPES = frozenset({"integer", "number", "date", "datetime"})
_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")

SCHEMA = SchemaBundle(
    name="metrics",
    tables=(
        {
            "sqlite": """
            create table if not exists business_metric (
                id integer primary key autoincrement,
                ontology_id integer not null references ontology(id) on delete cascade,
                code text not null,
                name text not null,
                description text not null default '',
                object_code text not null,
                aggregation text not null,
                measure_attribute_code text not null default '',
                dimensions text not null default '[]',
                filter_expression text not null default '',
                status text not null default 'draft',
                certification_note text not null default '',
                certified_by text not null default '',
                certified_at text,
                created_by text not null default '',
                created_at text not null default current_timestamp,
                updated_at text not null default current_timestamp,
                unique(ontology_id, code)
            )""",
            "postgresql": """
            create table if not exists business_metric (
                id serial primary key,
                ontology_id integer not null references ontology(id) on delete cascade,
                code text not null,
                name text not null,
                description text not null default '',
                object_code text not null,
                aggregation text not null,
                measure_attribute_code text not null default '',
                dimensions text not null default '[]',
                filter_expression text not null default '',
                status text not null default 'draft',
                certification_note text not null default '',
                certified_by text not null default '',
                certified_at timestamp,
                created_by text not null default '',
                created_at timestamp not null default current_timestamp,
                updated_at timestamp not null default current_timestamp,
                unique(ontology_id, code)
            )""",
            "mysql": """
            create table if not exists business_metric (
                id integer primary key auto_increment,
                ontology_id integer not null references ontology(id) on delete cascade,
                code varchar(100) not null,
                name varchar(255) not null,
                description text not null default (''),
                object_code varchar(100) not null,
                aggregation varchar(50) not null,
                measure_attribute_code varchar(100) not null default (''),
                dimensions text not null default ('[]'),
                filter_expression varchar(4000) not null default (''),
                status varchar(50) not null default 'draft',
                certification_note text not null default (''),
                certified_by varchar(255) not null default (''),
                certified_at datetime,
                created_by varchar(255) not null default (''),
                created_at datetime not null default current_timestamp,
                updated_at datetime not null default current_timestamp,
                unique key uq_business_metric (ontology_id, code)
            )""",
        },
    ),
    table_names=("business_metric",),
)


class MetricError(ValueError):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def init_metric_schema(conn: Any) -> None:
    SCHEMA.apply(conn)


def _dimension_list(values: Any) -> list[str]:
    if values in (None, ""):
        return []
    if isinstance(values, str):
        try:
            parsed = json.loads(values)
        except json.JSONDecodeError:
            parsed = [part.strip() for part in values.replace("，", ",").split(",") if part.strip()]
    else:
        parsed = values
    if not isinstance(parsed, (list, tuple)):
        raise MetricError("指标维度必须是属性编码数组。")
    result: list[str] = []
    for item in parsed:
        code = str(item or "").strip()
        if not code:
            raise MetricError("指标维度不能为空。")
        if code in result:
            raise MetricError(f"指标维度重复: {code}")
        result.append(code)
    if len(result) > MAX_DIMENSIONS:
        raise MetricError(f"指标维度最多 {MAX_DIMENSIONS} 个。")
    return result


def _object_attributes(conn: Any, ontology_id: int, object_code: str) -> dict[str, dict[str, Any]]:
    rows = conn.execute(
        """
        select ba.code, ba.name, ba.data_type, ba.unit, ba.derived_expression
        from business_attribute ba
        join business_object bo on bo.id = ba.object_id
        where bo.ontology_id = ? and bo.code = ?
        order by ba.code
        """,
        (ontology_id, object_code),
    ).fetchall()
    return {str(row["code"]): dict(row) for row in rows}


def _object_exists(conn: Any, ontology_id: int, object_code: str) -> bool:
    return (
        conn.execute(
            "select id from business_object where ontology_id = ? and code = ?",
            (ontology_id, object_code),
        ).fetchone()
        is not None
    )


def _validate_definition(
    conn: Any,
    ontology_id: int,
    *,
    code: str,
    name: str,
    description: str,
    object_code: str,
    aggregation: str,
    measure_attribute_code: str,
    dimensions: Any,
    filter_expression: str,
) -> dict[str, Any]:
    identifier = str(code or "").strip()
    if not _IDENTIFIER.fullmatch(identifier):
        raise MetricError("指标编码需为字母或下划线开头的标识符，最长 64 字符。")
    label = str(name or "").strip()
    if not label:
        raise MetricError("指标名称不能为空。")
    if len(label) > 255 or _CONTROL.search(label):
        raise MetricError("指标名称最长 255 字符，且不能包含控制字符。")
    summary = str(description or "").strip()
    if len(summary) > 4000 or _CONTROL.search(summary):
        raise MetricError("指标说明最长 4000 字符，且不能包含控制字符。")
    owner = str(object_code or "").strip()
    if not _object_exists(conn, ontology_id, owner):
        raise MetricError(f"指标所属业务对象不存在: {owner}")
    aggregation_value = str(aggregation or "").strip()
    if aggregation_value not in _AGGREGATION_SET:
        raise MetricError(f"指标聚合方式不受支持: {aggregation_value}")
    attributes = _object_attributes(conn, ontology_id, owner)
    measure = str(measure_attribute_code or "").strip()
    if aggregation_value == "count":
        if measure:
            raise MetricError("count 指标不指定度量属性。")
    elif not measure:
        raise MetricError(f"{aggregation_value} 指标必须指定度量属性。")
    if measure and measure not in attributes:
        raise MetricError(f"指标度量属性不存在: {owner}.{measure}")
    measure_type = str(attributes.get(measure, {}).get("data_type") or "").lower()
    if aggregation_value in {"sum", "avg"} and measure_type not in _NUMERIC_TYPES:
        raise MetricError(f"指标度量属性必须是数值类型: {owner}.{measure}")
    if aggregation_value in {"min", "max"} and measure_type not in _ORDERED_TYPES:
        raise MetricError(f"指标度量属性必须是数值或日期类型: {owner}.{measure}")

    dimension_values = _dimension_list(dimensions)
    for dimension in dimension_values:
        if dimension not in attributes:
            raise MetricError(f"指标维度必须是当前对象的属性: {owner}.{dimension}")

    expression = str(filter_expression or "").strip()
    if len(expression) > 4000 or _CONTROL.search(expression):
        raise MetricError("指标过滤表达式最长 4000 字符，且不能包含控制字符。")
    if expression:
        validation = validate_rule_expression(expression, attributes.keys())
        if not validation["valid"]:
            raise MetricError(f"指标过滤表达式不可执行: {validation['error']}")
        unknown = validation.get("unknownNames") or []
        if unknown:
            raise MetricError(f"指标过滤表达式引用了不存在的属性: {'、'.join(unknown)}")

    return {
        "code": identifier,
        "name": label,
        "description": summary,
        "object_code": owner,
        "aggregation": aggregation_value,
        "measure_attribute_code": measure,
        "dimensions": dimension_values,
        "filter_expression": expression,
    }


def _formula(row: Any) -> str:
    aggregation = str(row["aggregation"])
    object_code = str(row["object_code"])
    measure = str(row["measure_attribute_code"] or "")
    if aggregation == "count":
        body = "COUNT(*)"
    elif aggregation == "count_distinct":
        body = f"COUNT(DISTINCT {object_code}.{measure})"
    else:
        body = f"{aggregation.upper()}({object_code}.{measure})"
    dimensions = _dimension_list(row["dimensions"])
    if dimensions:
        body += " BY " + ", ".join(f"{object_code}.{dimension}" for dimension in dimensions)
    expression = str(row["filter_expression"] or "").strip()
    if expression:
        body += f" WHERE {expression}"
    return body


def _row_dict(row: Any) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "ontologyId": int(row["ontology_id"]),
        "code": row["code"],
        "name": row["name"],
        "description": row["description"],
        "objectCode": row["object_code"],
        "aggregation": row["aggregation"],
        "measureAttributeCode": row["measure_attribute_code"] or "",
        "dimensions": _dimension_list(row["dimensions"]),
        "filterExpression": row["filter_expression"] or "",
        "formula": _formula(row),
        "status": row["status"],
        "certificationNote": row["certification_note"] or "",
        "certifiedBy": row["certified_by"] or "",
        "certifiedAt": str(row["certified_at"]) if row["certified_at"] is not None else "",
        "createdBy": row["created_by"] or "",
        "createdAt": str(row["created_at"]),
        "updatedAt": str(row["updated_at"]),
    }


def metric_row(row: Any) -> dict[str, Any]:
    """Public projection for read models that already hold a locked connection."""
    return _row_dict(row)


def _object_options(conn: Any, ontology_id: int) -> list[dict[str, Any]]:
    objects = [
        dict(row)
        for row in conn.execute(
            "select code, name from business_object where ontology_id = ? order by code",
            (ontology_id,),
        ).fetchall()
    ]
    for item in objects:
        item["attributes"] = [
            {
                "code": row["code"],
                "name": row["name"],
                "dataType": row["data_type"],
                "unit": row["unit"] or "",
            }
            for row in conn.execute(
                """
                select ba.code, ba.name, ba.data_type, ba.unit
                from business_attribute ba
                join business_object bo on bo.id = ba.object_id
                where bo.ontology_id = ? and bo.code = ?
                order by ba.code
                """,
                (ontology_id, item["code"]),
            ).fetchall()
        ]
    return objects


def _require_ontology(conn: Any, ontology_id: int) -> dict[str, Any]:
    row = conn.execute("select * from ontology where id = ?", (ontology_id,)).fetchone()
    if row is None:
        raise MetricError(f"本体不存在: {ontology_id}", 404)
    return dict(row)


def list_metrics(
    platform_db: PlatformDb,
    ontology_id: int,
    *,
    object_code: str = "",
    status: str = "",
) -> dict[str, Any]:
    with connect(platform_db) as conn:
        _require_ontology(conn, ontology_id)
        filters: list[str] = []
        params: list[Any] = [ontology_id]
        if object_code:
            filters.append("object_code = ?")
            params.append(object_code)
        if status:
            if status not in _STATUS_SET:
                raise MetricError("指标状态必须为 draft、certified 或 deprecated。")
            filters.append("status = ?")
            params.append(status)
        extra = f" and {' and '.join(filters)}" if filters else ""
        rows = conn.execute(
            f"select * from business_metric where ontology_id = ?{extra} order by object_code, code",
            tuple(params),
        ).fetchall()
        return {
            "items": [_row_dict(row) for row in rows],
            "objects": _object_options(conn, ontology_id),
            "aggregations": list(AGGREGATIONS),
            "statuses": list(METRIC_STATUSES),
        }


def create_metric(
    platform_db: PlatformDb,
    ontology_id: int,
    *,
    code: str,
    name: str,
    object_code: str,
    aggregation: str,
    measure_attribute_code: str = "",
    dimensions: Any = None,
    filter_expression: str = "",
    description: str = "",
    actor: str = "system",
) -> dict[str, Any]:
    with connect(platform_db) as conn:
        require_editable_model(conn, ontology_id, error_type=MetricError)
        values = _validate_definition(
            conn,
            ontology_id,
            code=code,
            name=name,
            description=description,
            object_code=object_code,
            aggregation=aggregation,
            measure_attribute_code=measure_attribute_code,
            dimensions=dimensions,
            filter_expression=filter_expression,
        )
        if conn.execute(
            "select id from business_metric where ontology_id = ? and code = ?",
            (ontology_id, values["code"]),
        ).fetchone():
            raise MetricError(f"指标已存在: {values['code']}", 409)
        now = format_moment(utc_now())
        conn.execute(
            """
            insert into business_metric (
                ontology_id, code, name, description, object_code, aggregation,
                measure_attribute_code, dimensions, filter_expression, status,
                certification_note, certified_by, certified_at, created_by, created_at, updated_at
            ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft', '', '', null, ?, ?, ?)
            """,
            (
                ontology_id,
                values["code"],
                values["name"],
                values["description"],
                values["object_code"],
                values["aggregation"],
                values["measure_attribute_code"],
                json.dumps(values["dimensions"], ensure_ascii=False),
                values["filter_expression"],
                actor,
                now,
                now,
            ),
        )
        metric_id = last_insert_id(conn)
        conn.execute(
            "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
            (
                actor,
                "create_metric",
                "business_metric",
                str(metric_id),
                json.dumps(
                    {
                        "code": values["code"],
                        "objectCode": values["object_code"],
                        "aggregation": values["aggregation"],
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        row = conn.execute("select * from business_metric where id = ?", (metric_id,)).fetchone()
        return _row_dict(row)


def update_metric(
    platform_db: PlatformDb,
    ontology_id: int,
    metric_id: int,
    *,
    name: str,
    object_code: str,
    aggregation: str,
    measure_attribute_code: str = "",
    dimensions: Any = None,
    filter_expression: str = "",
    description: str = "",
    actor: str = "system",
) -> dict[str, Any]:
    with connect(platform_db) as conn:
        require_editable_model(conn, ontology_id, error_type=MetricError)
        row = conn.execute(
            "select * from business_metric where id = ? and ontology_id = ?",
            (metric_id, ontology_id),
        ).fetchone()
        if row is None:
            raise MetricError(f"指标不存在: {metric_id}", 404)
        if row["status"] == "deprecated":
            raise MetricError("已弃用的指标不能直接编辑，请先恢复为草案。")
        values = _validate_definition(
            conn,
            ontology_id,
            code=row["code"],
            name=name,
            description=description,
            object_code=object_code,
            aggregation=aggregation,
            measure_attribute_code=measure_attribute_code,
            dimensions=dimensions,
            filter_expression=filter_expression,
        )
        certification_reset = row["status"] == "certified"
        conn.execute(
            """
            update business_metric
            set name = ?, description = ?, object_code = ?, aggregation = ?,
                measure_attribute_code = ?, dimensions = ?, filter_expression = ?,
                status = 'draft', certification_note = '', certified_by = '', certified_at = null,
                updated_at = ?
            where id = ?
            """,
            (
                values["name"],
                values["description"],
                values["object_code"],
                values["aggregation"],
                values["measure_attribute_code"],
                json.dumps(values["dimensions"], ensure_ascii=False),
                values["filter_expression"],
                format_moment(utc_now()),
                metric_id,
            ),
        )
        conn.execute(
            "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
            (
                actor,
                "update_metric",
                "business_metric",
                str(metric_id),
                json.dumps(
                    {
                        "code": row["code"],
                        "before": {
                            "objectCode": row["object_code"],
                            "aggregation": row["aggregation"],
                            "measureAttributeCode": row["measure_attribute_code"],
                            "status": row["status"],
                        },
                        "after": {
                            "objectCode": values["object_code"],
                            "aggregation": values["aggregation"],
                            "measureAttributeCode": values["measure_attribute_code"],
                            "status": "draft",
                        },
                        "certificationReset": certification_reset,
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        updated = conn.execute("select * from business_metric where id = ?", (metric_id,)).fetchone()
        return _row_dict(updated)


def delete_metric(
    platform_db: PlatformDb,
    ontology_id: int,
    metric_id: int,
    actor: str = "system",
) -> dict[str, Any]:
    with connect(platform_db) as conn:
        require_editable_model(conn, ontology_id, error_type=MetricError)
        row = conn.execute(
            "select * from business_metric where id = ? and ontology_id = ?",
            (metric_id, ontology_id),
        ).fetchone()
        if row is None:
            raise MetricError(f"指标不存在: {metric_id}", 404)
        if row["status"] != "draft":
            raise MetricError("只有草案指标可以删除；已认证指标请先弃用。", 409)
        conn.execute("delete from business_metric where id = ?", (metric_id,))
        conn.execute(
            "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
            (
                actor,
                "delete_metric",
                "business_metric",
                str(metric_id),
                json.dumps({"code": row["code"], "name": row["name"]}, ensure_ascii=False),
            ),
        )
        return {"deleted": True, "code": row["code"], "name": row["name"]}


def _transition(
    platform_db: PlatformDb,
    ontology_id: int,
    metric_id: int,
    *,
    action: str,
    status: str,
    note: str,
    actor: str,
) -> dict[str, Any]:
    with connect(platform_db) as conn:
        ontology = _require_ontology(conn, ontology_id)
        if ontology["status"] == "deprecated":
            raise MetricError("已废弃的本体不能变更指标认证状态。", 409)
        row = conn.execute(
            "select * from business_metric where id = ? and ontology_id = ?",
            (metric_id, ontology_id),
        ).fetchone()
        if row is None:
            raise MetricError(f"指标不存在: {metric_id}", 404)
        previous = row["status"]
        if action == "certify_metric" and previous == "deprecated":
            raise MetricError("已弃用的指标不能直接认证，请先恢复为草案。", 409)
        if action == "deprecate_metric" and previous == "deprecated":
            raise MetricError("指标已经处于弃用状态。", 409)
        if action == "restore_metric" and previous != "deprecated":
            raise MetricError("只有已弃用的指标可以恢复。", 409)
        note_value = str(note or "").strip()
        if len(note_value) > 4000 or _CONTROL.search(note_value):
            raise MetricError("指标认证备注最长 4000 字符，且不能包含控制字符。")
        now = format_moment(utc_now())
        certified_by = actor if action == "certify_metric" else ""
        certified_at = now if action == "certify_metric" else None
        conn.execute(
            """
            update business_metric
            set status = ?, certification_note = ?, certified_by = ?, certified_at = ?, updated_at = ?
            where id = ?
            """,
            (status, note_value, certified_by, certified_at, now, metric_id),
        )
        conn.execute(
            "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
            (
                actor,
                action,
                "business_metric",
                str(metric_id),
                json.dumps(
                    {
                        "code": row["code"],
                        "before": previous,
                        "after": status,
                        "note": note_value,
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        updated = conn.execute("select * from business_metric where id = ?", (metric_id,)).fetchone()
        return _row_dict(updated)


def certify_metric(
    platform_db: PlatformDb,
    ontology_id: int,
    metric_id: int,
    *,
    note: str = "",
    actor: str = "system",
) -> dict[str, Any]:
    return _transition(
        platform_db,
        ontology_id,
        metric_id,
        action="certify_metric",
        status="certified",
        note=note,
        actor=actor,
    )


def deprecate_metric(
    platform_db: PlatformDb,
    ontology_id: int,
    metric_id: int,
    *,
    note: str = "",
    actor: str = "system",
) -> dict[str, Any]:
    return _transition(
        platform_db,
        ontology_id,
        metric_id,
        action="deprecate_metric",
        status="deprecated",
        note=note,
        actor=actor,
    )


def restore_metric(
    platform_db: PlatformDb,
    ontology_id: int,
    metric_id: int,
    *,
    note: str = "",
    actor: str = "system",
) -> dict[str, Any]:
    return _transition(
        platform_db,
        ontology_id,
        metric_id,
        action="restore_metric",
        status="draft",
        note=note,
        actor=actor,
    )
