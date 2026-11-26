from __future__ import annotations

import contextlib
import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from .auth import (
    CAP_ADMIN,
    CAP_READ,
    ROLE_CAPABILITIES,
    role_capabilities_in_connection,
    validate_role_capabilities,
)
from .config import clamp_page_size
from .context import PlatformDb
from .database import connect, last_insert_id
from .events import record_event, workflow_event_type
from .model_lifecycle import require_editable_model
from .schema import SchemaBundle, table_exists
from .semantic_kernel import build_runtime, evaluate_rule_expression

logger = logging.getLogger(__name__)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _uuid() -> str:
    return uuid.uuid4().hex[:16]


def _row_value(row: Any, column: str, default: Any = None) -> Any:
    """Read a column that an older schema may not have.

    Guard and filter expressions were added by migration, so a database created
    by an earlier build can legitimately lack them.
    """
    try:
        value = row[column]
    except (KeyError, IndexError, TypeError):
        return default
    return default if value is None else value


def _evaluate_guard(
    platform_db: PlatformDb,
    expression: str,
    *,
    ontology_id: int,
    object_code: str,
    instance_id: str,
    subject: str = "守卫表达式",
) -> dict[str, Any]:
    """Evaluate a transition guard against the instance's live data.

    Reuses the rule engine's AST-allowlist sandbox rather than adding a second
    expression evaluator: one sandbox to audit, and guards automatically inherit
    every hardening applied there.

    Fail-closed, per ADR-0002. If the instance cannot be loaded or the expression
    cannot be evaluated, the guard does not pass. A guard that silently succeeds
    when its data is missing is worse than no guard, because operators believe the
    gate is active.
    """
    if not object_code:
        return {
            "expression": expression,
            "passed": False,
            "evaluated": False,
            "reason": "工作流未绑定业务对象，无法求值流转守卫。",
        }
    try:
        with connect(platform_db) as data_conn:
            runtime = build_runtime(data_conn, ontology_id, object_code, instance_id)
        passed, error = evaluate_rule_expression(expression, runtime.context)
    except Exception as error:
        return {
            "expression": expression,
            "passed": False,
            "evaluated": False,
            "reason": f"{subject}求值失败（已按未通过处理）：{error}",
        }
    if error is not None:
        return {
            "expression": expression,
            "passed": False,
            "evaluated": False,
            "reason": f"{subject}无法求值（已按未通过处理）：{error}",
        }
    return {
        "expression": expression,
        "passed": bool(passed),
        "evaluated": True,
        "reason": f"{subject}满足。" if passed else f"{subject}不满足。",
    }


SCHEMA_SQL: tuple[dict[str, str], ...] = (
    {
        "sqlite": """
        create table if not exists workflow_definition (
            id integer primary key autoincrement,
            ontology_id integer not null references ontology(id),
            object_code text not null,
            name text not null,
            description text not null default '',
            initial_state text not null,
            status text not null default 'active',
            created_at text not null default current_timestamp,
            unique(ontology_id, object_code)
        )""",
        "postgresql": """
        create table if not exists workflow_definition (
            id serial primary key,
            ontology_id integer not null references ontology(id),
            object_code text not null,
            name text not null,
            description text not null default '',
            initial_state text not null,
            status text not null default 'active',
            created_at timestamp not null default current_timestamp,
            unique(ontology_id, object_code)
        )""",
        "mysql": """
        create table if not exists workflow_definition (
            id integer primary key auto_increment,
            ontology_id integer not null references ontology(id),
            object_code varchar(255) not null,
            name varchar(255) not null,
            description text not null default (''),
            initial_state varchar(100) not null,
            status varchar(50) not null default 'active',
            created_at datetime not null default current_timestamp,
            unique(ontology_id, object_code)
        )""",
    },
    {
        "sqlite": """
        create table if not exists workflow_state (
            id integer primary key autoincrement,
            workflow_id integer not null references workflow_definition(id) on delete cascade,
            code text not null,
            name text not null,
            description text not null default '',
            is_terminal integer not null default 0,
            color text not null default '#666666',
            sort_order integer not null default 0,
            unique(workflow_id, code)
        )""",
        "postgresql": """
        create table if not exists workflow_state (
            id serial primary key,
            workflow_id integer not null references workflow_definition(id) on delete cascade,
            code text not null,
            name text not null,
            description text not null default '',
            is_terminal boolean not null default false,
            color text not null default '#666666',
            sort_order integer not null default 0,
            unique(workflow_id, code)
        )""",
        "mysql": """
        create table if not exists workflow_state (
            id integer primary key auto_increment,
            workflow_id integer not null references workflow_definition(id) on delete cascade,
            code varchar(100) not null,
            name varchar(255) not null,
            description text not null default (''),
            is_terminal tinyint not null default 0,
            color varchar(20) not null default '#666666',
            sort_order integer not null default 0,
            unique(workflow_id, code)
        )""",
    },
    {
        "sqlite": """
        create table if not exists workflow_transition (
            id integer primary key autoincrement,
            workflow_id integer not null references workflow_definition(id) on delete cascade,
            from_state text not null,
            to_state text not null,
            action_code text not null,
            name text not null,
            guard_expression text not null default '',
            requires_review integer not null default 0,
            review_role text not null default '',
            sort_order integer not null default 0,
            unique(workflow_id, from_state, action_code)
        )""",
        "postgresql": """
        create table if not exists workflow_transition (
            id serial primary key,
            workflow_id integer not null references workflow_definition(id) on delete cascade,
            from_state text not null,
            to_state text not null,
            action_code text not null,
            name text not null,
            guard_expression text not null default '',
            requires_review boolean not null default false,
            review_role text not null default '',
            sort_order integer not null default 0,
            unique(workflow_id, from_state, action_code)
        )""",
        "mysql": """
        create table if not exists workflow_transition (
            id integer primary key auto_increment,
            workflow_id integer not null references workflow_definition(id) on delete cascade,
            from_state varchar(100) not null,
            to_state varchar(100) not null,
            action_code varchar(255) not null,
            name varchar(255) not null,
            guard_expression text not null default (''),
            requires_review tinyint not null default 0,
            review_role varchar(100) not null default '',
            sort_order integer not null default 0,
            unique(workflow_id, from_state, action_code)
        )""",
    },
    {
        "sqlite": """
        create table if not exists instance_workflow (
            id integer primary key autoincrement,
            workflow_id integer not null references workflow_definition(id),
            object_code text not null,
            instance_id text not null,
            current_state text not null,
            state_entered_at text not null default current_timestamp,
            updated_at text not null default current_timestamp,
            unique(workflow_id, instance_id)
        )""",
        "postgresql": """
        create table if not exists instance_workflow (
            id serial primary key,
            workflow_id integer not null references workflow_definition(id),
            object_code text not null,
            instance_id text not null,
            current_state text not null,
            state_entered_at timestamp not null default current_timestamp,
            updated_at timestamp not null default current_timestamp,
            unique(workflow_id, instance_id)
        )""",
        "mysql": """
        create table if not exists instance_workflow (
            id integer primary key auto_increment,
            workflow_id integer not null references workflow_definition(id),
            object_code varchar(255) not null,
            instance_id varchar(500) not null,
            current_state varchar(100) not null,
            state_entered_at datetime not null default current_timestamp,
            updated_at datetime not null default current_timestamp,
            unique(workflow_id, instance_id)
        )""",
    },
    {
        "sqlite": """
        create table if not exists workflow_history (
            id integer primary key autoincrement,
            instance_workflow_id integer not null references instance_workflow(id),
            from_state text not null,
            to_state text not null,
            action_code text not null,
            actor text not null default 'system',
            reason text not null default '',
            metadata text not null default '{}',
            created_at text not null default current_timestamp
        )""",
        "postgresql": """
        create table if not exists workflow_history (
            id serial primary key,
            instance_workflow_id integer not null references instance_workflow(id),
            from_state text not null,
            to_state text not null,
            action_code text not null,
            actor text not null default 'system',
            reason text not null default '',
            metadata text not null default '{}',
            created_at timestamp not null default current_timestamp
        )""",
        "mysql": """
        create table if not exists workflow_history (
            id integer primary key auto_increment,
            instance_workflow_id integer not null references instance_workflow(id),
            from_state varchar(100) not null,
            to_state varchar(100) not null,
            action_code varchar(255) not null,
            actor varchar(255) not null default 'system',
            reason text not null default (''),
            metadata text not null default ('{}'),
            created_at datetime not null default current_timestamp
        )""",
    },
    {
        "sqlite": """
        create table if not exists permission_role (
            id integer primary key autoincrement,
            code text not null unique,
            name text not null,
            description text not null default '',
            is_system integer not null default 0,
            created_at text not null default current_timestamp
        )""",
        "postgresql": """
        create table if not exists permission_role (
            id serial primary key,
            code text not null unique,
            name text not null,
            description text not null default '',
            is_system boolean not null default false,
            created_at timestamp not null default current_timestamp
        )""",
        "mysql": """
        create table if not exists permission_role (
            id integer primary key auto_increment,
            code varchar(100) not null unique,
            name varchar(255) not null,
            description text not null default (''),
            is_system tinyint not null default 0,
            created_at datetime not null default current_timestamp
        )""",
    },
    {
        "sqlite": """
        create table if not exists permission_role_capability (
            role_id integer not null references permission_role(id) on delete cascade,
            capability text not null,
            primary key (role_id, capability)
        )""",
        "postgresql": """
        create table if not exists permission_role_capability (
            role_id integer not null references permission_role(id) on delete cascade,
            capability text not null,
            primary key (role_id, capability)
        )""",
        "mysql": """
        create table if not exists permission_role_capability (
            role_id integer not null references permission_role(id) on delete cascade,
            capability varchar(100) not null,
            primary key (role_id, capability)
        )""",
    },
    {
        "sqlite": """
        create table if not exists permission_policy (
            id integer primary key autoincrement,
            role_id integer not null references permission_role(id) on delete cascade,
            object_code text not null,
            can_read integer not null default 1,
            can_write integer not null default 0,
            can_execute integer not null default 0,
            can_delete integer not null default 0,
            filter_expression text not null default '',
            description text not null default '',
            ontology_id integer not null default 0,
            unique(role_id, ontology_id, object_code)
        )""",
        "postgresql": """
        create table if not exists permission_policy (
            id serial primary key,
            role_id integer not null references permission_role(id) on delete cascade,
            object_code text not null,
            can_read boolean not null default true,
            can_write boolean not null default false,
            can_execute boolean not null default false,
            can_delete boolean not null default false,
            filter_expression text not null default '',
            description text not null default '',
            ontology_id integer not null default 0,
            unique(role_id, ontology_id, object_code)
        )""",
        "mysql": """
        create table if not exists permission_policy (
            id integer primary key auto_increment,
            role_id integer not null references permission_role(id) on delete cascade,
            object_code varchar(255) not null,
            can_read tinyint not null default 1,
            can_write tinyint not null default 0,
            can_execute tinyint not null default 0,
            can_delete tinyint not null default 0,
            filter_expression text not null default (''),
            description text not null default (''),
            ontology_id integer not null default 0,
            unique key uniq_policy (role_id, ontology_id, object_code)
        )""",
    },
    {
        "sqlite": """
        create table if not exists tool_definition (
            id integer primary key autoincrement,
            code text not null unique,
            name text not null,
            description text not null default '',
            tool_type text not null default 'function',
            input_schema text not null default '{}',
            risk_level text not null default 'low',
            requires_review integer not null default 0,
            status text not null default 'active',
            created_at text not null default current_timestamp
        )""",
        "postgresql": """
        create table if not exists tool_definition (
            id serial primary key,
            code text not null unique,
            name text not null,
            description text not null default '',
            tool_type text not null default 'function',
            input_schema text not null default '{}',
            risk_level text not null default 'low',
            requires_review boolean not null default false,
            status text not null default 'active',
            created_at timestamp not null default current_timestamp
        )""",
        "mysql": """
        create table if not exists tool_definition (
            id integer primary key auto_increment,
            code varchar(100) not null unique,
            name varchar(255) not null,
            description text not null default (''),
            tool_type varchar(50) not null default 'function',
            input_schema text not null default ('{}'),
            risk_level varchar(50) not null default 'low',
            requires_review tinyint not null default 0,
            status varchar(50) not null default 'active',
            created_at datetime not null default current_timestamp
        )""",
    },
    {
        "sqlite": """
        create table if not exists tool_authorization (
            id integer primary key autoincrement,
            role_id integer not null references permission_role(id) on delete cascade,
            tool_id integer not null references tool_definition(id) on delete cascade,
            allowed integer not null default 1,
            max_calls_per_hour integer not null default 100,
            unique(role_id, tool_id)
        )""",
        "postgresql": """
        create table if not exists tool_authorization (
            id serial primary key,
            role_id integer not null references permission_role(id) on delete cascade,
            tool_id integer not null references tool_definition(id) on delete cascade,
            allowed boolean not null default true,
            max_calls_per_hour integer not null default 100,
            unique(role_id, tool_id)
        )""",
        "mysql": """
        create table if not exists tool_authorization (
            id integer primary key auto_increment,
            role_id integer not null references permission_role(id) on delete cascade,
            tool_id integer not null references tool_definition(id) on delete cascade,
            allowed tinyint not null default 1,
            max_calls_per_hour integer not null default 100,
            unique(role_id, tool_id)
        )""",
    },
    {
        "sqlite": """
        create table if not exists tool_execution_log (
            id integer primary key autoincrement,
            tool_id integer references tool_definition(id),
            tool_code text not null,
            agent_role text not null default '',
            object_code text not null default '',
            instance_id text not null default '',
            input_args text not null default '{}',
            result_summary text not null default '',
            status text not null default 'success',
            error text not null default '',
            duration_ms integer not null default 0,
            requires_review integer not null default 0,
            reviewed_by text,
            reviewed_at text,
            review_decision text,
            created_at text not null default current_timestamp
        )""",
        "postgresql": """
        create table if not exists tool_execution_log (
            id serial primary key,
            tool_id integer references tool_definition(id),
            tool_code text not null,
            agent_role text not null default '',
            object_code text not null default '',
            instance_id text not null default '',
            input_args text not null default '{}',
            result_summary text not null default '',
            status text not null default 'success',
            error text not null default '',
            duration_ms integer not null default 0,
            requires_review boolean not null default false,
            reviewed_by text,
            reviewed_at timestamp,
            review_decision text,
            created_at timestamp not null default current_timestamp
        )""",
        "mysql": """
        create table if not exists tool_execution_log (
            id integer primary key auto_increment,
            tool_id integer references tool_definition(id),
            tool_code varchar(100) not null,
            agent_role varchar(100) not null default '',
            object_code varchar(255) not null default '',
            instance_id varchar(500) not null default '',
            input_args text not null default ('{}'),
            result_summary text not null default (''),
            status varchar(50) not null default 'success',
            error text not null default (''),
            duration_ms integer not null default 0,
            requires_review tinyint not null default 0,
            reviewed_by varchar(255),
            reviewed_at datetime,
            review_decision varchar(50),
            created_at datetime not null default current_timestamp
        )""",
    },
)


SCHEMA = SchemaBundle(name="workflow_permission", tables=SCHEMA_SQL)


def init_workflow_and_permission_schema(conn: Any) -> None:
    # A failure here means the workflow and permission features are broken, so it
    # surfaces at startup rather than at first use.
    SCHEMA.apply(conn)


# ============================================================
# Workflow Definition CRUD
# ============================================================


def _editable_workflow(conn: Any, workflow_id: int) -> dict[str, Any]:
    workflow = conn.execute("select * from workflow_definition where id = ?", (workflow_id,)).fetchone()
    if workflow is None:
        raise ValueError(f"工作流 {workflow_id} 不存在")
    require_editable_model(conn, int(workflow["ontology_id"]))
    workflow = conn.execute("select * from workflow_definition where id = ?", (workflow_id,)).fetchone()
    if workflow is None:
        raise ValueError(f"工作流 {workflow_id} 不存在")
    return dict(workflow)


def _audit_definition(conn: Any, actor: str, action: str, workflow_id: int, detail: dict[str, Any]) -> None:
    conn.execute(
        "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
        (actor, action, "workflow", str(workflow_id), json.dumps(detail, ensure_ascii=False)),
    )


def create_workflow(
    platform_db: PlatformDb,
    ontology_id: int,
    object_code: str,
    name: str,
    description: str = "",
    initial_state: str = "draft",
    *,
    actor: str = "system",
) -> dict[str, Any]:
    with connect(platform_db) as conn:
        require_editable_model(conn, ontology_id)
        if (
            conn.execute(
                "select id from business_object where ontology_id = ? and code = ?", (ontology_id, object_code)
            ).fetchone()
            is None
        ):
            raise ValueError(f"业务对象不存在: {object_code}")
        conn.execute(
            "insert into workflow_definition (ontology_id, object_code, name, description, initial_state) values (?, ?, ?, ?, ?)",
            (ontology_id, object_code, name, description, initial_state),
        )
        wf_id = last_insert_id(conn)
        _seed_default_states(conn, wf_id, initial_state)
        _seed_default_transitions(conn, wf_id)
        _audit_definition(
            conn,
            actor,
            "create_workflow",
            wf_id,
            {
                "ontologyId": ontology_id,
                "objectCode": object_code,
                "name": name,
                "initialState": initial_state,
            },
        )
        conn.commit()
        return get_workflow(platform_db, wf_id)


def get_workflow(platform_db: PlatformDb, workflow_id: int) -> dict[str, Any]:
    with connect(platform_db) as conn:
        wf = conn.execute("select * from workflow_definition where id = ?", (workflow_id,)).fetchone()
        if wf is None:
            raise ValueError(f"工作流 {workflow_id} 不存在")
        result = dict(wf)
        result["states"] = [
            dict(r)
            for r in conn.execute(
                "select * from workflow_state where workflow_id = ? order by sort_order", (workflow_id,)
            ).fetchall()
        ]
        result["transitions"] = [
            dict(r)
            for r in conn.execute(
                "select * from workflow_transition where workflow_id = ? order by sort_order", (workflow_id,)
            ).fetchall()
        ]
        return result


def get_workflow_by_object(platform_db: PlatformDb, ontology_id: int, object_code: str) -> dict[str, Any] | None:
    with connect(platform_db) as conn:
        row = conn.execute(
            "select id from workflow_definition where ontology_id = ? and object_code = ?",
            (ontology_id, object_code),
        ).fetchone()
        if row is None:
            return None
        return get_workflow(platform_db, int(row["id"]))


def list_workflows(platform_db: PlatformDb, ontology_id: int | None = None) -> list[dict[str, Any]]:
    with connect(platform_db) as conn:
        if ontology_id:
            rows = conn.execute(
                "select * from workflow_definition where ontology_id = ? order by id", (ontology_id,)
            ).fetchall()
        else:
            rows = conn.execute("select * from workflow_definition order by id").fetchall()
        return [dict(r) for r in rows]


def delete_workflow(platform_db: PlatformDb, workflow_id: int, *, actor: str = "system") -> None:
    """Delete a workflow and everything that hung off it -- recorded, like every other delete.

    States, transitions (with their guard expressions and review roles), instances and their
    history disappear with it through `on delete cascade`, and none of that was written down:
    the governance deletes of a rule, an SSO mapping or an agent role all leave an audit row,
    and this one -- which can remove a hand-built state machine from the interface with one
    click -- left nothing. The counts are taken before the delete, because afterwards there is
    nothing left to count.
    """
    with connect(platform_db) as conn:
        workflow = _editable_workflow(conn, workflow_id)
        summary = {
            "name": workflow["name"],
            "ontologyId": workflow["ontology_id"],
            "objectCode": workflow["object_code"],
            "states": conn.execute(
                "select count(*) as count from workflow_state where workflow_id = ?", (workflow_id,)
            ).fetchone()["count"],
            "transitions": conn.execute(
                "select count(*) as count from workflow_transition where workflow_id = ?", (workflow_id,)
            ).fetchone()["count"],
            "instances": conn.execute(
                "select count(*) as count from instance_workflow where workflow_id = ?", (workflow_id,)
            ).fetchone()["count"],
        }
        conn.execute(
            "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
            (actor, "delete_workflow", "workflow", str(workflow_id), json.dumps(summary, ensure_ascii=False)),
        )
        # In dependency order, and deliberately not left to the schema: `workflow_state` and
        # `workflow_transition` cascade, but `instance_workflow` does not -- so deleting a
        # workflow an instance had entered failed with `FOREIGN KEY constraint failed`, which
        # reached a user as a 500 for exactly the workflows that mattered. Explicit deletes
        # rather than an `on delete cascade` migration, so existing deployments are fixed by
        # this code and not by a schema change they have to apply first.
        conn.execute(
            "delete from workflow_history where instance_workflow_id in"
            " (select id from instance_workflow where workflow_id = ?)",
            (workflow_id,),
        )
        conn.execute("delete from instance_workflow where workflow_id = ?", (workflow_id,))
        conn.execute("delete from workflow_definition where id = ?", (workflow_id,))
        conn.commit()


# ============================================================
# State Management
# ============================================================


def add_workflow_state(
    platform_db: PlatformDb,
    workflow_id: int,
    code: str,
    name: str,
    description: str = "",
    is_terminal: bool = False,
    color: str = "#666666",
    sort_order: int = 0,
    *,
    actor: str = "system",
) -> dict[str, Any]:
    with connect(platform_db) as conn:
        _editable_workflow(conn, workflow_id)
        conn.execute(
            "insert into workflow_state (workflow_id, code, name, description, is_terminal, color, sort_order) values (?, ?, ?, ?, ?, ?, ?)",
            (workflow_id, code, name, description, 1 if is_terminal else 0, color, sort_order),
        )
        _audit_definition(
            conn,
            actor,
            "add_workflow_state",
            workflow_id,
            {
                "code": code,
                "name": name,
                "isTerminal": is_terminal,
            },
        )
        conn.commit()
        row = conn.execute(
            "select * from workflow_state where workflow_id = ? and code = ?", (workflow_id, code)
        ).fetchone()
        return dict(row)


def add_workflow_transition(
    platform_db: PlatformDb,
    workflow_id: int,
    from_state: str,
    to_state: str,
    action_code: str,
    name: str,
    guard_expression: str = "",
    requires_review: bool = False,
    review_role: str = "",
    sort_order: int = 0,
    *,
    actor: str = "system",
) -> dict[str, Any]:
    with connect(platform_db) as conn:
        _editable_workflow(conn, workflow_id)
        conn.execute(
            """insert into workflow_transition
            (workflow_id, from_state, to_state, action_code, name, guard_expression, requires_review, review_role, sort_order)
            values (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                workflow_id,
                from_state,
                to_state,
                action_code,
                name,
                guard_expression,
                1 if requires_review else 0,
                review_role,
                sort_order,
            ),
        )
        _audit_definition(
            conn,
            actor,
            "add_workflow_transition",
            workflow_id,
            {
                "fromState": from_state,
                "toState": to_state,
                "actionCode": action_code,
                "guardExpression": guard_expression,
                "requiresReview": requires_review,
                "reviewRole": review_role,
            },
        )
        conn.commit()
        row = conn.execute(
            "select * from workflow_transition where workflow_id = ? and from_state = ? and action_code = ?",
            (workflow_id, from_state, action_code),
        ).fetchone()
        return dict(row)


# ============================================================
# Instance State Machine
# ============================================================


def enter_workflow(
    platform_db: PlatformDb,
    workflow_id: int,
    object_code: str,
    instance_id: str,
) -> dict[str, Any]:
    with connect(platform_db) as conn:
        wf = conn.execute("select initial_state from workflow_definition where id = ?", (workflow_id,)).fetchone()
        if wf is None:
            raise ValueError(f"工作流 {workflow_id} 不存在")
        initial = wf["initial_state"]
        existing = conn.execute(
            "select id from instance_workflow where workflow_id = ? and instance_id = ?",
            (workflow_id, instance_id),
        ).fetchone()
        if existing:
            raise ValueError(f"实例 {instance_id} 已在工作流中")
        conn.execute(
            "insert into instance_workflow (workflow_id, object_code, instance_id, current_state) values (?, ?, ?, ?)",
            (workflow_id, object_code, instance_id, initial),
        )
        iw_id = last_insert_id(conn)
        conn.execute(
            "insert into workflow_history (instance_workflow_id, from_state, to_state, action_code, actor, reason) values (?, '', ?, 'init', 'system', '进入工作流')",
            (iw_id, initial),
        )
        conn.commit()
        workflow_row = conn.execute(
            "select ontology_id, object_code from workflow_definition where id = ?",
            (workflow_id,),
        ).fetchone()
        state = _get_instance_state(conn, iw_id)

    # Entering a workflow is where an instance's timeline starts, so it is mirrored
    # too. Outside the connection because the write is already committed, and
    # best-effort: failing an entry that already succeeded would be worse than a
    # missing mirror entry.
    if workflow_row is not None:
        _mirror_state_change(
            platform_db,
            ontology_id=int(workflow_row["ontology_id"]),
            object_code=workflow_row["object_code"],
            instance_id=instance_id,
            action_code="init",
            from_state="",
            to_state=initial,
            actor="system",
            reason="进入工作流",
            action_name="进入工作流",
        )
    return state


def _mirror_state_change(
    platform_db: PlatformDb,
    *,
    ontology_id: int,
    object_code: str,
    instance_id: str,
    action_code: str,
    from_state: str,
    to_state: str,
    actor: str,
    reason: str,
    action_name: str = "",
) -> None:
    """Record a state change on the instance's event timeline.

    The event type is declared on first use rather than requiring an operator to
    pre-declare one per workflow action: a transition the workflow already permits is
    by definition a legitimate thing to have happened, so refusing to record it would
    only produce a gap in history -- and on a published ontology, where declarations
    are otherwise refused, every state change would vanish.
    """
    # The transition's own name when there is one. This is the instance's user-facing
    # timeline, and `状态流转：submit` is half-translated in a console that says 提交审核
    # everywhere else -- the code is an internal identifier that happens to be readable.
    event_type = workflow_event_type(object_code, action_code, action_name)
    try:
        record_event(
            platform_db,
            ontology_id,
            object_code,
            instance_id,
            event_type.code,
            payload={"fromState": from_state, "toState": to_state, "reason": reason},
            actor=actor,
            declare_if_missing=event_type,
        )
    except Exception as error:
        logger.warning("状态流转事件记录失败（流转本身已生效）: %s", error)


def get_instance_state(platform_db: PlatformDb, workflow_id: int, instance_id: str) -> dict[str, Any] | None:
    with connect(platform_db) as conn:
        row = conn.execute(
            "select id from instance_workflow where workflow_id = ? and instance_id = ?",
            (workflow_id, instance_id),
        ).fetchone()
        if row is None:
            return None
        return _get_instance_state(conn, int(row["id"]))


def get_available_actions(platform_db: PlatformDb, workflow_id: int, instance_id: str) -> list[dict[str, Any]]:
    with connect(platform_db) as conn:
        inst = conn.execute(
            "select current_state from instance_workflow where workflow_id = ? and instance_id = ?",
            (workflow_id, instance_id),
        ).fetchone()
        if inst is None:
            return []
        current = inst["current_state"]
        rows = conn.execute(
            "select * from workflow_transition where workflow_id = ? and from_state = ? order by sort_order",
            (workflow_id, current),
        ).fetchall()
        return [dict(r) for r in rows]


def transition_instance(
    platform_db: PlatformDb,
    workflow_id: int,
    instance_id: str,
    action_code: str,
    actor: str = "system",
    reason: str = "",
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    with connect(platform_db) as conn:
        inst = conn.execute(
            "select id, current_state from instance_workflow where workflow_id = ? and instance_id = ?",
            (workflow_id, instance_id),
        ).fetchone()
        if inst is None:
            raise ValueError(f"实例 {instance_id} 不在工作流 {workflow_id} 中")
        iw_id = int(inst["id"])
        current = inst["current_state"]
        transition = conn.execute(
            "select * from workflow_transition where workflow_id = ? and from_state = ? and action_code = ?",
            (workflow_id, current, action_code),
        ).fetchone()
        if transition is None:
            raise ValueError(f"当前状态 '{current}' 不允许执行动作 '{action_code}'")
        to_state = transition["to_state"]

        # Evaluate the transition guard. This field was previously stored and
        # exposed through the API but never evaluated, so a workflow that looked
        # gated was not. Fail-closed like the rule engine (ADR-0002): a guard that
        # cannot be evaluated blocks the transition rather than waving it through,
        # because the alternative silently disables a control that operators
        # believe is active.
        guard = (_row_value(transition, "guard_expression") or "").strip()
        guard_result: dict[str, Any] | None = None
        if guard:
            workflow = conn.execute(
                "select ontology_id, object_code from workflow_definition where id = ?",
                (workflow_id,),
            ).fetchone()
            guard_result = _evaluate_guard(
                platform_db,
                guard,
                ontology_id=int(workflow["ontology_id"]) if workflow else 0,
                object_code=workflow["object_code"] if workflow else "",
                instance_id=instance_id,
            )
            if not guard_result["passed"]:
                raise ValueError(f"流转守卫未通过，动作 '{action_code}' 被阻止：{guard_result['reason']}")

        now = _now()
        conn.execute(
            "update instance_workflow set current_state = ?, state_entered_at = ?, updated_at = ? where id = ?",
            (to_state, now, now, iw_id),
        )
        conn.execute(
            "insert into workflow_history (instance_workflow_id, from_state, to_state, action_code, actor, reason, metadata) values (?, ?, ?, ?, ?, ?, ?)",
            (
                iw_id,
                current,
                to_state,
                action_code,
                actor,
                reason,
                json.dumps(
                    # Record the guard outcome so an auditor can see the gate ran
                    # and on what data, not merely that the transition happened.
                    {**(metadata or {}), **({"guard": guard_result} if guard_result else {})},
                    ensure_ascii=False,
                    default=str,
                ),
            ),
        )
        conn.commit()
        workflow_row = conn.execute(
            "select ontology_id, object_code from workflow_definition where id = ?",
            (workflow_id,),
        ).fetchone()
        state = _get_instance_state(conn, iw_id)

    # Mirror the transition into the unified event stream so an instance has one
    # timeline rather than one per subsystem. Outside the connection because the
    # state change is already committed, and best-effort: failing a transition that
    # already succeeded would be worse than a missing mirror entry.
    if workflow_row is not None:
        _mirror_state_change(
            platform_db,
            ontology_id=int(workflow_row["ontology_id"]),
            object_code=workflow_row["object_code"],
            instance_id=instance_id,
            action_code=action_code,
            from_state=current,
            to_state=to_state,
            actor=actor,
            reason=reason,
            action_name=str(_row_value(transition, "name", "") or ""),
        )
    return state


def get_instance_history(platform_db: PlatformDb, workflow_id: int, instance_id: str) -> list[dict[str, Any]]:
    with connect(platform_db) as conn:
        inst = conn.execute(
            "select id from instance_workflow where workflow_id = ? and instance_id = ?",
            (workflow_id, instance_id),
        ).fetchone()
        if inst is None:
            return []
        rows = conn.execute(
            "select * from workflow_history where instance_workflow_id = ? order by id",
            (int(inst["id"]),),
        ).fetchall()
        return [dict(r) for r in rows]


def _get_instance_state(conn: Any, iw_id: int) -> dict[str, Any]:
    row = conn.execute("select * from instance_workflow where id = ?", (iw_id,)).fetchone()
    result = dict(row) if row else {}
    if result:
        wf = conn.execute(
            "select name as workflow_name from workflow_definition where id = ?",
            (result.get("workflow_id"),),
        ).fetchone()
        if wf:
            result["workflowName"] = wf["workflow_name"]
        state_info = conn.execute(
            "select * from workflow_state where workflow_id = ? and code = ?",
            (result.get("workflow_id"), result.get("current_state")),
        ).fetchone()
        if state_info:
            result["stateInfo"] = dict(state_info)
    return result


def _seed_default_states(conn: Any, workflow_id: int, initial_state: str) -> None:
    defaults = [
        ("draft", "草稿", 0, "#94a3b8", 0),
        ("pending_review", "待审核", 0, "#f59e0b", 1),
        ("approved", "已通过", 0, "#22c55e", 2),
        ("rejected", "已驳回", 1, "#ef4444", 3),
        ("active", "执行中", 0, "#3b82f6", 4),
        ("completed", "已完成", 1, "#10b981", 5),
        ("cancelled", "已取消", 1, "#6b7280", 6),
    ]
    # The parameter used to be accepted and ignored: `create_workflow(initial_state="in_review")`
    # answered 200, stored the value, and seeded the seven states above -- so `enter_workflow`
    # then put an instance into a state the workflow does not have. A state machine whose start
    # is not a state is not a state machine, so the value is checked here, where the states it
    # must belong to are known.
    if initial_state not in {code for code, *_rest in defaults}:
        raise ValueError(
            f"初始状态 {initial_state!r} 不在工作流的默认状态里：{'、'.join(code for code, *_ in defaults)}。"
            "要别的起点就先建工作流，再用 add_workflow_state 声明状态、用 add_workflow_transition 声明流转。"
        )
    for code, name, is_terminal, color, sort_order in defaults:
        # Seeding is idempotent: a state that already exists trips the unique
        # constraint, which is the expected outcome on re-seed.
        with contextlib.suppress(Exception):
            conn.execute(
                "insert into workflow_state (workflow_id, code, name, is_terminal, color, sort_order) values (?, ?, ?, ?, ?, ?)",
                (workflow_id, code, name, is_terminal, color, sort_order),
            )


def _seed_default_transitions(conn: Any, workflow_id: int) -> None:
    defaults = [
        ("draft", "pending_review", "submit", "提交审核", 0),
        ("pending_review", "approved", "approve", "审核通过", 1),
        ("pending_review", "rejected", "reject", "审核驳回", 2),
        ("rejected", "draft", "revise", "修订重提", 3),
        ("approved", "active", "activate", "激活执行", 4),
        ("active", "completed", "complete", "完成", 5),
        ("active", "cancelled", "cancel", "取消", 6),
    ]
    for from_s, to_s, action, name, sort in defaults:
        # Same as the states above: re-seeding an existing transition is a no-op.
        with contextlib.suppress(Exception):
            conn.execute(
                "insert into workflow_transition (workflow_id, from_state, to_state, action_code, name, sort_order) values (?, ?, ?, ?, ?, ?)",
                (workflow_id, from_s, to_s, action, name, sort),
            )


# ============================================================
# Permission CRUD
# ============================================================


def create_role(
    platform_db: PlatformDb,
    code: str,
    name: str,
    description: str = "",
    is_system: bool = False,
    capabilities: Any = None,
    actor: str = "system",
) -> dict[str, Any]:
    role_code = (code or "").strip()
    role_name = (name or "").strip()
    if not role_code:
        raise ValueError("角色编码不能为空。")
    if not role_name:
        raise ValueError("角色名称不能为空。")
    granted = validate_role_capabilities(capabilities if capabilities is not None else {CAP_READ})
    with connect(platform_db) as conn:
        existing = conn.execute("select id from permission_role where code = ?", (role_code,)).fetchone()
        if existing is not None:
            raise ValueError(f"角色已存在: {role_code}")
        conn.execute(
            "insert into permission_role (code, name, description, is_system) values (?, ?, ?, ?)",
            (role_code, role_name, description, 1 if is_system else 0),
        )
        rid = last_insert_id(conn)
        conn.executemany(
            "insert into permission_role_capability (role_id, capability) values (?, ?)",
            [(rid, capability) for capability in sorted(granted)],
        )
        conn.execute(
            "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
            (
                actor,
                "create_role",
                "permission_role",
                str(rid),
                json.dumps(
                    {"code": role_code, "capabilities": sorted(granted)},
                    ensure_ascii=False,
                ),
            ),
        )
        conn.commit()
        row = conn.execute("select * from permission_role where id = ?", (rid,)).fetchone()
        return {
            **dict(row),
            "capabilities": sorted(granted),
            "editable": not int(row["is_system"] or 0) and role_code not in ROLE_CAPABILITIES,
            **_role_usage_counts(conn, int(rid), role_code),
        }


def list_roles(platform_db: PlatformDb) -> list[dict[str, Any]]:
    with connect(platform_db) as conn:
        return [
            {
                **dict(row),
                "capabilities": sorted(role_capabilities_in_connection(conn, str(row["code"]))),
                "editable": bool(not int(row["is_system"] or 0) and str(row["code"]) not in ROLE_CAPABILITIES),
                **_role_usage_counts(conn, int(row["id"]), str(row["code"])),
            }
            for row in conn.execute("select * from permission_role order by id").fetchall()
        ]


def _role_usage_counts(conn: Any, role_id: int, role_code: str) -> dict[str, int]:
    """How a role is referenced, split by what an administrator must change first.

    Revoked and expired keys keep their historical role label but cannot authenticate, so
    they do not make a role undeletable forever.
    """
    users = 0
    if table_exists(conn, "platform_user"):
        users = int(
            conn.execute(
                "select count(*) as count from platform_user where role_code = ?",
                (role_code,),
            ).fetchone()["count"]
        )
    api_keys = 0
    if table_exists(conn, "platform_api_key"):
        api_keys = int(
            conn.execute(
                "select count(*) as count from platform_api_key where role_code = ? and revoked = 0 and expires_at > ?",
                (role_code, _now()),
            ).fetchone()["count"]
        )
    sso_mappings = 0
    if table_exists(conn, "sso_group_mapping"):
        sso_mappings = int(
            conn.execute(
                "select count(*) as count from sso_group_mapping where role_code = ?",
                (role_code,),
            ).fetchone()["count"]
        )
    policies = int(
        conn.execute(
            "select count(*) as count from permission_policy where role_id = ?",
            (role_id,),
        ).fetchone()["count"]
    )
    tool_authorizations = int(
        conn.execute(
            "select count(*) as count from tool_authorization where role_id = ?",
            (role_id,),
        ).fetchone()["count"]
    )
    return {
        "userCount": users,
        "apiKeyCount": api_keys,
        "ssoMappingCount": sso_mappings,
        "policyCount": policies,
        "toolAuthorizationCount": tool_authorizations,
    }


def update_role_capabilities(
    platform_db: PlatformDb,
    role_id: int,
    capabilities: Any,
    actor: str = "system",
    actor_role_code: str = "",
) -> dict[str, Any]:
    """Replace a custom role's grants without changing its member assignments."""
    granted = validate_role_capabilities(capabilities)
    with connect(platform_db) as conn:
        row = conn.execute(
            "select * from permission_role where id = ?",
            (role_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"角色不存在: {role_id}")
        if int(row["is_system"] or 0) or str(row["code"]) in ROLE_CAPABILITIES:
            raise ValueError(f"内置或系统角色的权限不能修改: {row['code']}")
        if str(row["code"]) == actor_role_code and CAP_ADMIN not in granted:
            raise ValueError("不能移除当前登录账号角色中的平台管理能力。")
        before = role_capabilities_in_connection(conn, str(row["code"]))
        conn.execute("delete from permission_role_capability where role_id = ?", (role_id,))
        conn.executemany(
            "insert into permission_role_capability (role_id, capability) values (?, ?)",
            [(role_id, capability) for capability in sorted(granted)],
        )
        conn.execute(
            "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
            (
                actor,
                "update_role_capabilities",
                "permission_role",
                str(role_id),
                json.dumps(
                    {
                        "code": row["code"],
                        "before": sorted(before),
                        "after": sorted(granted),
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        return {
            **dict(row),
            "capabilities": sorted(granted),
            "editable": not int(row["is_system"] or 0),
            **_role_usage_counts(conn, role_id, str(row["code"])),
        }


def update_role(
    platform_db: PlatformDb,
    role_id: int,
    name: str,
    description: str,
    capabilities: Any,
    actor: str = "system",
    actor_role_code: str = "",
) -> dict[str, Any]:
    """Replace a custom role's metadata and grants in one transaction."""
    role_name = (name or "").strip()
    if not role_name:
        raise ValueError("角色名称不能为空。")
    granted = validate_role_capabilities(capabilities)
    with connect(platform_db) as conn:
        row = conn.execute(
            "select * from permission_role where id = ?",
            (role_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"角色不存在: {role_id}")
        if int(row["is_system"] or 0) or str(row["code"]) in ROLE_CAPABILITIES:
            raise ValueError(f"内置或系统角色的权限不能修改: {row['code']}")
        before = role_capabilities_in_connection(conn, str(row["code"]))
        if str(row["code"]) == actor_role_code and CAP_ADMIN not in granted and CAP_ADMIN in before:
            raise ValueError("不能移除当前登录账号角色中的平台管理能力。")
        conn.execute(
            "update permission_role set name = ?, description = ? where id = ?",
            (role_name, description or "", role_id),
        )
        conn.execute("delete from permission_role_capability where role_id = ?", (role_id,))
        conn.executemany(
            "insert into permission_role_capability (role_id, capability) values (?, ?)",
            [(role_id, capability) for capability in sorted(granted)],
        )
        conn.execute(
            "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
            (
                actor,
                "update_role",
                "permission_role",
                str(role_id),
                json.dumps(
                    {
                        "code": row["code"],
                        "nameBefore": row["name"],
                        "nameAfter": role_name,
                        "capabilitiesBefore": sorted(before),
                        "capabilitiesAfter": sorted(granted),
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        updated = conn.execute("select * from permission_role where id = ?", (role_id,)).fetchone()
        return {
            **dict(updated),
            "capabilities": sorted(granted),
            "editable": True,
            **_role_usage_counts(conn, role_id, str(updated["code"])),
        }


def delete_role(platform_db: PlatformDb, role_id: int, actor: str = "system") -> dict[str, Any]:
    """Delete an unused custom role and report the configuration rows removed with it.

    Policy and tool-authorization counts are deliberately re-read inside this transaction.
    The counts shown by the role list are advisory: another request can attach a policy
    between that read and this delete, so the response reports what this transaction removed.
    """
    with connect(platform_db) as conn:
        row = conn.execute(
            "select * from permission_role where id = ?",
            (role_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"角色不存在: {role_id}")
        if int(row["is_system"] or 0) or str(row["code"]) in ROLE_CAPABILITIES:
            raise ValueError(f"内置或系统角色的权限不能修改: {row['code']}")
        usage = _role_usage_counts(conn, role_id, str(row["code"]))
        if usage["userCount"] or usage["apiKeyCount"] or usage["ssoMappingCount"]:
            raise ValueError(
                "角色仍被使用: 用户 {users}、有效 API Key {apiKeys}、SSO 映射 {ssoMappings}".format(
                    users=usage["userCount"],
                    apiKeys=usage["apiKeyCount"],
                    ssoMappings=usage["ssoMappingCount"],
                )
            )
        deleted_policies = int(
            conn.execute(
                "select count(*) from permission_policy where role_id = ?",
                (role_id,),
            ).fetchone()[0]
        )
        deleted_tools = int(
            conn.execute(
                "select count(*) from tool_authorization where role_id = ?",
                (role_id,),
            ).fetchone()[0]
        )
        conn.execute("delete from permission_role where id = ?", (role_id,))
        conn.execute(
            "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
            (
                actor,
                "delete_role",
                "permission_role",
                str(role_id),
                json.dumps(
                    {
                        "code": row["code"],
                        "name": row["name"],
                        "deletedPolicies": deleted_policies,
                        "deletedToolAuthorizations": deleted_tools,
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        return {
            "deleted": True,
            "roleCode": row["code"],
            "deletedPolicies": deleted_policies,
            "deletedToolAuthorizations": deleted_tools,
        }


def _seed_role_capabilities(
    conn: Any,
    role_id: int,
    capabilities: frozenset[str],
) -> None:
    """Backfill a built-in role without overwriting an administrator's explicit grants."""
    existing = conn.execute(
        "select count(*) from permission_role_capability where role_id = ?",
        (role_id,),
    ).fetchone()[0]
    if int(existing):
        return
    conn.executemany(
        "insert into permission_role_capability (role_id, capability) values (?, ?)",
        [(role_id, capability) for capability in sorted(capabilities)],
    )


def upsert_permission_policy(
    platform_db: PlatformDb,
    role_id: int,
    object_code: str,
    can_read: bool = True,
    can_write: bool = False,
    can_execute: bool = False,
    can_delete: bool = False,
    filter_expression: str = "",
    description: str = "",
    ontology_id: int = 0,
) -> dict[str, Any]:
    """Create or update an object-level policy.

    `ontology_id` defaults to 0, meaning "any ontology". That keeps existing
    single-ontology deployments working unchanged while allowing two ontologies
    that define the same object code to hold distinct policies -- the defect
    recorded in docs/architecture-debt.md.
    """
    with connect(platform_db) as conn:
        existing = conn.execute(
            "select id from permission_policy where role_id = ? and object_code = ? and ontology_id = ?",
            (role_id, object_code, ontology_id),
        ).fetchone()
        if existing:
            conn.execute(
                """update permission_policy set can_read=?, can_write=?, can_execute=?, can_delete=?,
                filter_expression=?, description=? where role_id=? and object_code=? and ontology_id=?""",
                (
                    1 if can_read else 0,
                    1 if can_write else 0,
                    1 if can_execute else 0,
                    1 if can_delete else 0,
                    filter_expression,
                    description,
                    role_id,
                    object_code,
                    ontology_id,
                ),
            )
        else:
            conn.execute(
                """insert into permission_policy (role_id, object_code, can_read, can_write, can_execute, can_delete, filter_expression, description, ontology_id)
                values (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    role_id,
                    object_code,
                    1 if can_read else 0,
                    1 if can_write else 0,
                    1 if can_execute else 0,
                    1 if can_delete else 0,
                    filter_expression,
                    description,
                    ontology_id,
                ),
            )
        conn.commit()
        row = conn.execute(
            "select * from permission_policy where role_id = ? and object_code = ?",
            (role_id, object_code),
        ).fetchone()
        return dict(row)


def check_permission(
    platform_db: PlatformDb,
    role_code: str,
    object_code: str,
    operation: str = "read",
    *,
    ontology_id: int | None = None,
    instance_id: str = "",
) -> dict[str, Any]:
    """Decide whether a role may perform an operation on an object.

    When `instance_id` is supplied and the policy carries a row filter, the filter
    is actually evaluated against that instance. Previously the expression was
    returned verbatim and never applied, which meant a deployment could believe it
    had row-level isolation while having none -- the reason this was flagged in
    SECURITY.md rather than merely listed as unfinished.

    Callers that omit `instance_id` get `filterExpression` plus
    `filterApplied: False`, so "I did not evaluate this" is distinguishable from
    "there was nothing to evaluate".
    """
    with connect(platform_db) as conn:
        role = conn.execute("select id from permission_role where code = ?", (role_code,)).fetchone()
        if role is None:
            return {"allowed": False, "reason": f"角色 '{role_code}' 不存在"}
        # Prefer a policy scoped to this ontology over the wildcard (ontology_id
        # 0), so two ontologies sharing an object code no longer share a policy.
        # Ordering by ontology_id desc puts the specific match first.
        candidates = conn.execute(
            """
            select * from permission_policy
            where role_id = ? and object_code = ? and ontology_id in (?, 0)
            order by ontology_id desc
            """,
            (int(role["id"]), object_code, ontology_id or 0),
        ).fetchall()
        policy = candidates[0] if candidates else None
        if policy is None:
            return {"allowed": False, "reason": f"角色 '{role_code}' 对对象 '{object_code}' 无策略"}
        col = f"can_{operation}"
        # Keep .keys() here. `col in policy` on a sqlite3.Row tests the row's
        # *values*, not its column names, so removing it would silently deny
        # every permission.
        allowed = bool(policy[col]) if col in policy.keys() else False  # noqa: SIM118
        filter_expression = (_row_value(policy, "filter_expression") or "").strip()

    result: dict[str, Any] = {
        "allowed": allowed,
        "roleCode": role_code,
        "objectCode": object_code,
        "operation": operation,
        "filterExpression": filter_expression or None,
        "filterApplied": False,
    }
    if not allowed or not filter_expression:
        return result

    if not instance_id:
        # The capability check passed but the row filter has not been evaluated.
        # Say so explicitly instead of implying a full decision.
        result["reason"] = "已通过能力校验；未提供实例标识，行级过滤未求值。"
        return result

    resolved_ontology = ontology_id
    if resolved_ontology is None:
        resolved_ontology = _resolve_policy_ontology(platform_db, object_code)

    # Same sandbox and the same fail-closed stance as rule evaluation: a filter
    # that cannot be evaluated denies access.
    verdict = _evaluate_guard(
        platform_db,
        filter_expression,
        ontology_id=resolved_ontology or 0,
        object_code=object_code,
        instance_id=instance_id,
        # Not a transition guard: this is the role's row-level *visibility* filter, and the
        # user who has to fix it configured it on a permission policy. Calling it a guard
        # sent them looking in the workflow they never touched.
        subject="行级访问过滤表达式",
    )
    result["filterApplied"] = True
    # False when the filter could not be evaluated at all, which is a different situation
    # from a filter that evaluated and excluded the row. Callers that render an empty list
    # need to tell those apart: one means "nothing is visible", the other "we could not
    # ask", and only the second is a misconfiguration someone can fix.
    result["filterEvaluated"] = bool(verdict.get("evaluated", True))
    result["instanceId"] = instance_id
    result["allowed"] = bool(verdict["passed"])
    result["reason"] = verdict["reason"]
    return result


def _resolve_policy_ontology(platform_db: PlatformDb, object_code: str) -> int | None:
    """Find the ontology owning an object code.

    permission_policy is keyed on a bare object_code with no ontology dimension,
    so two ontologies defining the same code share one policy row. That defect is
    recorded in README and docs/architecture-debt.md; this resolves the most
    recently created match and reports ambiguity to the caller's log rather than
    guessing silently.
    """
    with connect(platform_db) as conn:
        rows = conn.execute(
            "select ontology_id from business_object where code = ? order by ontology_id desc",
            (object_code,),
        ).fetchall()
    if not rows:
        return None
    if len(rows) > 1:
        logger.warning(
            "对象编码 %s 在 %d 个本体中重复，权限策略缺少本体维度，已取最新本体 %s。",
            object_code,
            len(rows),
            rows[0]["ontology_id"],
        )
    return int(rows[0]["ontology_id"])


def list_policies(platform_db: PlatformDb, role_id: int | None = None) -> list[dict[str, Any]]:
    with connect(platform_db) as conn:
        if role_id:
            rows = conn.execute(
                "select pp.*, pr.code as role_code, pr.name as role_name from permission_policy pp join permission_role pr on pr.id = pp.role_id where pp.role_id = ? order by pp.id",
                (role_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                "select pp.*, pr.code as role_code, pr.name as role_name from permission_policy pp join permission_role pr on pr.id = pp.role_id order by pp.id"
            ).fetchall()
        return [dict(r) for r in rows]


# ============================================================
# Tool Definition & Authorization
# ============================================================


def register_tool(
    platform_db: PlatformDb,
    code: str,
    name: str,
    description: str = "",
    tool_type: str = "function",
    input_schema: dict[str, Any] | None = None,
    risk_level: str = "low",
    requires_review: bool = False,
) -> dict[str, Any]:
    with connect(platform_db) as conn:
        conn.execute(
            """insert into tool_definition (code, name, description, tool_type, input_schema, risk_level, requires_review)
            values (?, ?, ?, ?, ?, ?, ?)""",
            (
                code,
                name,
                description,
                tool_type,
                json.dumps(input_schema or {}, ensure_ascii=False),
                risk_level,
                1 if requires_review else 0,
            ),
        )
        tid = last_insert_id(conn)
        conn.commit()
        row = conn.execute("select * from tool_definition where id = ?", (tid,)).fetchone()
        return dict(row)


def list_tools(platform_db: PlatformDb) -> list[dict[str, Any]]:
    with connect(platform_db) as conn:
        return [dict(r) for r in conn.execute("select * from tool_definition order by id").fetchall()]


def authorize_tool(
    platform_db: PlatformDb,
    role_id: int,
    tool_id: int,
    allowed: bool = True,
    max_calls_per_hour: int = 100,
) -> dict[str, Any]:
    with connect(platform_db) as conn:
        existing = conn.execute(
            "select id from tool_authorization where role_id = ? and tool_id = ?",
            (role_id, tool_id),
        ).fetchone()
        if existing:
            conn.execute(
                "update tool_authorization set allowed=?, max_calls_per_hour=? where role_id=? and tool_id=?",
                (1 if allowed else 0, max_calls_per_hour, role_id, tool_id),
            )
        else:
            conn.execute(
                "insert into tool_authorization (role_id, tool_id, allowed, max_calls_per_hour) values (?, ?, ?, ?)",
                (role_id, tool_id, 1 if allowed else 0, max_calls_per_hour),
            )
        conn.commit()
        row = conn.execute(
            "select * from tool_authorization where role_id = ? and tool_id = ?",
            (role_id, tool_id),
        ).fetchone()
        return dict(row)


def check_tool_authorization(
    platform_db: PlatformDb,
    role_code: str,
    tool_code: str,
) -> dict[str, Any]:
    with connect(platform_db) as conn:
        role = conn.execute("select id from permission_role where code = ?", (role_code,)).fetchone()
        tool = conn.execute(
            "select id, risk_level, requires_review from tool_definition where code = ?", (tool_code,)
        ).fetchone()
        if role is None:
            return {"allowed": False, "reason": f"角色 '{role_code}' 不存在"}
        if tool is None:
            return {"allowed": False, "reason": f"工具 '{tool_code}' 不存在"}
        auth = conn.execute(
            "select * from tool_authorization where role_id = ? and tool_id = ?",
            (int(role["id"]), int(tool["id"])),
        ).fetchone()
        if auth is None:
            return {"allowed": False, "reason": f"角色 '{role_code}' 未被授权使用工具 '{tool_code}'"}
        allowed = bool(auth["allowed"])
        return {
            "allowed": allowed,
            "roleCode": role_code,
            "toolCode": tool_code,
            "riskLevel": tool["risk_level"],
            "requiresReview": bool(tool["requires_review"]),
            "maxCallsPerHour": int(auth["max_calls_per_hour"]),
        }


def log_tool_execution(
    platform_db: PlatformDb,
    tool_code: str,
    agent_role: str = "",
    object_code: str = "",
    instance_id: str = "",
    input_args: dict[str, Any] | None = None,
    result_summary: str = "",
    status: str = "success",
    error: str = "",
    duration_ms: int = 0,
    requires_review: bool = False,
) -> dict[str, Any]:
    with connect(platform_db) as conn:
        tool = conn.execute("select id from tool_definition where code = ?", (tool_code,)).fetchone()
        tool_id = int(tool["id"]) if tool else None
        conn.execute(
            """insert into tool_execution_log
            (tool_id, tool_code, agent_role, object_code, instance_id, input_args, result_summary, status, error, duration_ms, requires_review)
            values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                tool_id,
                tool_code,
                agent_role,
                object_code,
                instance_id,
                json.dumps(input_args or {}, ensure_ascii=False),
                result_summary,
                status,
                error,
                duration_ms,
                1 if requires_review else 0,
            ),
        )
        lid = last_insert_id(conn)
        conn.commit()
        row = conn.execute("select * from tool_execution_log where id = ?", (lid,)).fetchone()
        return dict(row)


def list_pending_reviews(platform_db: PlatformDb, limit: int = 50) -> list[dict[str, Any]]:
    """Tool executions held for review, newest first.

    Clamped rather than trusted, for the reason `decisions.list_decisions` gives: `LIMIT -1`
    is "no limit" in SQLite, so an unclamped limit is an unbounded response.
    """
    with connect(platform_db) as conn:
        rows = conn.execute(
            """select * from tool_execution_log
            where requires_review = 1 and reviewed_by is null
            order by id desc limit ?""",
            (clamp_page_size(limit),),
        ).fetchall()
        return [dict(r) for r in rows]


def review_tool_execution(
    platform_db: PlatformDb,
    log_id: int,
    reviewer: str,
    decision: str,
) -> dict[str, Any]:
    if decision not in ("approved", "rejected"):
        raise ValueError("decision 必须是 approved 或 rejected")
    with connect(platform_db) as conn:
        existing = conn.execute("select id from tool_execution_log where id = ?", (log_id,)).fetchone()
        if existing is None:
            raise ValueError(f"工具执行记录不存在: {log_id}")
        conn.execute(
            "update tool_execution_log set reviewed_by = ?, reviewed_at = ?, review_decision = ? where id = ?",
            (reviewer, _now(), decision, log_id),
        )
        conn.commit()
        row = conn.execute("select * from tool_execution_log where id = ?", (log_id,)).fetchone()
        return dict(row)


def seed_default_tools(platform_db: PlatformDb) -> None:
    defaults = [
        ("explain_instance", "解释实例", "解释业务实例的详细属性和来源", "query", "low", False),
        ("assess_instance", "合规研判", "对业务实例执行规则合规性检查", "query", "medium", False),
        ("preflight_operation", "操作预检", "预检操作是否满足执行条件", "query", "medium", False),
        ("knowledge_overview", "知识概览", "查看业务对象的规则和关系概览", "query", "low", False),
        ("decision_consistency", "一致性评估", "批量评估决策一致性分布", "query", "low", False),
        ("submit_action", "提交操作", "提交业务操作到传统系统执行", "mutation", "high", True),
        ("modify_instance", "修改实例", "修改业务实例属性", "mutation", "high", True),
    ]
    for code, name, desc, tool_type, risk, review in defaults:
        try:
            register_tool(platform_db, code, name, desc, tool_type, risk_level=risk, requires_review=review)
        except Exception as error:
            # Re-seeding on every startup is expected to hit uniqueness
            # conflicts; anything else is worth surfacing in the log.
            logger.debug("跳过工具 %s 的初始化: %s", code, error)


def seed_default_roles_and_policies(platform_db: PlatformDb) -> None:
    roles = [
        ("admin", "系统管理员", "拥有所有权限", True),
        ("ontology_engineer", "本体工程师", "可建模、审核并发布本体版本", False),
        ("business_expert", "业务专家", "可查看和审核业务对象", False),
        ("analyst", "分析师", "只读访问业务数据", False),
        ("operator", "操作员", "可执行业务操作", False),
        ("ai_agent", "AI智能体", "通过智能体访问本体系统", False),
    ]
    role_ids = {}
    for code, name, desc, is_sys in roles:
        try:
            r = create_role(
                platform_db,
                code,
                name,
                desc,
                is_sys,
                capabilities=ROLE_CAPABILITIES[code],
            )
            role_ids[code] = r["id"]
        except Exception as error:
            logger.debug("角色 %s 已存在或创建失败: %s", code, error)
            with connect(platform_db) as conn:
                row = conn.execute("select id from permission_role where code = ?", (code,)).fetchone()
                if row:
                    role_ids[code] = int(row["id"])
                    _seed_role_capabilities(conn, int(row["id"]), ROLE_CAPABILITIES[code])

    # Seed policies for the business objects that are actually modelled, so the
    # defaults follow whichever domain was onboarded instead of a built-in list.
    with connect(platform_db) as conn:
        objects = [
            row["code"] for row in conn.execute("select distinct code from business_object order by code").fetchall()
        ]
    if not objects:
        # Nothing modelled yet; object policies are seeded again on a later call
        # once a data source has been onboarded. Tool authorization below does
        # not depend on business objects, so it still runs.
        logger.debug("尚无业务对象，暂不初始化对象级权限策略")

    # read, write, execute, delete
    role_permissions: dict[str, tuple[bool, bool, bool, bool]] = {
        "admin": (True, True, True, True),
        "ontology_engineer": (True, True, False, False),
        "business_expert": (True, True, False, False),
        "analyst": (True, False, False, False),
        "operator": (True, False, True, False),
        "ai_agent": (True, False, False, False),
    }
    for role_code, permissions in role_permissions.items():
        if role_code not in role_ids:
            continue
        read, write, execute, delete = permissions
        for obj in objects:
            try:
                upsert_permission_policy(platform_db, role_ids[role_code], obj, read, write, execute, delete)
            except Exception as error:
                logger.debug("策略初始化跳过 %s/%s: %s", role_code, obj, error)

    tools = list_tools(platform_db)
    tool_map = {t["code"]: t["id"] for t in tools}
    ai_tools = [
        "explain_instance",
        "assess_instance",
        "preflight_operation",
        "knowledge_overview",
        "decision_consistency",
    ]
    for tool_code in ai_tools:
        if tool_code in tool_map and "ai_agent" in role_ids:
            try:
                authorize_tool(platform_db, role_ids["ai_agent"], tool_map[tool_code], True)
            except Exception as error:
                logger.debug("工具授权初始化跳过 %s: %s", tool_code, error)
