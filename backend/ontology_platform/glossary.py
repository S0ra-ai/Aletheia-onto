"""Business glossary: the names people use for modelled objects.

A model declares one canonical name per object. Real questions use many: an abbreviation,
an old department term, a misspelling that survived in a form, an English name typed by a
developer, pinyin typed in a hurry. Without a place to record those, retrieval works only
for people who already know the model's vocabulary -- which is the opposite of what an
ontology is for.

## Terms are operational naming metadata, not model structure

A term does not change what an object means, what a rule evaluates or whether a version may
publish. It changes how a question is matched to an object. That distinction is why terms
are keyed by the object's **source** and **object code** rather than by an ontology version:
deriving a new version keeps the same source and code, so every alias keeps working, and a
published model never needs to be reopened just to teach it a synonym.

The cost is that terms are not part of a portable model bundle or a version comparison.
That is deliberate: a bundle carries semantics, and this is interface vocabulary. A
deployment that imports a model can add its own local wording without pretending the model
changed.

## Terms cannot steal a canonical name

Adding "order" as an alias of contract while an object called "order" exists would create a
lookup that silently disagrees with the catalogue. Such a term is refused at write time.
Two different objects may share an alias -- ambiguity is sometimes real -- and detection
then prefers the longer term and the higher weight; the preview endpoint shows which one
won instead of leaving the choice invisible.
"""

from __future__ import annotations

import json
import re
from typing import Any

from .auth import format_moment, utc_now
from .context import PlatformDb
from .database import connect, last_insert_id
from .schema import SchemaBundle, table_exists
from .vocabulary import load_vocabulary

__all__ = [
    "SCHEMA",
    "TERM_KINDS",
    "TERM_STATUSES",
    "GlossaryError",
    "create_term",
    "delete_term",
    "init_glossary_schema",
    "list_terms",
    "preview",
    "update_term",
]

TERM_KINDS: tuple[str, ...] = (
    "synonym",
    "abbreviation",
    "legacy",
    "alias",
    "english",
    "pinyin",
    "misspelling",
)
TERM_STATUSES: tuple[str, ...] = ("active", "disabled")
_KIND_SET = frozenset(TERM_KINDS)
_STATUS_SET = frozenset(TERM_STATUSES)
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")

SCHEMA = SchemaBundle(
    name="glossary",
    tables=(
        {
            "sqlite": """
            create table if not exists glossary_term (
                id integer primary key autoincrement,
                data_source_id integer not null references data_source(id) on delete cascade,
                object_code text not null,
                term text not null,
                term_key text not null,
                kind text not null default 'synonym',
                weight integer not null default 100,
                status text not null default 'active',
                note text not null default '',
                created_by text not null default '',
                created_at text not null default current_timestamp,
                updated_at text not null default current_timestamp,
                unique(data_source_id, object_code, term_key)
            )""",
            "postgresql": """
            create table if not exists glossary_term (
                id serial primary key,
                data_source_id integer not null references data_source(id) on delete cascade,
                object_code text not null,
                term text not null,
                term_key text not null,
                kind text not null default 'synonym',
                weight integer not null default 100,
                status text not null default 'active',
                note text not null default '',
                created_by text not null default '',
                created_at timestamp not null default current_timestamp,
                updated_at timestamp not null default current_timestamp,
                unique(data_source_id, object_code, term_key)
            )""",
            "mysql": """
            create table if not exists glossary_term (
                id integer primary key auto_increment,
                data_source_id integer not null references data_source(id) on delete cascade,
                object_code varchar(100) not null,
                term varchar(191) not null,
                term_key varchar(191) not null,
                kind varchar(50) not null default 'synonym',
                weight integer not null default 100,
                status varchar(50) not null default 'active',
                note text not null default (''),
                created_by varchar(255) not null default (''),
                created_at datetime not null default current_timestamp,
                updated_at datetime not null default current_timestamp,
                unique key uq_glossary_term (data_source_id, object_code, term_key)
            )""",
        },
    ),
    table_names=("glossary_term",),
)


class GlossaryError(ValueError):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def init_glossary_schema(conn: Any) -> None:
    SCHEMA.apply(conn)


def _term_key(term: str) -> str:
    return term.strip().casefold()


def _clean_term(term: Any) -> str:
    value = str(term or "").strip()
    if not value:
        raise GlossaryError("术语不能为空。")
    if len(value) > 64 or _CONTROL.search(value):
        raise GlossaryError("术语须为 1 至 64 个字符，且不能包含控制字符。")
    return value


def _clean_kind(kind: Any) -> str:
    value = str(kind or "synonym").strip()
    if value not in _KIND_SET:
        raise GlossaryError(f"术语类型不受支持: {value}")
    return value


def _clean_status(status: Any) -> str:
    value = str(status or "active").strip()
    if value not in _STATUS_SET:
        raise GlossaryError(f"术语状态必须是 active 或 disabled: {value}")
    return value


def _clean_weight(weight: Any) -> int:
    if isinstance(weight, bool):
        raise GlossaryError("术语权重须为 0 至 1000 的整数。")
    try:
        value = int(weight)
    except (TypeError, ValueError):
        raise GlossaryError("术语权重须为 0 至 1000 的整数。") from None
    if not 0 <= value <= 1000:
        raise GlossaryError("术语权重须为 0 至 1000 的整数。")
    return value


def _object_target(conn: Any, ontology_id: int, object_code: str) -> dict[str, Any]:
    row = conn.execute(
        """
        select bo.code as object_code, bo.name as object_name, st.data_source_id,
               ds.name as data_source_name
        from business_object bo
        left join source_table st on st.id = bo.source_table_id
        left join data_source ds on ds.id = st.data_source_id
        where bo.ontology_id = ? and bo.code = ?
        """,
        (ontology_id, object_code),
    ).fetchone()
    if row is None:
        raise GlossaryError(f"业务对象不存在: {object_code}", 404)
    if row["data_source_id"] is None:
        raise GlossaryError("对象未绑定来源表，无法登记术语。")
    return dict(row)


def _ontology_objects(conn: Any, ontology_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        select bo.code, bo.name, st.data_source_id, ds.name as data_source_name
        from business_object bo
        left join source_table st on st.id = bo.source_table_id
        left join data_source ds on ds.id = st.data_source_id
        where bo.ontology_id = ?
        order by bo.code
        """,
        (ontology_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def _conflicts_with_canonical_name(
    objects: list[dict[str, Any]],
    object_code: str,
    term: str,
) -> bool:
    key = term.casefold()
    for item in objects:
        if item["code"] == object_code:
            continue
        if key in {
            str(item["code"] or "").casefold(),
            str(item["name"] or "").casefold(),
        }:
            return True
    return False


def _term_dict(row: Any) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "objectCode": row["object_code"],
        "objectName": row["object_name"] or row["object_code"],
        "dataSourceId": int(row["data_source_id"]),
        "dataSourceName": row["data_source_name"] or "",
        "term": row["term"],
        "kind": row["kind"],
        "weight": int(row["weight"]),
        "status": row["status"],
        "note": row["note"],
        "createdBy": row["created_by"],
        "createdAt": str(row["created_at"]),
        "updatedAt": str(row["updated_at"]),
    }


def list_terms(
    platform_db: PlatformDb,
    ontology_id: int,
    *,
    object_code: str = "",
    status: str = "",
) -> dict[str, Any]:
    with connect(platform_db) as conn:
        if conn.execute("select id from ontology where id = ?", (ontology_id,)).fetchone() is None:
            raise GlossaryError(f"本体不存在: {ontology_id}", 404)
        objects = _ontology_objects(conn, ontology_id)
        if not table_exists(conn, "glossary_term"):
            return {"items": [], "objects": objects, "kinds": list(TERM_KINDS), "statuses": list(TERM_STATUSES)}
        filters: list[str] = []
        params: list[Any] = []
        if object_code:
            filters.append("gt.object_code = ?")
            params.append(object_code)
        if status:
            if status not in _STATUS_SET:
                raise GlossaryError(f"术语状态必须是 active 或 disabled: {status}")
            filters.append("gt.status = ?")
            params.append(status)
        extra = f" and {' and '.join(filters)}" if filters else ""
        rows = conn.execute(
            f"""
            select gt.*, ds.name as data_source_name, bo.name as object_name
            from glossary_term gt
            join business_object bo
              on bo.code = gt.object_code
             and bo.ontology_id = ?
            join source_table st on st.id = bo.source_table_id
             and st.data_source_id = gt.data_source_id
            join data_source ds on ds.id = gt.data_source_id
            where 1 = 1{extra}
            order by gt.object_code, gt.weight desc, gt.term
            """,
            (ontology_id, *params),
        ).fetchall()
        return {
            "items": [_term_dict(row) for row in rows],
            "objects": objects,
            "kinds": list(TERM_KINDS),
            "statuses": list(TERM_STATUSES),
        }


def create_term(
    platform_db: PlatformDb,
    ontology_id: int,
    *,
    object_code: str,
    term: str,
    kind: str = "synonym",
    weight: Any = 100,
    status: str = "active",
    note: str = "",
    actor: str = "system",
) -> dict[str, Any]:
    value = _clean_term(term)
    kind_value = _clean_kind(kind)
    status_value = _clean_status(status)
    weight_value = _clean_weight(weight)
    with connect(platform_db) as conn:
        target = _object_target(conn, ontology_id, object_code)
        objects = _ontology_objects(conn, ontology_id)
        if _conflicts_with_canonical_name(objects, object_code, value):
            raise GlossaryError(f"术语与另一个业务对象的编码或名称冲突: {value}", 409)
        existing = conn.execute(
            "select id from glossary_term where data_source_id = ? and object_code = ? and term_key = ?",
            (target["data_source_id"], object_code, _term_key(value)),
        ).fetchone()
        if existing is not None:
            raise GlossaryError(f"该对象已登记术语: {value}", 409)
        now = format_moment(utc_now())
        conn.execute(
            """
            insert into glossary_term (
                data_source_id, object_code, term, term_key, kind, weight, status, note,
                created_by, created_at, updated_at
            ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                target["data_source_id"],
                object_code,
                value,
                _term_key(value),
                kind_value,
                weight_value,
                status_value,
                str(note or "").strip(),
                actor,
                now,
                now,
            ),
        )
        term_id = last_insert_id(conn)
        conn.execute(
            "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
            (
                actor,
                "create_glossary_term",
                "glossary_term",
                str(term_id),
                json.dumps(
                    {"objectCode": object_code, "term": value, "kind": kind_value},
                    ensure_ascii=False,
                ),
            ),
        )
        row = conn.execute(
            """
            select gt.*, ds.name as data_source_name, bo.name as object_name
            from glossary_term gt
            join data_source ds on ds.id = gt.data_source_id
            join business_object bo on bo.code = gt.object_code and bo.ontology_id = ?
            where gt.id = ?
            """,
            (ontology_id, term_id),
        ).fetchone()
        return _term_dict(row)


def update_term(
    platform_db: PlatformDb,
    ontology_id: int,
    term_id: int,
    *,
    term: str | None = None,
    kind: str | None = None,
    weight: Any = None,
    status: str | None = None,
    note: str | None = None,
    actor: str = "system",
) -> dict[str, Any]:
    with connect(platform_db) as conn:
        row = conn.execute(
            """
            select gt.*, bo.name as object_name, ds.name as data_source_name
            from glossary_term gt
            join business_object bo on bo.code = gt.object_code and bo.ontology_id = ?
            join data_source ds on ds.id = gt.data_source_id
            where gt.id = ?
            """,
            (ontology_id, term_id),
        ).fetchone()
        if row is None:
            raise GlossaryError(f"术语不存在: {term_id}", 404)
        value = _clean_term(term) if term is not None else row["term"]
        kind_value = _clean_kind(kind) if kind is not None else row["kind"]
        status_value = _clean_status(status) if status is not None else row["status"]
        weight_value = _clean_weight(weight) if weight is not None else int(row["weight"])
        note_value = str(note if note is not None else row["note"]).strip()
        if term is not None:
            objects = _ontology_objects(conn, ontology_id)
            if _conflicts_with_canonical_name(objects, row["object_code"], value):
                raise GlossaryError(f"术语与另一个业务对象的编码或名称冲突: {value}", 409)
            duplicate = conn.execute(
                "select id from glossary_term"
                " where data_source_id = ? and object_code = ? and term_key = ? and id <> ?",
                (row["data_source_id"], row["object_code"], _term_key(value), term_id),
            ).fetchone()
            if duplicate is not None:
                raise GlossaryError(f"该对象已登记术语: {value}", 409)
        conn.execute(
            """
            update glossary_term
            set term = ?, term_key = ?, kind = ?, weight = ?, status = ?, note = ?, updated_at = ?
            where id = ?
            """,
            (
                value,
                _term_key(value),
                kind_value,
                weight_value,
                status_value,
                note_value,
                format_moment(utc_now()),
                term_id,
            ),
        )
        conn.execute(
            "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
            (
                actor,
                "update_glossary_term",
                "glossary_term",
                str(term_id),
                json.dumps(
                    {
                        "objectCode": row["object_code"],
                        "before": {
                            "term": row["term"],
                            "kind": row["kind"],
                            "weight": int(row["weight"]),
                            "status": row["status"],
                        },
                        "after": {
                            "term": value,
                            "kind": kind_value,
                            "weight": weight_value,
                            "status": status_value,
                        },
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        updated = conn.execute(
            """
            select gt.*, ds.name as data_source_name, bo.name as object_name
            from glossary_term gt
            join data_source ds on ds.id = gt.data_source_id
            join business_object bo on bo.code = gt.object_code and bo.ontology_id = ?
            where gt.id = ?
            """,
            (ontology_id, term_id),
        ).fetchone()
        return _term_dict(updated)


def delete_term(platform_db: PlatformDb, ontology_id: int, term_id: int, actor: str = "system") -> dict[str, Any]:
    with connect(platform_db) as conn:
        row = conn.execute(
            """
            select gt.*, bo.name as object_name
            from glossary_term gt
            join business_object bo on bo.code = gt.object_code and bo.ontology_id = ?
            where gt.id = ?
            """,
            (ontology_id, term_id),
        ).fetchone()
        if row is None:
            raise GlossaryError(f"术语不存在: {term_id}", 404)
        conn.execute("delete from glossary_term where id = ?", (term_id,))
        conn.execute(
            "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
            (
                actor,
                "delete_glossary_term",
                "glossary_term",
                str(term_id),
                json.dumps(
                    {"objectCode": row["object_code"], "term": row["term"]},
                    ensure_ascii=False,
                ),
            ),
        )
        return {"deleted": True, "term": row["term"], "objectCode": row["object_code"]}


def preview(platform_db: PlatformDb, ontology_id: int, query: str) -> dict[str, Any]:
    """Which object a question resolves to, and why.

    No default object is returned here. Falling back to "the most connected object" is a
    reasonable answer for some questions and a misleading one for a vocabulary preview:
    the reader is asking whether their wording is understood, not what would happen if it
    were not.
    """
    text = str(query or "").strip()
    if not text:
        raise GlossaryError("请输入要检查的说法。")
    vocabulary = load_vocabulary(platform_db, ontology_id=ontology_id)
    match = vocabulary.detect_match(text)
    if match is None:
        return {
            "query": text,
            "matched": False,
            "objectCode": "",
            "objectName": "",
            "matchedBy": "",
            "matchedTerm": "",
        }
    term, matched_by, matched_text = match
    return {
        "query": text,
        "matched": True,
        "objectCode": term.code,
        "objectName": term.name,
        "matchedBy": matched_by,
        "matchedTerm": matched_text,
    }
