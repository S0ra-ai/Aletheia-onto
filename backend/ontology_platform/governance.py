from __future__ import annotations

import json
import re
from typing import Any

from .context import PlatformDb
from .database import connect, last_insert_id
from .model_lifecycle import require_editable_model
from .ontology import business_rule_row, mapping_target_codes, semantic_mapping_row
from .pagination import page_block, resolve_page
from .relations import MAPPING_COLUMN_TO_ATTRIBUTE, MAPPING_TABLE_TO_OBJECT
from .release_readiness import assess_ontology_release_readiness
from .schema import dialect_of, quote_identifier, table_exists
from .semantic_kernel import validate_rule_expression
from .type_hierarchy import inherited_rule_scopes

VALID_MAPPING_STATUSES = {"pending", "confirmed", "rejected"}
MAX_MAPPING_REVIEW_SELECTION = 200


class MappingReviewError(ValueError):
    """A review request whose selection is invalid or no longer pending."""

    def __init__(self, message: str, *, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


VALID_ONTOLOGY_STATUSES = {"draft", "reviewing", "published", "deprecated"}
VALID_RULE_TYPES = {"validation", "derivation", "transition", "risk", "recommendation", "permission"}
VALID_RULE_SEVERITIES = {"info", "warning", "blocking"}
# A rule's own lifecycle, which is not the ontology's: a rule is `disabled`, an
# ontology is `deprecated`, and offering one vocabulary where the other belongs is how
# the rule form came to offer 草案／已发布 while the API accepts 停用.
VALID_RULE_STATUSES = {"draft", "published", "disabled"}

# Explicit declaration columns: IDs and creation times belong to the new version.
# Instance observations, events, decisions and conversations are never copied.
_VERSIONED_DECLARATIONS = (
    (
        "aggregates",
        "cross_object_aggregate",
        (
            "scope_object_code",
            "name",
            "function",
            "target_table",
            "target_column",
            "group_column",
            "value_column",
            "exclude_self",
            "self_column",
            "filter_column",
            "filter_value",
            "description",
            "target_data_source_id",
        ),
    ),
    ("axioms", "ontology_axiom", ("code", "kind", "subject", "object", "note")),
    (
        "eventTypes",
        "business_event_type",
        ("object_code", "code", "name", "category", "payload_fields", "description"),
    ),
    (
        "crossSourceLinks",
        "cross_source_link",
        (
            "name",
            "primary_object_code",
            "secondary_data_source_id",
            "secondary_table",
            "match_keys",
            "prefix",
            "merge_strategy",
            "require_unique",
            "description",
        ),
    ),
    (
        "permissionPolicies",
        "permission_policy",
        (
            "role_id",
            "object_code",
            "can_read",
            "can_write",
            "can_execute",
            "can_delete",
            "filter_expression",
            "description",
        ),
    ),
)


def _validate_rule_write(rule_type: str, severity: str, expression: str) -> None:
    """Reject rules that could never be evaluated.

    The kernel now fails closed, so an unparseable expression would turn into a
    permanent "not passed" verdict. Catching it at write time keeps the failure
    at the point where a human can fix it.
    """
    if rule_type not in VALID_RULE_TYPES:
        raise ValueError(f"不支持的规则类型: {rule_type}")
    if severity not in VALID_RULE_SEVERITIES:
        raise ValueError(f"不支持的规则严重级别: {severity}")
    validation = validate_rule_expression(expression)
    if not validation["valid"]:
        raise ValueError(f"规则表达式不可执行: {validation['error']}")


def list_semantic_mappings(
    platform_db: PlatformDb,
    ontology_id: int,
    status: str | None = None,
    *,
    limit: int | None = None,
    offset: int | None = None,
) -> dict[str, Any]:
    """Mappings of one ontology, oldest first, optionally one page of them.

    This is the list with the largest realistic length in the platform: a row is written per
    mapped column, so a legacy schema with five hundred tables produces tens of thousands of
    them on the queue that gates publication. `limit` is what stops that queue from being
    rendered into a browser in one piece; without it the response is what it always was.
    """
    resolved_limit, resolved_offset = resolve_page(limit, offset)
    with connect(platform_db) as conn:
        _require_ontology(conn, ontology_id)
        params: list[Any] = [ontology_id]
        status_filter = ""
        if status:
            status_filter = " and status = ?"
            params.append(status)
        total = int(
            conn.execute(
                f"select count(*) as count from semantic_mapping where ontology_id = ? {status_filter}",
                tuple(params),
            ).fetchone()["count"]
        )
        # Built once rather than per row: the ids inside `target_ref` are the same two
        # tables for every mapping of this ontology.
        codes = mapping_target_codes(conn, ontology_id)
        paging = "" if resolved_limit is None else "limit ? offset ?"
        page_params = () if resolved_limit is None else (resolved_limit, resolved_offset)
        rows = conn.execute(
            f"""
            select id, ontology_id, mapping_type, source_ref, target_ref, confidence, status,
                   evidence, reviewer, reviewed_at, created_at
            from semantic_mapping
            where ontology_id = ?
            {status_filter}
            order by id
            {paging}
            """,
            (*params, *page_params),
        ).fetchall()
        return {
            "ontologyId": ontology_id,
            # Through the same serializer the ontology summary uses, so the review page and
            # the model page describe one mapping the same way. Returning `dict(row)` sent
            # only the snake_case wire columns, and the review table asks for the decoded
            # ones -- five of its seven columns were blank for every row.
            "items": [semantic_mapping_row(row, codes) for row in rows],
            "pagination": page_block(limit=resolved_limit, offset=resolved_offset, total=total, returned=len(rows)),
        }


def review_semantic_mapping(
    platform_db: PlatformDb,
    mapping_id: int,
    status: str,
    reviewer: str,
    note: str = "",
) -> dict[str, Any]:
    _validate_mapping_status(status)
    with connect(platform_db) as conn:
        mapping = conn.execute("select * from semantic_mapping where id = ?", (mapping_id,)).fetchone()
        if mapping is None:
            raise ValueError(f"语义映射不存在: {mapping_id}")
        require_editable_model(
            conn, int(mapping["ontology_id"]), message="已发布本体的语义映射不可直接审核，请派生新版本。"
        )
        mapping = conn.execute("select * from semantic_mapping where id = ?", (mapping_id,)).fetchone()
        if mapping is None:
            raise ValueError(f"语义映射不存在: {mapping_id}")
        evidence = append_review_note(mapping["evidence"], note)
        conn.execute(
            """
            update semantic_mapping
            set status = ?, reviewer = ?, reviewed_at = current_timestamp, evidence = ?
            where id = ?
            """,
            (status, reviewer, evidence, mapping_id),
        )
        conn.execute(
            "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
            (
                reviewer,
                "review_semantic_mapping",
                "semantic_mapping",
                str(mapping_id),
                json.dumps({"status": status, "note": note}, ensure_ascii=False),
            ),
        )
        return dict(conn.execute("select * from semantic_mapping where id = ?", (mapping_id,)).fetchone())


def bulk_review_semantic_mappings(
    platform_db: PlatformDb,
    ontology_id: int,
    status: str,
    reviewer: str,
    note: str = "",
    *,
    mapping_ids: list[int] | None = None,
) -> dict[str, Any]:
    """Review all pending mappings, or an explicit pending selection atomically.

    Omission preserves the original whole-ontology operation. An empty, foreign or
    already-reviewed selection is refused rather than silently changing its scope.
    """
    _validate_mapping_status(status)
    if mapping_ids is not None and (
        not 1 <= len(mapping_ids) <= MAX_MAPPING_REVIEW_SELECTION
        or any(type(item) is not int or not 0 < item <= 2**63 - 1 for item in mapping_ids)
        or len(set(mapping_ids)) != len(mapping_ids)
    ):
        raise MappingReviewError(f"请选择 1 至 {MAX_MAPPING_REVIEW_SELECTION} 条不重复的有效映射。")
    with connect(platform_db) as conn:
        require_editable_model(conn, ontology_id, message="已发布本体的语义映射不可直接审核，请派生新版本。")
        selection = (
            " and status = 'pending'"
            if mapping_ids is None
            else (" and id in (" + ",".join("?" for _ in mapping_ids) + ")")
        )
        # A locking read avoids an earlier MySQL snapshot and holds the selected rows
        # until every status, reviewer, note and audit record has been committed.
        locking = "" if dialect_of(conn) == "sqlite" else " for update"
        rows = conn.execute(
            f"select id, evidence, status from semantic_mapping where ontology_id = ?{selection} order by id{locking}",
            (ontology_id, *(mapping_ids or [])),
        ).fetchall()
        if mapping_ids is not None:
            if len(rows) != len(mapping_ids):
                raise MappingReviewError("所选映射不存在或不属于当前本体，请刷新后重新选择。", status=409)
            if any(row["status"] != "pending" for row in rows):
                raise MappingReviewError("所选映射已被审核，请刷新后重新选择。", status=409)
        for row in rows:
            conn.execute(
                """
                update semantic_mapping
                set status = ?, reviewer = ?, reviewed_at = current_timestamp, evidence = ?
                where id = ?
                """,
                (status, reviewer, append_review_note(row["evidence"], note), row["id"]),
            )
        conn.execute(
            "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
            (
                reviewer,
                "bulk_review_semantic_mappings",
                "ontology",
                str(ontology_id),
                json.dumps(
                    {
                        "status": status,
                        "count": len(rows),
                        "note": note,
                        "scope": "all_pending" if mapping_ids is None else "selection",
                        **({"mappingIds": sorted(mapping_ids)} if mapping_ids is not None else {}),
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        return {"ontologyId": ontology_id, "status": status, "reviewedCount": len(rows)}


class ReleaseGateBlocked(ValueError):
    """Publishing was refused by a release gate, which `force=True` can override.

    Distinct from the other reasons publishing is refused -- a missing ontology, a draft
    that is not in a publishable state, unreviewed mappings. `--force` cannot fix any of
    those, and offering it for them sends the reader to a flag that will not help.
    """


def publish_ontology(
    platform_db: PlatformDb,
    ontology_id: int,
    publisher: str,
    force: bool = False,
) -> dict[str, Any]:
    """Publish an ontology version after the release gates pass.

    `force` records an explicit override in the audit log so a deliberate
    business decision to publish with open warnings stays traceable.
    """
    with connect(platform_db) as conn:
        ontology = _require_ontology(conn, ontology_id)
        if ontology["status"] == "published":
            return _ontology_publication_summary(conn, ontology_id)
        if ontology["status"] not in {"draft", "reviewing"}:
            raise ValueError(f"当前本体状态不可发布: {ontology['status']}")
        pending_count = conn.execute(
            "select count(*) as count from semantic_mapping where ontology_id = ? and status = 'pending'",
            (ontology_id,),
        ).fetchone()["count"]
        if pending_count:
            raise ValueError(f"仍有 {pending_count} 条语义映射待审核，不能发布本体。")
        confirmed_count = conn.execute(
            "select count(*) as count from semantic_mapping where ontology_id = ? and status = 'confirmed'",
            (ontology_id,),
        ).fetchone()["count"]
        if confirmed_count == 0:
            raise ValueError("没有已确认的语义映射，不能发布本体。")

    # Assessed outside the write transaction because readiness reads the live
    # source databases for drift detection.
    readiness = _assess_release_gates(platform_db, ontology_id)
    blockers = [gate for gate in readiness["gates"] if gate["severity"] == "blocker" and not gate["passed"]]
    if blockers and not force:
        blocker_summary = "；".join(f"{gate['name']}: {gate['evidence']}" for gate in blockers[:5])
        raise ReleaseGateBlocked(f"发布门禁未通过，存在 {len(blockers)} 项阻断项，不能发布本体。{blocker_summary}")

    with connect(platform_db) as conn:
        # Re-checked inside the *writing* transaction, because everything above it was read
        # outside one. The counts at the top of this function and the gate assessment below
        # them ran in two other connections, and a connection is a transaction boundary: a
        # mapping reviewed in between is invisible to both. The race is concrete and it goes
        # the wrong way -- one administrator's publish validates with every mapping confirmed,
        # a second rejects them, and the first then publishes an ontology whose stated
        # precondition ("没有已确认的语义映射，不能发布本体") is false at the moment it is
        # written. Silently: the audit row records the counts as they were when it started.
        #
        # Re-reading here closes the window without a lock and without a transaction spanning
        # the gate assessment, which cannot be inside one -- it reads the live source databases
        # for drift.
        # Draft authoring holds the same row through its entire transaction. Acquire it
        # before re-reading mappings, so a model editor cannot invalidate a review between
        # this final check and the publication write.
        conn.execute("update ontology set status = status where id = ?", (ontology_id,))
        reread = _require_ontology(conn, ontology_id)
        if reread["status"] == "published":
            # Idempotent, and the honest answer: somebody else published this version while
            # this call was assessing gates, so the outcome the caller asked for is already
            # true.
            return _ontology_publication_summary(conn, ontology_id)
        pending_now = conn.execute(
            "select count(*) as count from semantic_mapping where ontology_id = ? and status = 'pending'",
            (ontology_id,),
        ).fetchone()["count"]
        confirmed_now = conn.execute(
            "select count(*) as count from semantic_mapping where ontology_id = ? and status = 'confirmed'",
            (ontology_id,),
        ).fetchone()["count"]
        if pending_now or confirmed_now == 0:
            raise ValueError(
                "发布前复核发现语义映射已被改动"
                f"（待审核 {pending_now} 条、已确认 {confirmed_now} 条），本次发布已取消。"
                "请重新确认映射后再发布——判定会引用这份模型，不能在审核结果变过之后发布。"
            )

        conn.execute(
            "update ontology set status = 'published', published_at = current_timestamp where id = ?",
            (ontology_id,),
        )
        conn.execute(
            "update business_object set status = 'confirmed' where ontology_id = ?",
            (ontology_id,),
        )
        conn.execute(
            "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
            (
                publisher,
                "publish_ontology",
                "ontology",
                str(ontology_id),
                json.dumps(
                    {
                        # The count re-read inside the transaction, which is the one the write
                        # actually proceeded on. The earlier reading is what the checks above
                        # used and may differ by now -- recording it would make the audit row
                        # disagree with the state it describes.
                        "confirmedMappings": confirmed_now,
                        "releaseStatus": readiness["status"],
                        "passedGates": readiness["summary"]["passedGates"],
                        "totalGates": readiness["summary"]["totalGates"],
                        "blockers": len(blockers),
                        "warnings": readiness["summary"]["warnings"],
                        "forced": bool(force and blockers),
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        summary = _ontology_publication_summary(conn, ontology_id)
    summary["releaseReadiness"] = {
        "status": readiness["status"],
        "passedGates": readiness["summary"]["passedGates"],
        "totalGates": readiness["summary"]["totalGates"],
        "blockers": len(blockers),
        "warnings": readiness["summary"]["warnings"],
        "forced": bool(force and blockers),
    }
    return summary


def _assess_release_gates(platform_db: PlatformDb, ontology_id: int) -> dict[str, Any]:
    return assess_ontology_release_readiness(platform_db, ontology_id)


def validate_version_label(version: str) -> str:
    """Normalize a user-supplied version label, or refuse it with an actionable sentence."""
    raw_version = version
    version = version.strip()
    if not 1 <= len(version) <= 50 or re.search(r"[\x00-\x1f\x7f-\x9f]", raw_version):
        raise ValueError("版本号须为 1 至 50 个字符，且不能包含控制字符。")
    return version


def derive_ontology_version(
    platform_db: PlatformDb,
    source_ontology_id: int,
    version: str,
    actor: str,
) -> dict[str, Any]:
    version = validate_version_label(version)
    with connect(platform_db) as conn:
        source = _require_ontology(conn, source_ontology_id)
        if source["status"] != "published":
            raise ValueError("只能从已发布本体派生新版本。")
        existing = conn.execute(
            "select id from ontology where name = ? and version = ?",
            (source["name"], version),
        ).fetchone()
        if existing is not None:
            raise ValueError(f"本体版本已存在: {source['name']} {version}")

        conn.execute(
            "insert into ontology (name, domain, version, status) values (?, ?, ?, 'draft')",
            (source["name"], source["domain"], version),
        )
        new_ontology_id = last_insert_id(conn)

        object_id_map: dict[int, int] = {}
        attribute_id_map: dict[int, int] = {}
        value_type_count = _copy_value_types(conn, source_ontology_id, new_ontology_id)
        metric_count = _copy_metrics(conn, source_ontology_id, new_ontology_id)
        operation_count = _copy_operation_types(conn, source_ontology_id, new_ontology_id)
        _copy_business_objects(conn, source_ontology_id, new_ontology_id, object_id_map, attribute_id_map)
        relation_count = _copy_business_relations(conn, source_ontology_id, new_ontology_id, object_id_map)
        mapping_count = _copy_semantic_mappings(
            conn, source_ontology_id, new_ontology_id, object_id_map, attribute_id_map, source["version"]
        )
        rule_count = _copy_business_rules(conn, source_ontology_id, new_ontology_id)
        workflow_count = _copy_workflows(conn, source_ontology_id, new_ontology_id)
        copied_counts = {
            "objects": len(object_id_map),
            "attributes": len(attribute_id_map),
            "valueTypes": value_type_count,
            "metrics": metric_count,
            "operationTypes": operation_count,
            "relations": relation_count,
            "mappings": mapping_count,
            "rules": rule_count,
            "workflows": workflow_count,
            **_copy_versioned_declarations(conn, source_ontology_id, new_ontology_id),
            **_copy_knowledge(conn, source_ontology_id, new_ontology_id),
        }

        conn.execute(
            "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
            (
                actor,
                "derive_ontology_version",
                "ontology",
                str(source_ontology_id),
                json.dumps(
                    {
                        "newOntologyId": new_ontology_id,
                        "sourceVersion": source["version"],
                        "newVersion": version,
                        **copied_counts,
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        summary = _ontology_derivation_summary(conn, new_ontology_id, source_ontology_id, mapping_count, rule_count)
        summary["copiedCounts"] = copied_counts
        return summary


def list_business_rules(
    platform_db: PlatformDb,
    ontology_id: int,
    *,
    limit: int | None = None,
    offset: int | None = None,
) -> dict[str, Any]:
    """Rules of one ontology, by priority, optionally one page of them."""
    resolved_limit, resolved_offset = resolve_page(limit, offset)
    with connect(platform_db) as conn:
        _require_ontology(conn, ontology_id)
        total = int(
            conn.execute(
                "select count(*) as count from business_rule where ontology_id = ?", (ontology_id,)
            ).fetchone()["count"]
        )
        paging = "" if resolved_limit is None else "limit ? offset ?"
        page_params = () if resolved_limit is None else (resolved_limit, resolved_offset)
        rows = conn.execute(
            f"""
            select id, ontology_id, code, name, rule_type, scope_object_code, expression,
                   severity, natural_language, status, priority, category,
                   effective_start, effective_end, depends_on
            from business_rule
            where ontology_id = ?
            order by priority desc, code
            {paging}
            """,
            (ontology_id, *page_params),
        ).fetchall()
        # Through the same serializer the ontology summary uses. Returning `dict(row)` sent
        # only the wire columns, and the rule table asks for the decoded ones -- 类型 /
        # 适用对象 / 业务说明 were blank for every row. The serializer existed the whole
        # time, four hundred lines away, and this endpoint did not call it. Same shape of
        # mistake as the mapping review queue, found the same way: by giving the table a row
        # to draw, because an empty table makes every column look correct.
        return {
            "ontologyId": ontology_id,
            "items": [business_rule_row(row) for row in rows],
            "pagination": page_block(limit=resolved_limit, offset=resolved_offset, total=total, returned=len(rows)),
        }


def get_business_rule(platform_db: PlatformDb, ontology_id: int, rule_id: int) -> dict[str, Any]:
    with connect(platform_db) as conn:
        _require_ontology(conn, ontology_id)
        rule = conn.execute(
            "select id, ontology_id, code, name, rule_type, scope_object_code, expression,"
            " severity, natural_language, status, priority, category,"
            " effective_start, effective_end, depends_on from business_rule where id = ? and ontology_id = ?",
            (rule_id, ontology_id),
        ).fetchone()
        if rule is None:
            raise ValueError(f"规则不存在: {rule_id}")
        # Decoded, like the list beside it. A write returns the row it wrote, and the screen
        # that called it reads the same field names -- the create path was sending
        # `rule_type` while the page read `ruleType`, which the response contract caught
        # after the list endpoint had already been fixed.
        return business_rule_row(rule)


def update_business_rule(
    platform_db: PlatformDb,
    ontology_id: int,
    rule_id: int,
    code: str,
    name: str,
    rule_type: str,
    scope_object_code: str,
    expression: str,
    severity: str,
    natural_language: str,
    actor: str,
    status: str = "published",
    priority: int = 0,
    category: str = "",
    effective_start: str | None = None,
    effective_end: str | None = None,
    depends_on: str | None = None,
) -> dict[str, Any]:
    _validate_rule_write(rule_type, severity, expression)
    with connect(platform_db) as conn:
        require_editable_model(conn, ontology_id, message="已发布本体的规则不可直接修改，请派生新版本。")
        existing = conn.execute(
            "select id from business_rule where id = ? and ontology_id = ?",
            (rule_id, ontology_id),
        ).fetchone()
        if existing is None:
            raise ValueError(f"规则不存在: {rule_id}")
        scope = conn.execute(
            "select id from business_object where ontology_id = ? and code = ?",
            (ontology_id, scope_object_code),
        ).fetchone()
        if scope is None:
            raise ValueError(f"规则适用业务对象不存在: {scope_object_code}")
        depends = depends_on if depends_on is not None else "[]"
        conn.execute(
            """
            update business_rule
            set code = ?, name = ?, rule_type = ?, scope_object_code = ?,
                expression = ?, severity = ?, natural_language = ?, status = ?,
                priority = ?, category = ?, effective_start = ?, effective_end = ?, depends_on = ?
            where id = ? and ontology_id = ?
            """,
            (
                code,
                name,
                rule_type,
                scope_object_code,
                expression,
                severity,
                natural_language,
                status,
                priority,
                category,
                effective_start,
                effective_end,
                depends,
                rule_id,
                ontology_id,
            ),
        )
        rule = conn.execute("select * from business_rule where id = ?", (rule_id,)).fetchone()
        conn.execute(
            "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
            (
                actor,
                "update_business_rule",
                "business_rule",
                str(rule_id),
                json.dumps({"code": code, "scope": scope_object_code}, ensure_ascii=False),
            ),
        )
        return business_rule_row(rule)


def delete_business_rule(
    platform_db: PlatformDb, ontology_id: int, rule_id: int, actor: str = "system"
) -> dict[str, Any]:
    with connect(platform_db) as conn:
        require_editable_model(conn, ontology_id, message="已发布本体的规则不可直接删除，请派生新版本。")
        rule = conn.execute(
            "select id, code from business_rule where id = ? and ontology_id = ?",
            (rule_id, ontology_id),
        ).fetchone()
        if rule is None:
            raise ValueError(f"规则不存在: {rule_id}")
        conn.execute("delete from business_rule where id = ? and ontology_id = ?", (rule_id, ontology_id))
        conn.execute(
            "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
            (
                actor,
                "delete_business_rule",
                "business_rule",
                str(rule_id),
                json.dumps({"code": rule["code"]}, ensure_ascii=False),
            ),
        )
        return {"deleted": True, "ruleId": rule_id, "code": rule["code"]}


def toggle_business_rule_status(
    platform_db: PlatformDb, ontology_id: int, rule_id: int, status: str, actor: str = "system"
) -> dict[str, Any]:
    if status not in VALID_RULE_STATUSES:
        raise ValueError(f"不支持的状态: {status}")
    with connect(platform_db) as conn:
        require_editable_model(conn, ontology_id, message="已发布本体的规则不可直接修改，请派生新版本。")
        rule = conn.execute(
            "select id from business_rule where id = ? and ontology_id = ?",
            (rule_id, ontology_id),
        ).fetchone()
        if rule is None:
            raise ValueError(f"规则不存在: {rule_id}")
        conn.execute(
            "update business_rule set status = ? where id = ? and ontology_id = ?",
            (status, rule_id, ontology_id),
        )
        conn.execute(
            "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
            (
                actor,
                "toggle_business_rule_status",
                "business_rule",
                str(rule_id),
                json.dumps({"status": status}, ensure_ascii=False),
            ),
        )
        return {"ruleId": rule_id, "status": status}


def upsert_business_rule(
    platform_db: PlatformDb,
    ontology_id: int,
    code: str,
    name: str,
    rule_type: str,
    scope_object_code: str,
    expression: str,
    severity: str,
    natural_language: str,
    actor: str,
    status: str = "published",
    priority: int = 0,
    category: str = "",
    effective_start: str | None = None,
    effective_end: str | None = None,
    depends_on: str | None = None,
    overrides: str = "",
) -> dict[str, Any]:
    _validate_rule_write(rule_type, severity, expression)
    with connect(platform_db) as conn:
        require_editable_model(conn, ontology_id, message="已发布本体的规则不可直接修改，请派生新版本。")
        scope = conn.execute(
            "select id from business_object where ontology_id = ? and code = ?",
            (ontology_id, scope_object_code),
        ).fetchone()
        if scope is None:
            raise ValueError(f"规则适用业务对象不存在: {scope_object_code}")
        if overrides:
            _validate_override(conn, ontology_id, code, scope_object_code, overrides)
        depends = depends_on if depends_on is not None else "[]"
        conn.execute(
            """
            insert into business_rule (
                ontology_id, code, name, rule_type, scope_object_code,
                expression, severity, natural_language, status,
                priority, category, effective_start, effective_end, depends_on, overrides
            )
            values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            on conflict(ontology_id, code) do update set
                name = excluded.name,
                rule_type = excluded.rule_type,
                scope_object_code = excluded.scope_object_code,
                expression = excluded.expression,
                severity = excluded.severity,
                natural_language = excluded.natural_language,
                status = excluded.status,
                priority = excluded.priority,
                category = excluded.category,
                effective_start = excluded.effective_start,
                effective_end = excluded.effective_end,
                depends_on = excluded.depends_on,
                overrides = excluded.overrides
            """,
            (
                ontology_id,
                code,
                name,
                rule_type,
                scope_object_code,
                expression,
                severity,
                natural_language,
                status,
                priority,
                category,
                effective_start,
                effective_end,
                depends,
                overrides,
            ),
        )
        rule = conn.execute(
            "select * from business_rule where ontology_id = ? and code = ?",
            (ontology_id, code),
        ).fetchone()
        conn.execute(
            "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
            (
                actor,
                "upsert_business_rule",
                "business_rule",
                str(rule["id"]),
                json.dumps({"code": code, "scope": scope_object_code}, ensure_ascii=False),
            ),
        )
        return business_rule_row(rule)


def _validate_override(conn: Any, ontology_id: int, code: str, scope_object_code: str, overrides: str) -> None:
    """Check that an override declaration names a rule this object actually inherits.

    Refused up front for two reasons. A typo would otherwise silently supersede
    nothing, leaving the author believing the ancestor's rule is disabled when it is
    still blocking. And a declaration naming a rule outside the ancestry would
    disable a control on a type this object has no relationship to.
    """
    if overrides == code:
        raise ValueError(f"规则不能覆盖自身: {code}")
    target = conn.execute(
        "select scope_object_code from business_rule where ontology_id = ? and code = ?",
        (ontology_id, overrides),
    ).fetchone()
    if target is None:
        raise ValueError(f"被覆盖的规则不存在: {overrides}")
    ancestry = inherited_rule_scopes(conn, ontology_id, scope_object_code)[1:]
    if target["scope_object_code"] not in ancestry:
        raise ValueError(
            f"只能覆盖上级类型的规则。{overrides} 属于 {target['scope_object_code']}，"
            f"不在 {scope_object_code} 的上级链 {'、'.join(ancestry) or '(无)'} 中。"
        )


def _require_ontology(conn: Any, ontology_id: int) -> Any:
    ontology = conn.execute("select * from ontology where id = ?", (ontology_id,)).fetchone()
    if ontology is None:
        raise ValueError(f"本体不存在: {ontology_id}")
    return ontology


def _validate_mapping_status(status: str) -> None:
    if status not in VALID_MAPPING_STATUSES:
        raise ValueError(f"不支持的语义映射状态: {status}")


def append_review_note(evidence: str, note: str) -> str:
    """Append a review note without destroying structured value-mapping evidence."""
    if not note:
        return evidence
    if not evidence:
        return f"审核意见：{note}"
    # Value-domain mappings keep sourceValue in JSON. Appending prose made them
    # unreadable after derivation or any review carrying a note.
    try:
        structured = json.loads(evidence)
    except (TypeError, ValueError):
        structured = None
    if isinstance(structured, dict):
        notes = structured.get("reviewNotes", [])
        structured["reviewNotes"] = [*(notes if isinstance(notes, list) else [notes]), note]
        return json.dumps(structured, ensure_ascii=False)
    return f"{evidence}\n审核意见：{note}"


def _ontology_publication_summary(conn: Any, ontology_id: int) -> dict[str, Any]:
    ontology = _require_ontology(conn, ontology_id)
    mapping_counts = conn.execute(
        """
        select status, count(*) as count
        from semantic_mapping
        where ontology_id = ?
        group by status
        """,
        (ontology_id,),
    ).fetchall()
    return {
        "id": ontology["id"],
        "name": ontology["name"],
        "domain": ontology["domain"],
        "version": ontology["version"],
        "status": ontology["status"],
        "publishedAt": ontology["published_at"],
        "mappingCounts": {row["status"]: row["count"] for row in mapping_counts},
    }


def _copy_value_types(conn: Any, source_ontology_id: int, new_ontology_id: int) -> int:
    if not table_exists(conn.raw(), "business_value_type"):
        return 0
    rows = conn.execute(
        "select * from business_value_type where ontology_id = ? order by code",
        (source_ontology_id,),
    ).fetchall()
    for row in rows:
        conn.execute(
            """
            insert into business_value_type (
                ontology_id, code, name, base_type, description, example_value,
                enum_values, pattern, min_value, max_value, min_length, max_length, status
            ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_ontology_id,
                row["code"],
                row["name"],
                row["base_type"],
                row["description"],
                row["example_value"],
                row["enum_values"],
                row["pattern"],
                row["min_value"],
                row["max_value"],
                row["min_length"],
                row["max_length"],
                row["status"],
            ),
        )
    return len(rows)


def _copy_metrics(conn: Any, source_ontology_id: int, new_ontology_id: int) -> int:
    """Copy definitions but not certification.

    A certified formula is evidence about the version it was reviewed in. Copying the badge
    into a new version would let a derived model inherit a review it never had.
    """
    if not table_exists(conn, "business_metric"):
        return 0
    rows = conn.execute(
        "select * from business_metric where ontology_id = ? order by code",
        (source_ontology_id,),
    ).fetchall()
    for row in rows:
        conn.execute(
            """
            insert into business_metric (
                ontology_id, code, name, description, object_code, aggregation,
                measure_attribute_code, dimensions, filter_expression, status,
                certification_note, certified_by, certified_at, created_by, created_at, updated_at
            ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft', '', '', null, ?, current_timestamp, current_timestamp)
            """,
            (
                new_ontology_id,
                row["code"],
                row["name"],
                row["description"],
                row["object_code"],
                row["aggregation"],
                row["measure_attribute_code"],
                row["dimensions"],
                row["filter_expression"],
                row["created_by"] or "",
            ),
        )
    return len(rows)


def _copy_operation_types(conn: Any, source_ontology_id: int, new_ontology_id: int) -> int:
    if not table_exists(conn, "business_operation"):
        return 0
    rows = conn.execute(
        "select * from business_operation where ontology_id = ? order by code",
        (source_ontology_id,),
    ).fetchall()
    for row in rows:
        conn.execute(
            """
            insert into business_operation (
                ontology_id, code, name, description, object_code, operation_type,
                input_attributes, output_attributes, precondition_expression,
                requires_review, review_role, enabled, created_by, created_at, updated_at
            ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, current_timestamp, current_timestamp)
            """,
            (
                new_ontology_id,
                row["code"],
                row["name"],
                row["description"],
                row["object_code"],
                row["operation_type"],
                row["input_attributes"],
                row["output_attributes"],
                row["precondition_expression"],
                row["requires_review"],
                row["review_role"],
                row["enabled"],
                row["created_by"] or "",
            ),
        )
    return len(rows)


def _copy_business_objects(
    conn: Any,
    source_ontology_id: int,
    new_ontology_id: int,
    object_id_map: dict[int, int],
    attribute_id_map: dict[int, int],
) -> None:
    objects = conn.execute(
        """
        select *
        from business_object
        where ontology_id = ?
        order by id
        """,
        (source_ontology_id,),
    ).fetchall()
    for business_object in objects:
        conn.execute(
            """
            insert into business_object (
                ontology_id, code, name, description, source_table_id, resolver_spec, parent_object_code, status
            )
            values (?, ?, ?, ?, ?, ?, ?, 'draft')
            """,
            (
                new_ontology_id,
                business_object["code"],
                business_object["name"],
                business_object["description"],
                business_object["source_table_id"],
                business_object["resolver_spec"],
                business_object["parent_object_code"],
            ),
        )
        new_object_id = last_insert_id(conn)
        object_id_map[business_object["id"]] = new_object_id

        attributes = conn.execute(
            "select * from business_attribute where object_id = ? order by id",
            (business_object["id"],),
        ).fetchall()
        for attribute in attributes:
            conn.execute(
                """
                insert into business_attribute (
                    object_id, code, name, data_type, required, source_column_id, derived_expression, unit,
                    value_type_code
                )
                values (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_object_id,
                    attribute["code"],
                    attribute["name"],
                    attribute["data_type"],
                    attribute["required"],
                    attribute["source_column_id"],
                    attribute["derived_expression"],
                    attribute["unit"],
                    dict(attribute).get("value_type_code") or "",
                ),
            )
            attribute_id_map[attribute["id"]] = last_insert_id(conn)


def _copy_business_relations(
    conn: Any,
    source_ontology_id: int,
    new_ontology_id: int,
    object_id_map: dict[int, int],
) -> int:
    relations = conn.execute(
        "select * from business_relation where ontology_id = ? order by id",
        (source_ontology_id,),
    ).fetchall()
    for relation in relations:
        conn.execute(
            """
            insert into business_relation (
                ontology_id, source_object_id, target_object_id, code, name,
                relation_type, source_foreign_key_id, cardinality, relation_kind, optional,
                inference_reason, junction_table, junction_source_column, junction_target_column
            )
            values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_ontology_id,
                object_id_map[relation["source_object_id"]],
                object_id_map[relation["target_object_id"]],
                relation["code"],
                relation["name"],
                relation["relation_type"],
                relation["source_foreign_key_id"],
                relation["cardinality"],
                relation["relation_kind"],
                relation["optional"],
                relation["inference_reason"],
                relation["junction_table"],
                relation["junction_source_column"],
                relation["junction_target_column"],
            ),
        )
    return len(relations)


def _copy_semantic_mappings(
    conn: Any,
    source_ontology_id: int,
    new_ontology_id: int,
    object_id_map: dict[int, int],
    attribute_id_map: dict[int, int],
    source_version: str,
) -> int:
    mappings = conn.execute(
        "select * from semantic_mapping where ontology_id = ? order by id",
        (source_ontology_id,),
    ).fetchall()
    for mapping in mappings:
        conn.execute(
            """
            insert into semantic_mapping (
                ontology_id, mapping_type, source_ref, target_ref, confidence,
                status, evidence
            )
            values (?, ?, ?, ?, ?, 'pending', ?)
            """,
            (
                new_ontology_id,
                mapping["mapping_type"],
                mapping["source_ref"],
                (
                    _remap_mapping_target(mapping["target_ref"], object_id_map, attribute_id_map)
                    if mapping["mapping_type"] in {MAPPING_TABLE_TO_OBJECT, MAPPING_COLUMN_TO_ATTRIBUTE}
                    else mapping["target_ref"]
                ),
                mapping["confidence"],
                append_review_note(mapping["evidence"], f"由已发布版本 {source_version} 派生，需重新审核。"),
            ),
        )
    return len(mappings)


def _copy_business_rules(conn: Any, source_ontology_id: int, new_ontology_id: int) -> int:
    rules = conn.execute(
        "select * from business_rule where ontology_id = ? order by id",
        (source_ontology_id,),
    ).fetchall()
    for rule in rules:
        conn.execute(
            """
            insert into business_rule (
                ontology_id, code, name, rule_type, scope_object_code,
                expression, severity, natural_language, status,
                priority, category, effective_start, effective_end, depends_on, overrides
            )
            values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_ontology_id,
                rule["code"],
                rule["name"],
                rule["rule_type"],
                rule["scope_object_code"],
                rule["expression"],
                rule["severity"],
                rule["natural_language"],
                rule["status"],
                # These five were dropped, which changed behaviour rather than only losing
                # metadata: `priority` decides evaluation order, `effective_start`/`_end`
                # decide whether a rule applies at all, and `depends_on` is read by the
                # engine. A derived version therefore evaluated the same rules differently
                # from the version it came from -- and "the new version gives a different
                # verdict" is the one thing `derive` must not do silently.
                _rule_column(rule, "priority", 0),
                _rule_column(rule, "category", ""),
                _rule_column(rule, "effective_start", None),
                _rule_column(rule, "effective_end", None),
                _rule_column(rule, "depends_on", "[]"),
                _rule_column(rule, "overrides", ""),
            ),
        )
    return len(rules)


def _rule_column(row: Any, column: str, default: Any) -> Any:
    """One rule column, tolerating a database that predates it.

    `priority`, `category`, the effective dates and `depends_on` were added after
    `business_rule` shipped. A deployment that has not applied the column addition would
    otherwise fail every `derive` with a KeyError -- and an upgrade that breaks derivation is
    worse than one that derives without a column nobody set.
    """
    try:
        value = row[column]
    except (KeyError, IndexError):
        return default
    return default if value is None and default is not None else value


def _copy_workflows(conn: Any, source_ontology_id: int, new_ontology_id: int) -> int:
    """Copy workflow definitions, their states and their transitions.

    Previously not copied, and recorded in README as "工作流与本体版本脱钩". The consequence
    was concrete: deriving a new version produced an ontology whose objects had no state
    machine, so every instance entering it had nowhere to go -- and the failure appeared as
    "this object has no workflow", which reads as a modelling omission rather than as
    something `derive` dropped.

    **Instances are deliberately not copied.** A workflow *definition* is part of the model;
    an instance's current state is data about a specific contract. Copying instance states
    into a new version would assert that a contract is simultaneously at two points in two
    state machines, and reconciling that later requires knowing which one the business
    considers authoritative -- a question the platform cannot answer for them.

    Missing tables mean the feature was never used, which is zero workflows rather than an
    error: a deployment that never configured a workflow must still be able to derive.
    """
    if not table_exists(conn, "workflow_definition"):
        return 0

    definitions = conn.execute(
        "select * from workflow_definition where ontology_id = ? order by id",
        (source_ontology_id,),
    ).fetchall()

    for definition in definitions:
        conn.execute(
            """
            insert into workflow_definition (
                ontology_id, object_code, name, description, initial_state, status
            )
            values (?, ?, ?, ?, ?, ?)
            """,
            (
                new_ontology_id,
                definition["object_code"],
                definition["name"],
                definition["description"],
                definition["initial_state"],
                definition["status"],
            ),
        )
        new_workflow_id = last_insert_id(conn)

        for state in conn.execute(
            "select * from workflow_state where workflow_id = ? order by sort_order, id",
            (int(definition["id"]),),
        ).fetchall():
            conn.execute(
                """
                insert into workflow_state (
                    workflow_id, code, name, description, is_terminal, color, sort_order
                )
                values (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_workflow_id,
                    state["code"],
                    state["name"],
                    state["description"],
                    state["is_terminal"],
                    state["color"],
                    state["sort_order"],
                ),
            )

        for transition in conn.execute(
            "select * from workflow_transition where workflow_id = ? order by sort_order, id",
            (int(definition["id"]),),
        ).fetchall():
            conn.execute(
                """
                insert into workflow_transition (
                    workflow_id, from_state, to_state, action_code, name,
                    guard_expression, requires_review, review_role, sort_order
                )
                values (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_workflow_id,
                    transition["from_state"],
                    transition["to_state"],
                    transition["action_code"],
                    transition["name"],
                    # The guard is what makes a transition refusable. Dropping it would turn
                    # every gated transition into an open one, silently.
                    transition["guard_expression"],
                    transition["requires_review"],
                    transition["review_role"],
                    transition["sort_order"],
                ),
            )

    return len(definitions)


def _remap_mapping_target(target_ref: str, object_id_map: dict[int, int], attribute_id_map: dict[int, int]) -> str:
    """Map complete reference components once; IDs are not string prefixes."""
    match = re.fullmatch(r"business_object:(\d+)(?:\.attribute:(\d+))?", target_ref)
    if match is None:
        return target_ref
    object_id = int(match.group(1))
    remapped = f"business_object:{object_id_map.get(object_id, object_id)}"
    if match.group(2) is not None:
        attribute_id = int(match.group(2))
        remapped += f".attribute:{attribute_id_map.get(attribute_id, attribute_id)}"
    return remapped


def _copy_versioned_declarations(conn: Any, source_ontology_id: int, new_ontology_id: int) -> dict[str, int]:
    """Copy flat declarations, retaining source bindings and shared role IDs.

    Only policies scoped to the source version are selected. Global policies
    (ontology_id=0) continue to apply globally and must not be duplicated.
    """
    counts: dict[str, int] = {}
    dialect = dialect_of(conn)
    for key, table, columns in _VERSIONED_DECLARATIONS:
        counts[key] = 0
        if not table_exists(conn, table):
            continue
        fields = ", ".join(quote_identifier(column, dialect) for column in columns)
        rows = conn.execute(
            f"select {fields} from {table} where ontology_id = ? order by id",
            (source_ontology_id,),
        ).fetchall()
        for row in rows:
            conn.execute(
                f"insert into {table} (ontology_id, {fields}) values ({', '.join('?' for _ in range(len(columns) + 1))})",
                (new_ontology_id, *(row[column] for column in columns)),
            )
        counts[key] = len(rows)
    return counts


def _copy_knowledge(conn: Any, source_ontology_id: int, new_ontology_id: int) -> dict[str, int]:
    """Knowledge content and anchors are model assets; reviews retain their provenance.

    Content and code anchors are unchanged, so confirmed and rejected entries keep
    those decisions. New document/entry IDs make subsequent draft reviews independent.
    The derivation audit records where the inherited approvals came from.
    """
    counts = {"knowledgeDocuments": 0, "knowledgeEntries": 0}
    if not table_exists(conn, "knowledge_document"):
        return counts
    documents = conn.execute(
        "select * from knowledge_document where ontology_id = ? order by id", (source_ontology_id,)
    ).fetchall()
    for document in documents:
        conn.execute(
            """
            insert into knowledge_document (
                ontology_id, title, source_name, content_hash, chunk_count, status, uploaded_by
            ) values (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_ontology_id,
                document["title"],
                document["source_name"],
                document["content_hash"],
                document["chunk_count"],
                document["status"],
                document["uploaded_by"],
            ),
        )
        new_document_id = last_insert_id(conn)
        entries = conn.execute(
            "select * from knowledge_entry where document_id = ? and ontology_id = ? order by ordinal, id",
            (document["id"], source_ontology_id),
        ).fetchall()
        for entry in entries:
            conn.execute(
                """
                insert into knowledge_entry (
                    document_id, ontology_id, ordinal, citation, heading, content,
                    object_code, rule_code, status, reviewer, reviewed_at, token_summary
                ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_document_id,
                    new_ontology_id,
                    entry["ordinal"],
                    entry["citation"],
                    entry["heading"],
                    entry["content"],
                    entry["object_code"],
                    entry["rule_code"],
                    entry["status"],
                    entry["reviewer"],
                    entry["reviewed_at"],
                    entry["token_summary"],
                ),
            )
        counts["knowledgeDocuments"] += 1
        counts["knowledgeEntries"] += len(entries)
    return counts


def _ontology_derivation_summary(
    conn: Any,
    ontology_id: int,
    source_ontology_id: int,
    mapping_count: int,
    rule_count: int,
) -> dict[str, Any]:
    ontology = _require_ontology(conn, ontology_id)
    object_count = conn.execute(
        "select count(*) as count from business_object where ontology_id = ?",
        (ontology_id,),
    ).fetchone()["count"]
    return {
        "id": ontology["id"],
        "name": ontology["name"],
        "domain": ontology["domain"],
        "version": ontology["version"],
        "status": ontology["status"],
        "sourceOntologyId": source_ontology_id,
        "objectCount": object_count,
        "mappingCount": mapping_count,
        "ruleCount": rule_count,
    }
