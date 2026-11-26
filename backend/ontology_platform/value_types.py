"""Reusable semantic value types.

An attribute's storage type answers what a database column can hold. A value type answers
what the business permits: a contract status is one of three words, a mobile number is
eleven digits, a percentage lies between 0 and 100. Writing those rules beside every
attribute duplicates them; writing them in prose duplicates them into disagreement.

## Constraints are validated at declaration time

The enum, pattern and numeric bounds are checked when the value type is saved, not when a
row happens to arrive. This platform reads source systems rather than owning their writes,
so it cannot promise that an upstream table obeys the declaration. What it can promise is
that the model is internally valid, that generation and agents see one authoritative
definition, and that an attribute cannot silently attach a text value type to a numeric
column.

## Value types are part of the versioned model

They are declarations: they live inside one ontology version, freeze on publication and are
copied by derivation. A change belongs in a derived version, exactly like a rule or an
attribute. The glossary is different on purpose -- wording is operational, semantics are not.
"""

from __future__ import annotations

import json
import re
from typing import Any

from .context import PlatformDb
from .database import connect, last_insert_id
from .model_lifecycle import require_editable_model
from .schema import ColumnAddition, SchemaBundle

__all__ = [
    "BASE_TYPES",
    "SCHEMA",
    "ValueTypeError",
    "create_value_type",
    "delete_value_type",
    "ensure_attribute_value_type",
    "init_value_type_schema",
    "list_value_types",
    "update_value_type",
    "validate_value_type",
    "value_types_by_code",
]

BASE_TYPES: tuple[str, ...] = ("string", "text", "integer", "number", "boolean", "date", "datetime")
_BASE_SET = frozenset(BASE_TYPES)
_STRING_BASES = frozenset({"string", "text"})
_NUMERIC_BASES = frozenset({"integer", "number"})
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
_MAX_ENUM_VALUES = 200
_MAX_PATTERN = 500

SCHEMA = SchemaBundle(
    name="value_types",
    tables=(
        {
            "sqlite": """
            create table if not exists business_value_type (
                id integer primary key autoincrement,
                ontology_id integer not null references ontology(id) on delete cascade,
                code text not null,
                name text not null,
                base_type text not null,
                description text not null default '',
                example_value text not null default '',
                enum_values text not null default '[]',
                pattern text not null default '',
                min_value real,
                max_value real,
                min_length integer,
                max_length integer,
                status text not null default 'active',
                created_at text not null default current_timestamp,
                updated_at text not null default current_timestamp,
                unique(ontology_id, code)
            )""",
            "postgresql": """
            create table if not exists business_value_type (
                id serial primary key,
                ontology_id integer not null references ontology(id) on delete cascade,
                code text not null,
                name text not null,
                base_type text not null,
                description text not null default '',
                example_value text not null default '',
                enum_values text not null default '[]',
                pattern text not null default '',
                min_value double precision,
                max_value double precision,
                min_length integer,
                max_length integer,
                status text not null default 'active',
                created_at timestamp not null default current_timestamp,
                updated_at timestamp not null default current_timestamp,
                unique(ontology_id, code)
            )""",
            "mysql": """
            create table if not exists business_value_type (
                id integer primary key auto_increment,
                ontology_id integer not null references ontology(id) on delete cascade,
                code varchar(100) not null,
                name varchar(255) not null,
                base_type varchar(50) not null,
                description text not null default (''),
                example_value text not null default (''),
                enum_values text not null default ('[]'),
                pattern varchar(500) not null default (''),
                min_value double,
                max_value double,
                min_length integer,
                max_length integer,
                status varchar(50) not null default 'active',
                created_at datetime not null default current_timestamp,
                updated_at datetime not null default current_timestamp,
                unique key uq_business_value_type (ontology_id, code)
            )""",
        },
    ),
    table_names=("business_value_type",),
    columns=(
        ColumnAddition(
            table="business_attribute",
            column="value_type_code",
            sqlite_type="text not null default ''",
            postgresql_type="text not null default ''",
            mysql_type="varchar(100) not null default ''",
        ),
    ),
)


class ValueTypeError(ValueError):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def init_value_type_schema(conn: Any) -> None:
    SCHEMA.apply(conn)


def _column(row: Any, name: str, default: Any = None) -> Any:
    try:
        value = row[name]
    except (KeyError, IndexError, TypeError):
        return default
    return default if value is None else value


def _enum_values(value: Any) -> list[str]:
    if value in (None, ""):
        return []
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            raise ValueTypeError("枚举取值必须是 JSON 数组。") from None
    else:
        parsed = value
    if not isinstance(parsed, (list, tuple)):
        raise ValueTypeError("枚举取值必须是 JSON 数组。")
    if len(parsed) > _MAX_ENUM_VALUES:
        raise ValueTypeError(f"枚举取值最多 {_MAX_ENUM_VALUES} 个。")
    values: list[str] = []
    for item in parsed:
        if not isinstance(item, str):
            raise ValueTypeError("枚举取值必须是字符串。")
        text = item.strip()
        if not text:
            raise ValueTypeError("枚举取值不能为空。")
        if len(text) > 200 or _CONTROL.search(text):
            raise ValueTypeError("枚举取值最长 200 字符，且不能包含控制字符。")
        if text in values:
            raise ValueTypeError(f"枚举取值重复: {text}")
        values.append(text)
    return values


def _bounds(
    base_type: str,
    min_value: Any,
    max_value: Any,
    min_length: Any,
    max_length: Any,
) -> tuple[float | None, float | None, int | None, int | None]:
    numeric = base_type in _NUMERIC_BASES
    textual = base_type in _STRING_BASES
    if not numeric and (min_value is not None or max_value is not None):
        raise ValueTypeError("只有整数或数值类型可以声明取值范围。")
    if not textual and (min_length is not None or max_length is not None):
        raise ValueTypeError("只有文本类型可以声明长度范围。")

    low: float | None = None
    high: float | None = None
    if min_value is not None and min_value != "":
        try:
            low = float(min_value)
        except (TypeError, ValueError):
            raise ValueTypeError("最小取值必须是数字。") from None
    if max_value is not None and max_value != "":
        try:
            high = float(max_value)
        except (TypeError, ValueError):
            raise ValueTypeError("最大取值必须是数字。") from None
    if low is not None and high is not None and low > high:
        raise ValueTypeError("最小取值不能大于最大取值。")

    short: int | None = None
    long: int | None = None
    if min_length is not None:
        if isinstance(min_length, bool):
            raise ValueTypeError("长度范围必须是整数。")
        try:
            short = int(min_length)
        except (TypeError, ValueError):
            raise ValueTypeError("长度范围必须是整数。") from None
    if max_length is not None:
        if isinstance(max_length, bool):
            raise ValueTypeError("长度范围必须是整数。")
        try:
            long = int(max_length)
        except (TypeError, ValueError):
            raise ValueTypeError("长度范围必须是整数。") from None
    for length in (short, long):
        if length is not None and not 0 <= length <= 100_000:
            raise ValueTypeError("长度范围须在 0 至 100000 之间。")
    if short is not None and long is not None and short > long:
        raise ValueTypeError("最小长度不能大于最大长度。")
    return low, high, short, long


def _validate(
    *,
    code: str,
    name: str,
    base_type: str,
    description: str,
    example_value: str,
    enum_values: Any,
    pattern: str,
    min_value: Any,
    max_value: Any,
    min_length: Any,
    max_length: Any,
    status: str,
) -> dict[str, Any]:
    identifier = (code or "").strip()
    if not _IDENTIFIER.fullmatch(identifier):
        raise ValueTypeError("值类型编码需为字母或下划线开头的标识符，最长 64 字符。")
    label = (name or "").strip()
    if not label:
        raise ValueTypeError("值类型名称不能为空。")
    base = (base_type or "").strip()
    if base not in _BASE_SET:
        raise ValueTypeError(f"值类型基类型不受支持: {base}")
    state = (status or "active").strip()
    if state not in {"active", "archived"}:
        raise ValueTypeError("值类型状态必须是 active 或 archived。")
    values = _enum_values(enum_values)
    if values and base not in _STRING_BASES:
        raise ValueTypeError("只有文本类型可以声明枚举取值。")
    expression = (pattern or "").strip()
    if expression:
        if base not in _STRING_BASES:
            raise ValueTypeError("只有文本类型可以声明正则约束。")
        if len(expression) > _MAX_PATTERN:
            raise ValueTypeError(f"正则表达式最长 {_MAX_PATTERN} 字符。")
        try:
            re.compile(expression)
        except re.error as error:
            raise ValueTypeError(f"正则表达式不合法: {error}") from None
    low, high, short, long = _bounds(base, min_value, max_value, min_length, max_length)
    example = str(example_value or "").strip()
    if len(example) > 200 or _CONTROL.search(example):
        raise ValueTypeError("示例值最长 200 字符，且不能包含控制字符。")
    return {
        "code": identifier,
        "name": label,
        "base_type": base,
        "description": str(description or "").strip(),
        "example_value": example,
        "enum_values": values,
        "pattern": expression,
        "min_value": low,
        "max_value": high,
        "min_length": short,
        "max_length": long,
        "status": state,
    }


def validate_value_type(**values: Any) -> dict[str, Any]:
    """Public validation used by bundle import as well as the authoring API."""
    return _validate(**values)


def _row_dict(row: Any, usage: int = 0) -> dict[str, Any]:
    values = _enum_values(_column(row, "enum_values", "[]"))
    return {
        "id": int(row["id"]),
        "ontologyId": int(row["ontology_id"]),
        "code": row["code"],
        "name": row["name"],
        "baseType": row["base_type"],
        "description": _column(row, "description", ""),
        "exampleValue": _column(row, "example_value", ""),
        "enumValues": values,
        "pattern": _column(row, "pattern", ""),
        "minValue": _column(row, "min_value"),
        "maxValue": _column(row, "max_value"),
        "minLength": _column(row, "min_length"),
        "maxLength": _column(row, "max_length"),
        "status": _column(row, "status", "active"),
        "usageCount": usage,
        "createdAt": str(_column(row, "created_at", "")),
        "updatedAt": str(_column(row, "updated_at", "")),
    }


def _usage_counts(conn: Any, ontology_id: int) -> dict[str, int]:
    rows = conn.execute(
        """
        select ba.value_type_code as code, count(*) as count
        from business_attribute ba
        join business_object bo on bo.id = ba.object_id
        where bo.ontology_id = ? and ba.value_type_code <> ''
        group by ba.value_type_code
        """,
        (ontology_id,),
    ).fetchall()
    return {str(row["code"]): int(row["count"]) for row in rows}


def list_value_types(platform_db: PlatformDb, ontology_id: int) -> dict[str, Any]:
    with connect(platform_db) as conn:
        if conn.execute("select id from ontology where id = ?", (ontology_id,)).fetchone() is None:
            raise ValueTypeError(f"本体不存在: {ontology_id}", 404)
        usage = _usage_counts(conn, ontology_id)
        rows = conn.execute(
            "select * from business_value_type where ontology_id = ? order by code",
            (ontology_id,),
        ).fetchall()
        return {
            "items": [_row_dict(row, usage.get(str(row["code"]), 0)) for row in rows],
            "baseTypes": list(BASE_TYPES),
        }


def create_value_type(
    platform_db: PlatformDb,
    ontology_id: int,
    *,
    code: str,
    name: str,
    base_type: str,
    description: str = "",
    example_value: str = "",
    enum_values: Any = None,
    pattern: str = "",
    min_value: Any = None,
    max_value: Any = None,
    min_length: Any = None,
    max_length: Any = None,
    status: str = "active",
    actor: str = "system",
) -> dict[str, Any]:
    values = _validate(
        code=code,
        name=name,
        base_type=base_type,
        description=description,
        example_value=example_value,
        enum_values=enum_values,
        pattern=pattern,
        min_value=min_value,
        max_value=max_value,
        min_length=min_length,
        max_length=max_length,
        status=status,
    )
    with connect(platform_db) as conn:
        require_editable_model(conn, ontology_id, error_type=ValueTypeError)
        if conn.execute(
            "select id from business_value_type where ontology_id = ? and code = ?",
            (ontology_id, values["code"]),
        ).fetchone():
            raise ValueTypeError(f"值类型已存在: {values['code']}", 409)
        conn.execute(
            """
            insert into business_value_type (
                ontology_id, code, name, base_type, description, example_value,
                enum_values, pattern, min_value, max_value, min_length, max_length, status
            ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ontology_id,
                values["code"],
                values["name"],
                values["base_type"],
                values["description"],
                values["example_value"],
                json.dumps(values["enum_values"], ensure_ascii=False),
                values["pattern"],
                values["min_value"],
                values["max_value"],
                values["min_length"],
                values["max_length"],
                values["status"],
            ),
        )
        value_id = last_insert_id(conn)
        conn.execute(
            "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
            (
                actor,
                "create_value_type",
                "business_value_type",
                str(value_id),
                json.dumps({"code": values["code"], "baseType": values["base_type"]}, ensure_ascii=False),
            ),
        )
        row = conn.execute("select * from business_value_type where id = ?", (value_id,)).fetchone()
        return _row_dict(row)


def update_value_type(
    platform_db: PlatformDb,
    ontology_id: int,
    value_type_id: int,
    *,
    name: str,
    base_type: str,
    description: str = "",
    example_value: str = "",
    enum_values: Any = None,
    pattern: str = "",
    min_value: Any = None,
    max_value: Any = None,
    min_length: Any = None,
    max_length: Any = None,
    status: str = "active",
    actor: str = "system",
) -> dict[str, Any]:
    with connect(platform_db) as conn:
        require_editable_model(conn, ontology_id, error_type=ValueTypeError)
        row = conn.execute(
            "select * from business_value_type where id = ? and ontology_id = ?",
            (value_type_id, ontology_id),
        ).fetchone()
        if row is None:
            raise ValueTypeError(f"值类型不存在: {value_type_id}", 404)
        values = _validate(
            code=row["code"],
            name=name,
            base_type=base_type,
            description=description,
            example_value=example_value,
            enum_values=enum_values,
            pattern=pattern,
            min_value=min_value,
            max_value=max_value,
            min_length=min_length,
            max_length=max_length,
            status=status,
        )
        if values["status"] == "archived":
            in_use = conn.execute(
                """
                select count(*) from business_attribute ba
                join business_object bo on bo.id = ba.object_id
                where bo.ontology_id = ? and ba.value_type_code = ?
                """,
                (ontology_id, row["code"]),
            ).fetchone()[0]
            if in_use:
                raise ValueTypeError(f"值类型仍被 {in_use} 个属性使用，不能停用。")
        conn.execute(
            """
            update business_value_type
            set name = ?, base_type = ?, description = ?, example_value = ?,
                enum_values = ?, pattern = ?, min_value = ?, max_value = ?,
                min_length = ?, max_length = ?, status = ?, updated_at = current_timestamp
            where id = ?
            """,
            (
                values["name"],
                values["base_type"],
                values["description"],
                values["example_value"],
                json.dumps(values["enum_values"], ensure_ascii=False),
                values["pattern"],
                values["min_value"],
                values["max_value"],
                values["min_length"],
                values["max_length"],
                values["status"],
                value_type_id,
            ),
        )
        conn.execute(
            "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
            (
                actor,
                "update_value_type",
                "business_value_type",
                str(value_type_id),
                json.dumps(
                    {
                        "code": row["code"],
                        "before": {"name": row["name"], "baseType": row["base_type"], "status": row["status"]},
                        "after": {"name": values["name"], "baseType": values["base_type"], "status": values["status"]},
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        updated = conn.execute("select * from business_value_type where id = ?", (value_type_id,)).fetchone()
        return _row_dict(updated, _usage_counts(conn, ontology_id).get(str(row["code"]), 0))


def delete_value_type(
    platform_db: PlatformDb,
    ontology_id: int,
    value_type_id: int,
    actor: str = "system",
) -> dict[str, Any]:
    with connect(platform_db) as conn:
        require_editable_model(conn, ontology_id, error_type=ValueTypeError)
        row = conn.execute(
            "select * from business_value_type where id = ? and ontology_id = ?",
            (value_type_id, ontology_id),
        ).fetchone()
        if row is None:
            raise ValueTypeError(f"值类型不存在: {value_type_id}", 404)
        in_use = conn.execute(
            """
            select count(*) from business_attribute ba
            join business_object bo on bo.id = ba.object_id
            where bo.ontology_id = ? and ba.value_type_code = ?
            """,
            (ontology_id, row["code"]),
        ).fetchone()[0]
        if in_use:
            raise ValueTypeError(f"值类型仍被 {in_use} 个属性使用，不能删除。", 409)
        conn.execute("delete from business_value_type where id = ?", (value_type_id,))
        conn.execute(
            "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
            (
                actor,
                "delete_value_type",
                "business_value_type",
                str(value_type_id),
                json.dumps({"code": row["code"], "name": row["name"]}, ensure_ascii=False),
            ),
        )
        return {"deleted": True, "code": row["code"], "name": row["name"]}


def value_types_by_code(conn: Any, ontology_id: int) -> dict[str, dict[str, Any]]:
    rows = conn.execute(
        "select * from business_value_type where ontology_id = ?",
        (ontology_id,),
    ).fetchall()
    return {str(row["code"]): _row_dict(row) for row in rows}


def ensure_attribute_value_type(
    conn: Any,
    ontology_id: int,
    data_type: str,
    code: str | None,
) -> str:
    """Validate and return the code an attribute should store.

    The storage type and the semantic type must agree. Letting a numeric column carry a
    text enum would produce a rule that compares a number with `"active"` and fails closed
    on every row -- a refusal that looks like a data problem, not a declaration one.
    """
    normalized = (code or "").strip()
    if not normalized:
        return ""
    row = conn.execute(
        "select * from business_value_type where ontology_id = ? and code = ?",
        (ontology_id, normalized),
    ).fetchone()
    if row is None:
        raise ValueTypeError(f"值类型不存在: {normalized}")
    if row["status"] != "active":
        raise ValueTypeError(f"值类型已停用，不能绑定: {normalized}")
    base = str(row["base_type"])
    storage = (data_type or "").strip().lower()
    compatible = (
        (storage in {"string", "text"} and base in _STRING_BASES)
        or (storage == "integer" and base == "integer")
        or (storage == "number" and base in _NUMERIC_BASES)
        or (storage == "boolean" and base == "boolean")
        or (storage == "date" and base == "date")
        or (storage == "datetime" and base == "datetime")
    )
    if not compatible:
        raise ValueTypeError(f"值类型 {normalized} 的基类型 {base} 与属性类型 {storage} 不兼容。")
    return normalized
