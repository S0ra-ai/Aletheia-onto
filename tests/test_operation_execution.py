"""Declared operations can be joined to source APIs and preflighted safely."""

from __future__ import annotations

import ontology_platform.operation_execution as operation_execution
import pytest
from ontology_platform.bootstrap import prepare_database
from ontology_platform.database import connect, initialize_platform_db
from ontology_platform.demo import run_contract_demo
from ontology_platform.operation_execution import list_operation_bindings, preflight_operation
from ontology_platform.operation_types import create_operation


@pytest.fixture
def platform(tmp_path):
    path = tmp_path / "platform.sqlite3"
    initialize_platform_db(path)
    with connect(path) as conn:
        prepare_database(conn)
    result = run_contract_demo(path, tmp_path / "contracts.sqlite3")
    return {"path": path, "ontology_id": result["ontologyId"], "object_code": result["objectCode"]}


def test_an_exact_semantic_action_binds_the_declared_operation(platform):
    operation = create_operation(
        platform["path"],
        platform["ontology_id"],
        code="submit_for_approval",
        name="提交合同审批",
        object_code=platform["object_code"],
        operation_type="transition",
        input_attributes=["amount"],
        actor="alice",
    )
    bindings = list_operation_bindings(platform["path"], platform["ontology_id"])
    item = next(row for row in bindings["items"] if row["id"] == operation["id"])
    assert item["binding"]["status"] == "ready"
    assert item["binding"]["match"] == "semantic_action"
    assert item["binding"]["api"]["semanticAction"] == f"{platform['object_code']}.submit_for_approval"
    assert bindings["summary"]["ready"] == 1


def test_an_operation_code_that_only_appears_in_the_api_name_is_a_candidate(platform):
    operation = create_operation(
        platform["path"],
        platform["ontology_id"],
        code="submit_contract",
        name="提交合同",
        object_code=platform["object_code"],
        operation_type="action",
        actor="alice",
    )
    bindings = list_operation_bindings(platform["path"], platform["ontology_id"])
    item = next(row for row in bindings["items"] if row["id"] == operation["id"])
    assert item["binding"]["status"] == "candidate"
    assert item["binding"]["match"] == "operation_code"
    assert "语义动作" in "".join(item["binding"]["gaps"])


def test_preflight_evaluates_the_sandboxed_precondition_and_never_executes_the_api(platform):
    operation = create_operation(
        platform["path"],
        platform["ontology_id"],
        code="submit_for_approval",
        name="提交合同审批",
        object_code=platform["object_code"],
        operation_type="transition",
        input_attributes=["amount"],
        precondition_expression="amount > 0",
        actor="alice",
    )
    passed = preflight_operation(
        platform["path"],
        platform["ontology_id"],
        operation["id"],
        values={"amount": 100},
        actor="alice",
    )
    assert passed["preconditionSatisfied"] is True
    assert passed["executable"] is True
    assert passed["binding"]["status"] == "ready"

    refused = preflight_operation(
        platform["path"],
        platform["ontology_id"],
        operation["id"],
        values={"amount": -1},
        actor="alice",
    )
    assert refused["preconditionSatisfied"] is False
    assert refused["executable"] is False
    assert "前置条件未通过" in "".join(refused["gaps"])

    missing = preflight_operation(
        platform["path"],
        platform["ontology_id"],
        operation["id"],
        values={},
        actor="alice",
    )
    assert missing["executable"] is False
    assert missing["missingInputs"] == ["amount"]

    with connect(platform["path"]) as conn:
        audit = conn.execute(
            "select detail from audit_log where action = 'operation_preflight' order by id desc limit 1"
        ).fetchone()
    assert '"executable": false' in audit["detail"]


def test_preflight_can_read_an_instance_and_accepts_instance_backed_values(platform):
    operation = create_operation(
        platform["path"],
        platform["ontology_id"],
        code="submit_for_approval",
        name="提交合同审批",
        object_code=platform["object_code"],
        operation_type="transition",
        precondition_expression="amount > 0",
        actor="alice",
    )
    result = preflight_operation(
        platform["path"],
        platform["ontology_id"],
        operation["id"],
        instance_id="1",
        actor="alice",
    )
    assert result["instanceId"] == "1"
    assert result["preconditionSatisfied"] is True
    assert result["executable"] is True


def test_an_unreadable_instance_is_a_preflight_gap_not_a_server_error(platform, monkeypatch):
    operation = create_operation(
        platform["path"],
        platform["ontology_id"],
        code="submit_for_approval",
        name="提交合同审批",
        object_code=platform["object_code"],
        operation_type="transition",
        precondition_expression="amount > 0",
        actor="alice",
    )

    def fail(*args, **kwargs):
        raise RuntimeError("MySQL 运行时读取需要安装 PyMySQL。")

    monkeypatch.setattr(operation_execution, "_instance_values", fail)
    result = preflight_operation(
        platform["path"],
        platform["ontology_id"],
        operation["id"],
        values={"amount": 100},
        instance_id="1",
        actor="alice",
    )
    assert result["instanceError"]
    assert result["preconditionSatisfied"] is True
    assert result["executable"] is False
    assert any("实例属性读取失败" in gap for gap in result["gaps"])
