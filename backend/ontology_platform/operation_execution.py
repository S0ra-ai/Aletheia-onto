"""Bind declared business operations to executable source APIs and preflight them.

An operation declaration says what the business may do. A source API says where that action
is carried out. Keeping the two apart is deliberate -- the declaration belongs to the
version and freezes on publication, while a transport binding can change without changing
the model. But a declaration nobody can execute, and a route nobody can connect to a
declared action, are both half-finished. This module joins them and evaluates the
declaration's sandboxed precondition without sending a request.

The join is exact, not fuzzy: a ``source_api.semantic_action`` of ``order.submit`` binds the
``submit`` operation of the ``order`` object. An operation code that merely appears in an
API name is reported as a candidate and never as ready.
"""

from __future__ import annotations

import json
from typing import Any

from .context import PlatformDb
from .database import connect
from .operation_types import OperationTypeError, operation_row
from .rule_sandbox import evaluate_rule_expression

__all__ = ["list_operation_bindings", "preflight_operation"]


def _parse_semantic_action(value: str) -> tuple[str, str]:
    if "." not in value:
        return value.strip(), ""
    object_code, operation_code = value.split(".", 1)
    return object_code.strip(), operation_code.strip()


def _object_rows(conn: Any, ontology_id: int) -> dict[str, dict[str, Any]]:
    rows = conn.execute(
        """
        select bo.id, bo.code, bo.name, bo.source_table_id,
               st.table_name, st.data_source_id, ds.name as data_source_name
        from business_object bo
        left join source_table st on st.id = bo.source_table_id
        left join data_source ds on ds.id = st.data_source_id
        where bo.ontology_id = ?
        order by bo.code
        """,
        (ontology_id,),
    ).fetchall()
    return {str(row["code"]): dict(row) for row in rows}


def _source_api_rows(conn: Any, data_source_id: int | None) -> list[dict[str, Any]]:
    if data_source_id is None:
        return []
    rows = conn.execute(
        """
        select id, data_source_id, operation_code, name, method, path, semantic_action
        from source_api
        where data_source_id = ?
        order by operation_code, id
        """,
        (data_source_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def _binding_for(
    operation: dict[str, Any],
    object_row: dict[str, Any] | None,
    source_apis: list[dict[str, Any]],
) -> dict[str, Any]:
    object_code = operation["objectCode"]
    operation_code = operation["code"]
    if object_row is None:
        return {
            "status": "unbound",
            "match": "none",
            "dataSourceId": None,
            "dataSourceName": "",
            "api": None,
            "gaps": ["业务对象不存在，无法绑定执行入口。"],
        }
    if object_row.get("data_source_id") is None:
        return {
            "status": "unbound",
            "match": "none",
            "dataSourceId": None,
            "dataSourceName": "",
            "api": None,
            "gaps": ["业务对象未绑定来源表或数据源，无法定位执行入口。"],
        }

    exact: list[dict[str, Any]] = []
    candidates: list[dict[str, Any]] = []
    for entry in source_apis:
        action_object, action_operation = _parse_semantic_action(entry["semantic_action"] or "")
        if action_object == object_code and action_operation == operation_code:
            exact.append(entry)
        elif entry["operation_code"] == operation_code or entry["operation_code"] == f"{object_code}.{operation_code}":
            candidates.append(entry)

    gaps: list[str] = []
    api: dict[str, Any] | None
    if not operation["enabled"]:
        gaps.append("操作已停用。")
    if operation["requiresReview"]:
        gaps.append("操作要求人工复核，预检通过也不等于已获授权执行。")
    if not exact:
        if candidates:
            gaps.append("发现同编码 API，但语义动作不是 object.operation；需要显式绑定。")
            status = "candidate"
            match = "operation_code"
            api = candidates[0]
        else:
            gaps.append("没有 source_api.semantic_action 指向该操作。")
            status = "unbound"
            match = "none"
            api = None
    elif len(exact) > 1:
        gaps.append("多个 API 绑定了同一个语义动作，执行目标不唯一。")
        status = "ambiguous"
        match = "semantic_action"
        api = exact[0]
    else:
        status = "ready" if not gaps else "review_required"
        match = "semantic_action"
        api = exact[0]
    return {
        "status": status,
        "match": match,
        "dataSourceId": int(object_row["data_source_id"]),
        "dataSourceName": object_row.get("data_source_name") or "",
        "api": (
            {
                "id": int(api["id"]),
                "operationCode": api["operation_code"],
                "name": api["name"],
                "method": api["method"],
                "path": api["path"],
                "semanticAction": api["semantic_action"] or "",
            }
            if api is not None
            else None
        ),
        "gaps": gaps,
    }


def list_operation_bindings(platform_db: PlatformDb, ontology_id: int) -> dict[str, Any]:
    """Every declared operation beside its execution binding, if one exists."""
    with connect(platform_db) as conn:
        ontology = conn.execute(
            "select id, name, version, status from ontology where id = ?",
            (ontology_id,),
        ).fetchone()
        if ontology is None:
            raise OperationTypeError(f"本体不存在: {ontology_id}", status=404)
        objects = _object_rows(conn, ontology_id)
        api_cache: dict[int, list[dict[str, Any]]] = {}
        items: list[dict[str, Any]] = []
        for row in conn.execute(
            "select * from business_operation where ontology_id = ? order by code",
            (ontology_id,),
        ).fetchall():
            operation = operation_row(row)
            object_row = objects.get(operation["objectCode"])
            data_source_id = object_row.get("data_source_id") if object_row else None
            if data_source_id is not None and data_source_id not in api_cache:
                api_cache[int(data_source_id)] = _source_api_rows(conn, int(data_source_id))
            binding = _binding_for(
                operation,
                object_row,
                api_cache.get(int(data_source_id), []) if data_source_id is not None else [],
            )
            items.append({**operation, "binding": binding})

    summary = {
        "operations": len(items),
        "ready": sum(1 for item in items if item["binding"]["status"] == "ready"),
        "candidate": sum(1 for item in items if item["binding"]["status"] == "candidate"),
        "reviewRequired": sum(1 for item in items if item["binding"]["status"] == "review_required"),
        "unbound": sum(1 for item in items if item["binding"]["status"] == "unbound"),
        "ambiguous": sum(1 for item in items if item["binding"]["status"] == "ambiguous"),
    }
    return {
        "ontology": dict(ontology),
        "items": items,
        "summary": summary,
    }


def _attribute_map(conn: Any, ontology_id: int, object_code: str) -> dict[str, dict[str, Any]]:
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


def _instance_values(
    conn: Any,
    ontology_id: int,
    object_code: str,
    instance_id: str,
) -> tuple[dict[str, Any], str]:
    """Read the values a precondition would see, using the semantic runtime's rewrite.

    Imported lazily so the declaration and binding paths stay usable in a process that only
    needs the platform database, and so this module does not import the whole kernel at
    module load time.
    """
    from .semantic_kernel import build_runtime

    runtime = build_runtime(conn, ontology_id, object_code, instance_id)
    return dict(runtime.context), runtime.instance_id


def preflight_operation(
    platform_db: PlatformDb,
    ontology_id: int,
    operation_id: int,
    *,
    values: dict[str, Any] | None = None,
    instance_id: str = "",
    actor: str = "system",
) -> dict[str, Any]:
    """Evaluate one operation without executing its binding.

    Fail-closed: an expression that cannot be evaluated, a missing declared input, or an
    unavailable binding all produce ``executable: false`` with the reason. The response is
    still useful in that case -- it names exactly what has to change.
    """
    supplied = dict(values or {})
    with connect(platform_db) as conn:
        ontology = conn.execute(
            "select id, name, version, status from ontology where id = ?",
            (ontology_id,),
        ).fetchone()
        if ontology is None:
            raise OperationTypeError(f"本体不存在: {ontology_id}", status=404)
        row = conn.execute(
            "select * from business_operation where ontology_id = ? and id = ?",
            (ontology_id, operation_id),
        ).fetchone()
        if row is None:
            raise OperationTypeError(f"操作不存在: {operation_id}", status=404)
        operation = operation_row(row)
        objects = _object_rows(conn, ontology_id)
        object_row = objects.get(operation["objectCode"])
        if object_row is None:
            raise OperationTypeError(f"操作所属业务对象不存在: {operation['objectCode']}", status=400)
        attributes = _attribute_map(conn, ontology_id, operation["objectCode"])

        context: dict[str, Any] = dict.fromkeys(attributes)
        resolved_instance = ""
        instance_error = ""
        if instance_id:
            try:
                values_from_instance, _ = _instance_values(conn, ontology_id, operation["objectCode"], instance_id)
                context.update(values_from_instance)
                resolved_instance = instance_id
            except Exception as cause:
                # A source that cannot be read is a preflight gap, not a server failure. The
                # caller supplied inputs may still be evaluated, and the reason names the
                # adapter or the missing driver instead of showing an opaque 500.
                instance_error = str(cause)

        unknown = sorted(set(supplied) - set(attributes))
        missing = [code for code in operation["inputAttributes"] if code not in supplied and context.get(code) is None]
        context.update(supplied)

        precondition = operation["preconditionExpression"]
        if precondition:
            passed, expression_error = evaluate_rule_expression(precondition, context)
        else:
            passed, expression_error = True, None
        data_source_id = object_row.get("data_source_id")
        binding = _binding_for(
            operation,
            object_row,
            _source_api_rows(conn, int(data_source_id)) if data_source_id is not None else [],
        )

        gaps = list(binding["gaps"])
        if unknown:
            gaps.append(f"提供了未声明的属性: {'、'.join(unknown)}")
        if missing:
            gaps.append(f"缺少输入属性: {'、'.join(missing)}")
        if expression_error:
            gaps.append(f"前置条件无法求值: {expression_error}")
        elif not passed:
            gaps.append("前置条件未通过。")
        if instance_error:
            gaps.append(f"实例属性读取失败: {instance_error}")
        if binding["status"] == "ready" and operation["requiresReview"]:
            binding["status"] = "review_required"
        executable = (
            operation["enabled"]
            and not unknown
            and not missing
            and passed
            and expression_error is None
            and not instance_error
            and binding["status"] == "ready"
        )
        result = {
            "ontology": dict(ontology),
            "operation": operation,
            "objectCode": operation["objectCode"],
            "instanceId": resolved_instance,
            "instanceError": instance_error,
            "inputValues": supplied,
            "missingInputs": missing,
            "unknownValues": unknown,
            "precondition": precondition,
            "preconditionSatisfied": bool(passed) and expression_error is None,
            "preconditionError": expression_error or "",
            "binding": binding,
            "reviewRequired": bool(operation["requiresReview"]),
            "reviewRole": operation["reviewRole"],
            "executable": executable,
            "gaps": gaps,
        }
        conn.execute(
            "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
            (
                actor,
                "operation_preflight",
                "business_operation",
                str(operation_id),
                json.dumps(
                    {
                        "ontologyId": ontology_id,
                        "operationCode": operation["code"],
                        "executable": executable,
                        "bindingStatus": binding["status"],
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        return result
