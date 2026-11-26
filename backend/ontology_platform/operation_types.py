"""First-class business operation declarations.

A relation says how two things are connected; an operation says what the business may do to
an instance. The platform already had *execution* bindings (an HTTP path or a database
writeback), but no declaration of the operation itself at the modelling layer. Without that,
an agent can execute a tool while having no idea which business action it represents, which
attributes it accepts or which rule guards it.

## Operations are versioned declarations

The code, object, operation kind, accepted/returned attributes, precondition and review role
belong to the ontology version. They freeze on publication, are copied by derivation and travel
in a full-model bundle. An execution binding remains operational and can be registered on a
published version; this module declares the semantic action, not its transport.

## Preconditions reuse the rule sandbox

The precondition uses business attribute names and the same AST whitelist as business rules.
It is checked at write time and can be evaluated by the existing rule engine. SQL, function
calls outside the whitelist and undeclared names are refused rather than left to fail during a
live operation.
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
    "OPERATION_TYPES",
    "SCHEMA",
    "OperationTypeError",
    "create_operation",
    "delete_operation",
    "init_operation_schema",
    "list_operations",
    "operation_row",
    "update_operation",
]

OPERATION_TYPES: tuple[str, ...] = (
    "create",
    "update",
    "delete",
    "transition",
    "query",
    "action",
)
_TYPE_SET = frozenset(OPERATION_TYPES)
_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")

SCHEMA = SchemaBundle(
    name="operation_types",
    tables=(
        {
            "sqlite": """
            create table if not exists business_operation (
                id integer primary key autoincrement,
                ontology_id integer not null references ontology(id) on delete cascade,
                code text not null,
                name text not null,
                description text not null default '',
                object_code text not null,
                operation_type text not null,
                input_attributes text not null default '[]',
                output_attributes text not null default '[]',
                precondition_expression text not null default '',
                requires_review integer not null default 0,
                review_role text not null default '',
                enabled integer not null default 1,
                created_by text not null default '',
                created_at text not null default current_timestamp,
                updated_at text not null default current_timestamp,
                unique(ontology_id, code)
            )""",
            "postgresql": """
            create table if not exists business_operation (
                id serial primary key,
                ontology_id integer not null references ontology(id) on delete cascade,
                code text not null,
                name text not null,
                description text not null default '',
                object_code text not null,
                operation_type text not null,
                input_attributes text not null default '[]',
                output_attributes text not null default '[]',
                precondition_expression text not null default '',
                requires_review boolean not null default false,
                review_role text not null default '',
                enabled boolean not null default true,
                created_by text not null default '',
                created_at timestamp not null default current_timestamp,
                updated_at timestamp not null default current_timestamp,
                unique(ontology_id, code)
            )""",
            "mysql": """
            create table if not exists business_operation (
                id integer primary key auto_increment,
                ontology_id integer not null references ontology(id) on delete cascade,
                code varchar(100) not null,
                name varchar(255) not null,
                description text not null default (''),
                object_code varchar(100) not null,
                operation_type varchar(50) not null,
                input_attributes text not null,
                output_attributes text not null,
                precondition_expression varchar(4000) not null default (''),
                requires_review tinyint(1) not null default 0,
                review_role varchar(100) not null default (''),
                enabled tinyint(1) not null default 1,
                created_by varchar(255) not null default (''),
                created_at datetime not null default current_timestamp,
                updated_at datetime not null default current_timestamp,
                unique key uq_business_operation (ontology_id, code)
            )""",
        },
    ),
    table_names=("business_operation",),
)


class OperationTypeError(ValueError):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def init_operation_schema(conn: Any) -> None:
    SCHEMA.apply(conn)


def _attribute_codes(value: Any, *, input_side: bool) -> list[str]:
    if value in (None, ""):
        return []
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            parsed = [part.strip() for part in value.replace("，", ",").split(",") if part.strip()]
    else:
        parsed = value
    if not isinstance(parsed, (list, tuple)):
        if input_side:
            raise OperationTypeError("操作输入属性必须是属性编码数组。")
        raise OperationTypeError("操作输出属性必须是属性编码数组。")
    codes: list[str] = []
    for item in parsed:
        code = str(item or "").strip()
        if not code:
            if input_side:
                raise OperationTypeError("操作输入属性不能包含空值。")
            raise OperationTypeError("操作输出属性不能包含空值。")
        if code in codes:
            if input_side:
                raise OperationTypeError(f"操作输入属性重复: {code}")
            raise OperationTypeError(f"操作输出属性重复: {code}")
        codes.append(code)
    if len(codes) > 100:
        if input_side:
            raise OperationTypeError("操作输入属性最多 100 个。")
        raise OperationTypeError("操作输出属性最多 100 个。")
    return codes


def _object_attributes(conn: Any, ontology_id: int, object_code: str) -> dict[str, dict[str, Any]]:
    rows = conn.execute(
        """
        select ba.code, ba.name, ba.data_type
        from business_attribute ba
        join business_object bo on bo.id = ba.object_id
        where bo.ontology_id = ? and bo.code = ?
        order by ba.code
        """,
        (ontology_id, object_code),
    ).fetchall()
    return {str(row["code"]): dict(row) for row in rows}


def _validate(
    conn: Any,
    ontology_id: int,
    *,
    code: str,
    name: str,
    description: str,
    object_code: str,
    operation_type: str,
    input_attributes: Any,
    output_attributes: Any,
    precondition_expression: str,
    requires_review: bool,
    review_role: str,
    enabled: bool,
) -> dict[str, Any]:
    identifier = str(code or "").strip()
    if not _IDENTIFIER.fullmatch(identifier):
        raise OperationTypeError("操作编码需为字母或下划线开头的标识符，最长 64 字符。")
    label = str(name or "").strip()
    if not label:
        raise OperationTypeError("操作名称不能为空。")
    if len(label) > 255 or _CONTROL.search(label):
        raise OperationTypeError("操作名称最长 255 字符，且不能包含控制字符。")
    summary = str(description or "").strip()
    if len(summary) > 4000 or _CONTROL.search(summary):
        raise OperationTypeError("操作说明最长 4000 字符，且不能包含控制字符。")
    owner = str(object_code or "").strip()
    if not conn.execute(
        "select id from business_object where ontology_id = ? and code = ?",
        (ontology_id, owner),
    ).fetchone():
        raise OperationTypeError(f"操作所属业务对象不存在: {owner}")
    kind = str(operation_type or "").strip()
    if kind not in _TYPE_SET:
        raise OperationTypeError(f"操作类型不受支持: {kind}")
    attributes = _object_attributes(conn, ontology_id, owner)
    inputs = _attribute_codes(input_attributes, input_side=True)
    outputs = _attribute_codes(output_attributes, input_side=False)
    for attribute in [*inputs, *outputs]:
        if attribute not in attributes:
            raise OperationTypeError(f"操作属性不存在: {owner}.{attribute}")
    precondition = str(precondition_expression or "").strip()
    if len(precondition) > 4000 or _CONTROL.search(precondition):
        raise OperationTypeError("操作前置条件最长 4000 字符，且不能包含控制字符。")
    if precondition:
        validation = validate_rule_expression(precondition, attributes.keys())
        if not validation["valid"]:
            raise OperationTypeError(f"操作前置条件不可执行: {validation['error']}")
        unknown = validation.get("unknownNames") or []
        if unknown:
            raise OperationTypeError(f"操作前置条件引用了不存在的属性: {'、'.join(unknown)}")
    review = str(review_role or "").strip()
    if len(review) > 100 or _CONTROL.search(review):
        raise OperationTypeError("复核角色最长 100 字符，且不能包含控制字符。")
    return {
        "code": identifier,
        "name": label,
        "description": summary,
        "object_code": owner,
        "operation_type": kind,
        "input_attributes": inputs,
        "output_attributes": outputs,
        "precondition_expression": precondition,
        "requires_review": bool(requires_review),
        "review_role": review,
        "enabled": bool(enabled),
    }


def _row_dict(row: Any) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "ontologyId": int(row["ontology_id"]),
        "code": row["code"],
        "name": row["name"],
        "description": row["description"],
        "objectCode": row["object_code"],
        "operationType": row["operation_type"],
        "inputAttributes": _attribute_codes(row["input_attributes"], input_side=True),
        "outputAttributes": _attribute_codes(row["output_attributes"], input_side=False),
        "preconditionExpression": row["precondition_expression"] or "",
        "requiresReview": bool(row["requires_review"]),
        "reviewRole": row["review_role"] or "",
        "enabled": bool(row["enabled"]),
        "createdBy": row["created_by"] or "",
        "createdAt": str(row["created_at"]),
        "updatedAt": str(row["updated_at"]),
    }


def operation_row(row: Any) -> dict[str, Any]:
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
            {"code": row["code"], "name": row["name"], "dataType": row["data_type"]}
            for row in conn.execute(
                """
                select ba.code, ba.name, ba.data_type
                from business_attribute ba
                join business_object bo on bo.id = ba.object_id
                where bo.ontology_id = ? and bo.code = ?
                order by ba.code
                """,
                (ontology_id, item["code"]),
            ).fetchall()
        ]
    return objects


def list_operations(platform_db: PlatformDb, ontology_id: int) -> dict[str, Any]:
    with connect(platform_db) as conn:
        if conn.execute("select id from ontology where id = ?", (ontology_id,)).fetchone() is None:
            raise OperationTypeError(f"本体不存在: {ontology_id}", 404)
        rows = conn.execute(
            "select * from business_operation where ontology_id = ? order by object_code, code",
            (ontology_id,),
        ).fetchall()
        return {
            "items": [_row_dict(row) for row in rows],
            "objects": _object_options(conn, ontology_id),
            "operationTypes": list(OPERATION_TYPES),
        }


def create_operation(
    platform_db: PlatformDb,
    ontology_id: int,
    *,
    code: str,
    name: str,
    object_code: str,
    operation_type: str,
    description: str = "",
    input_attributes: Any = None,
    output_attributes: Any = None,
    precondition_expression: str = "",
    requires_review: bool = False,
    review_role: str = "",
    enabled: bool = True,
    actor: str = "system",
) -> dict[str, Any]:
    with connect(platform_db) as conn:
        require_editable_model(conn, ontology_id, error_type=OperationTypeError)
        values = _validate(
            conn,
            ontology_id,
            code=code,
            name=name,
            description=description,
            object_code=object_code,
            operation_type=operation_type,
            input_attributes=input_attributes,
            output_attributes=output_attributes,
            precondition_expression=precondition_expression,
            requires_review=requires_review,
            review_role=review_role,
            enabled=enabled,
        )
        if conn.execute(
            "select id from business_operation where ontology_id = ? and code = ?",
            (ontology_id, values["code"]),
        ).fetchone():
            raise OperationTypeError(f"操作已存在: {values['code']}", 409)
        now = format_moment(utc_now())
        conn.execute(
            """
            insert into business_operation (
                ontology_id, code, name, description, object_code, operation_type,
                input_attributes, output_attributes, precondition_expression,
                requires_review, review_role, enabled, created_by, created_at, updated_at
            ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ontology_id,
                values["code"],
                values["name"],
                values["description"],
                values["object_code"],
                values["operation_type"],
                json.dumps(values["input_attributes"], ensure_ascii=False),
                json.dumps(values["output_attributes"], ensure_ascii=False),
                values["precondition_expression"],
                int(values["requires_review"]),
                values["review_role"],
                int(values["enabled"]),
                actor,
                now,
                now,
            ),
        )
        operation_id = last_insert_id(conn)
        conn.execute(
            "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
            (
                actor,
                "create_business_operation",
                "business_operation",
                str(operation_id),
                json.dumps(
                    {"code": values["code"], "objectCode": values["object_code"], "type": values["operation_type"]},
                    ensure_ascii=False,
                ),
            ),
        )
        row = conn.execute("select * from business_operation where id = ?", (operation_id,)).fetchone()
        return _row_dict(row)


def update_operation(
    platform_db: PlatformDb,
    ontology_id: int,
    operation_id: int,
    *,
    name: str,
    object_code: str,
    operation_type: str,
    description: str = "",
    input_attributes: Any = None,
    output_attributes: Any = None,
    precondition_expression: str = "",
    requires_review: bool = False,
    review_role: str = "",
    enabled: bool = True,
    actor: str = "system",
) -> dict[str, Any]:
    with connect(platform_db) as conn:
        require_editable_model(conn, ontology_id, error_type=OperationTypeError)
        row = conn.execute(
            "select * from business_operation where id = ? and ontology_id = ?",
            (operation_id, ontology_id),
        ).fetchone()
        if row is None:
            raise OperationTypeError(f"操作不存在: {operation_id}", 404)
        values = _validate(
            conn,
            ontology_id,
            code=row["code"],
            name=name,
            description=description,
            object_code=object_code,
            operation_type=operation_type,
            input_attributes=input_attributes,
            output_attributes=output_attributes,
            precondition_expression=precondition_expression,
            requires_review=requires_review,
            review_role=review_role,
            enabled=enabled,
        )
        conn.execute(
            """
            update business_operation
            set name = ?, description = ?, object_code = ?, operation_type = ?,
                input_attributes = ?, output_attributes = ?, precondition_expression = ?,
                requires_review = ?, review_role = ?, enabled = ?, updated_at = ?
            where id = ?
            """,
            (
                values["name"],
                values["description"],
                values["object_code"],
                values["operation_type"],
                json.dumps(values["input_attributes"], ensure_ascii=False),
                json.dumps(values["output_attributes"], ensure_ascii=False),
                values["precondition_expression"],
                int(values["requires_review"]),
                values["review_role"],
                int(values["enabled"]),
                format_moment(utc_now()),
                operation_id,
            ),
        )
        conn.execute(
            "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
            (
                actor,
                "update_business_operation",
                "business_operation",
                str(operation_id),
                json.dumps(
                    {
                        "code": row["code"],
                        "before": {"objectCode": row["object_code"], "type": row["operation_type"]},
                        "after": {"objectCode": values["object_code"], "type": values["operation_type"]},
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        updated = conn.execute("select * from business_operation where id = ?", (operation_id,)).fetchone()
        return _row_dict(updated)


def delete_operation(
    platform_db: PlatformDb,
    ontology_id: int,
    operation_id: int,
    actor: str = "system",
) -> dict[str, Any]:
    with connect(platform_db) as conn:
        require_editable_model(conn, ontology_id, error_type=OperationTypeError)
        row = conn.execute(
            "select * from business_operation where id = ? and ontology_id = ?",
            (operation_id, ontology_id),
        ).fetchone()
        if row is None:
            raise OperationTypeError(f"操作不存在: {operation_id}", 404)
        conn.execute("delete from business_operation where id = ?", (operation_id,))
        conn.execute(
            "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
            (
                actor,
                "delete_business_operation",
                "business_operation",
                str(operation_id),
                json.dumps({"code": row["code"], "objectCode": row["object_code"]}, ensure_ascii=False),
            ),
        )
        return {"deleted": True, "code": row["code"]}
