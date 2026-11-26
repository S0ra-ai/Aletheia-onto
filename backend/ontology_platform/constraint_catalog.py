"""One read-only catalog of the constraints that govern an ontology.

Constraints already existed in three places: business rules, model axioms and workflow guard
expressions. A modelling screen that showed only one of them made the other two invisible, and
an agent asking "what stops this operation" had to know the storage layout. This module does not
create a fourth constraint store; it projects the existing declarations into one list with their
source, scope, severity and expression.
"""

from __future__ import annotations

from typing import Any

from .context import PlatformDb
from .database import connect
from .schema import table_exists

__all__ = ["list_constraints"]


def list_constraints(platform_db: PlatformDb, ontology_id: int) -> dict[str, Any]:
    with connect(platform_db) as conn:
        ontology = conn.execute(
            "select id, name, version, status from ontology where id = ?",
            (ontology_id,),
        ).fetchone()
        if ontology is None:
            raise ValueError(f"本体不存在: {ontology_id}")
        items: list[dict[str, Any]] = []
        for row in conn.execute(
            """
            select id, code, name, rule_type, scope_object_code, expression,
                   severity, natural_language, status
            from business_rule where ontology_id = ? order by scope_object_code, code
            """,
            (ontology_id,),
        ).fetchall():
            items.append(
                {
                    "id": int(row["id"]),
                    "source": "rule",
                    "code": row["code"],
                    "name": row["name"],
                    "objectCode": row["scope_object_code"],
                    "kind": row["rule_type"],
                    "expression": row["expression"] or "",
                    "severity": row["severity"],
                    "status": row["status"],
                    "description": row["natural_language"] or "",
                }
            )
        if table_exists(conn, "ontology_axiom"):
            for row in conn.execute(
                "select * from ontology_axiom where ontology_id = ? order by code",
                (ontology_id,),
            ).fetchall():
                items.append(
                    {
                        "id": int(row["id"]),
                        "source": "axiom",
                        "code": row["code"],
                        "name": row["code"],
                        "objectCode": row["subject"] or "",
                        "kind": row["kind"],
                        "expression": f"{row['subject']} → {row['object']}" if row["object"] else row["subject"],
                        "severity": "blocking",
                        "status": "published",
                        "description": row["note"] or "",
                    }
                )
        if table_exists(conn, "workflow_definition"):
            for row in conn.execute(
                """
                select wt.id, wt.action_code, wt.name, wt.from_state, wt.to_state,
                       wt.guard_expression, wt.requires_review, w.object_code
                from workflow_transition wt
                join workflow_definition w on w.id = wt.workflow_id
                where w.ontology_id = ?
                order by w.object_code, wt.action_code
                """,
                (ontology_id,),
            ).fetchall():
                if not (row["guard_expression"] or row["requires_review"]):
                    continue
                items.append(
                    {
                        "id": int(row["id"]),
                        "source": "workflow",
                        "code": row["action_code"],
                        "name": row["name"],
                        "objectCode": row["object_code"],
                        "kind": "transition_guard" if row["guard_expression"] else "transition_review",
                        "expression": row["guard_expression"] or "",
                        "severity": "blocking" if row["guard_expression"] else "warning",
                        "status": "published" if row["requires_review"] else "active",
                        "description": f"{row['from_state']} → {row['to_state']}",
                    }
                )
        items.sort(key=lambda item: (item["objectCode"], item["source"], item["code"]))
        return {
            "ontology": dict(ontology),
            "items": items,
            "sources": ["rule", "axiom", "workflow"],
        }
