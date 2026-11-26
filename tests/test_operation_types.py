"""Business operations are declarations, and constraints have one readable catalog."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from ontology_platform.axioms import AxiomSpec, declare_axiom
from ontology_platform.bootstrap import prepare_database
from ontology_platform.constraint_catalog import list_constraints
from ontology_platform.database import connect, initialize_platform_db
from ontology_platform.demo import run_contract_demo
from ontology_platform.governance import derive_ontology_version, upsert_business_rule
from ontology_platform.ontology_bundle import export_ontology_bundle, import_ontology_bundle
from ontology_platform.operation_types import (
    OperationTypeError,
    create_operation,
    delete_operation,
    list_operations,
    update_operation,
)
from ontology_platform.workflow_permission import seed_default_roles_and_policies

PASSWORD = "operation-test-password"


@pytest.fixture
def platform(tmp_path):
    path = tmp_path / "platform.sqlite3"
    initialize_platform_db(path)
    with connect(path) as conn:
        prepare_database(conn)
    result = run_contract_demo(path, tmp_path / "contracts.sqlite3")
    seed_default_roles_and_policies(path)
    return {"path": path, "ontology_id": result["ontologyId"], "object_code": result["objectCode"]}


def test_operation_is_validated_listed_and_audited(platform):
    created = create_operation(
        platform["path"],
        platform["ontology_id"],
        code="SubmitContract",
        name="提交合同审批",
        object_code=platform["object_code"],
        operation_type="transition",
        input_attributes=["amount", "status"],
        output_attributes=["amount"],
        precondition_expression="amount > 0",
        requires_review=True,
        review_role="business_expert",
        actor="alice",
    )
    assert created["operationType"] == "transition"
    assert created["inputAttributes"] == ["amount", "status"]
    assert created["enabled"] is True
    listed = list_operations(platform["path"], platform["ontology_id"])
    assert listed["items"][0]["code"] == "SubmitContract"
    assert listed["objects"][0]["attributes"]
    with connect(platform["path"]) as conn:
        audit = conn.execute(
            "select actor, action from audit_log where action = 'create_business_operation' order by id desc limit 1"
        ).fetchone()
    assert (audit["actor"], audit["action"]) == ("alice", "create_business_operation")


@pytest.mark.parametrize(
    "kwargs,message",
    [
        ({"code": "bad code"}, "操作编码"),
        ({"name": ""}, "操作名称不能为空"),
        ({"object_code": "missing"}, "业务对象不存在"),
        ({"operation_type": "teleport"}, "操作类型不受支持"),
        ({"input_attributes": ["missing"]}, "操作属性不存在"),
        ({"precondition_expression": "unknown > 0"}, "不存在的属性"),
    ],
)
def test_invalid_operations_are_refused(platform, kwargs, message):
    values = {
        "code": "SubmitContract",
        "name": "提交合同审批",
        "object_code": platform["object_code"],
        "operation_type": "action",
    }
    values.update(kwargs)
    with pytest.raises(OperationTypeError, match=message):
        create_operation(platform["path"], platform["ontology_id"], **values)


def test_operation_update_and_delete_are_draft_only_and_audited(platform):
    operation = create_operation(
        platform["path"],
        platform["ontology_id"],
        code="SubmitContract",
        name="提交合同审批",
        object_code=platform["object_code"],
        operation_type="action",
        actor="alice",
    )
    updated = update_operation(
        platform["path"],
        platform["ontology_id"],
        operation["id"],
        name="提交合同",
        object_code=platform["object_code"],
        operation_type="transition",
        input_attributes=["amount"],
        precondition_expression="amount > 0",
        actor="alice",
    )
    assert updated["operationType"] == "transition"
    with connect(platform["path"]) as conn:
        conn.execute("update ontology set status = 'published' where id = ?", (platform["ontology_id"],))
    with pytest.raises(OperationTypeError, match="不可修改"):
        update_operation(
            platform["path"],
            platform["ontology_id"],
            operation["id"],
            name="提交合同",
            object_code=platform["object_code"],
            operation_type="transition",
        )
    with pytest.raises(OperationTypeError, match="不可修改"):
        delete_operation(platform["path"], platform["ontology_id"], operation["id"])
    with connect(platform["path"]) as conn:
        conn.execute("update ontology set status = 'draft' where id = ?", (platform["ontology_id"],))
    assert delete_operation(platform["path"], platform["ontology_id"], operation["id"], actor="alice")["deleted"]
    with connect(platform["path"]) as conn:
        actions = [
            row["action"]
            for row in conn.execute("select action from audit_log where target_type = 'business_operation' order by id")
        ]
    assert actions == ["create_business_operation", "update_business_operation", "delete_business_operation"]


def test_derivation_copies_operation_types(platform):
    create_operation(
        platform["path"],
        platform["ontology_id"],
        code="SubmitContract",
        name="提交合同审批",
        object_code=platform["object_code"],
        operation_type="action",
        input_attributes=["amount"],
        precondition_expression="amount > 0",
        actor="alice",
    )
    with connect(platform["path"]) as conn:
        conn.execute("update ontology set status = 'published' where id = ?", (platform["ontology_id"],))
    derived = derive_ontology_version(platform["path"], platform["ontology_id"], "2.0.0", "architect")
    assert derived["copiedCounts"]["operationTypes"] == 1
    copied = list_operations(platform["path"], derived["id"])["items"][0]
    assert copied["code"] == "SubmitContract"
    assert copied["preconditionExpression"] == "amount > 0"


def test_bundle_round_trip_carries_operation_types(platform):
    create_operation(
        platform["path"],
        platform["ontology_id"],
        code="SubmitContract",
        name="提交合同审批",
        object_code=platform["object_code"],
        operation_type="action",
        input_attributes=["amount"],
        output_attributes=["status"],
        requires_review=True,
        review_role="business_expert",
        actor="alice",
    )
    with connect(platform["path"]) as conn:
        conn.execute("update ontology set status = 'published' where id = ?", (platform["ontology_id"],))
        source_id = int(conn.execute("select id from data_source").fetchone()["id"])
    bundle = export_ontology_bundle(platform["path"], platform["ontology_id"])
    assert bundle["operationTypes"][0]["code"] == "SubmitContract"
    assert bundle["counts"]["operationTypes"] == 1
    source_key = bundle["sources"][0]["key"]
    imported = import_ontology_bundle(
        platform["path"],
        bundle,
        version="imported-operation",
        source_bindings={source_key: source_id},
        actor="alice",
    )
    assert imported["counts"]["operationTypes"] == 1
    copied = list_operations(platform["path"], imported["ontologyId"])["items"][0]
    assert copied["inputAttributes"] == ["amount"]
    assert copied["requiresReview"] is True


def test_constraint_catalog_unifies_rules_and_axioms(platform):
    upsert_business_rule(
        platform["path"],
        platform["ontology_id"],
        "positive_amount",
        "金额必须为正",
        "validation",
        platform["object_code"],
        "amount > 0",
        "blocking",
        "合同金额必须大于零。",
        "tester",
    )
    declare_axiom(
        platform["path"],
        platform["ontology_id"],
        AxiomSpec(
            "amount_required", "required_attribute", f"{platform['object_code']}.amount", note="Amount is required"
        ),
        actor="tester",
    )
    catalog = list_constraints(platform["path"], platform["ontology_id"])
    sources = {item["source"] for item in catalog["items"]}
    assert {"rule", "axiom"} <= sources
    rule = next(item for item in catalog["items"] if item["source"] == "rule" and item["code"] == "positive_amount")
    assert rule["expression"] == "amount > 0"
    assert rule["severity"] == "blocking"


@pytest.fixture
def client(platform, monkeypatch):
    import importlib

    import ontology_platform.api as api
    import ontology_platform.database as database

    monkeypatch.setenv("ONTOLOGY_ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ONTOLOGY_ADMIN_PASSWORD", PASSWORD)
    monkeypatch.delenv("ONTOLOGY_AUTH_DISABLED", raising=False)
    monkeypatch.setattr(database, "_platform_adapter", None)
    monkeypatch.setattr(database, "DEFAULT_PLATFORM_DB", platform["path"])
    api = importlib.reload(api)
    monkeypatch.setattr(api, "DEFAULT_PLATFORM_DB", platform["path"])
    with TestClient(api.app) as result:
        result.ontology_id = platform["ontology_id"]  # type: ignore[attr-defined]
        yield result
    database._platform_adapter = None


def test_operation_http_flow(client):
    login = client.post("/auth/login", json={"username": "admin", "password": PASSWORD})
    headers = {"Authorization": f"Bearer {login.json()['token']}"}
    ontology_id = client.ontology_id  # type: ignore[attr-defined]
    created = client.post(
        f"/ontologies/{ontology_id}/operation-types",
        headers=headers,
        json={
            "code": "SubmitContract",
            "name": "提交合同审批",
            "objectCode": "contract",
            "operationType": "action",
            "inputAttributes": ["amount"],
            "preconditionExpression": "amount > 0",
        },
    )
    assert created.status_code == 201, created.text
    listed = client.get(f"/ontologies/{ontology_id}/operation-types", headers=headers)
    assert listed.json()["items"][0]["code"] == "SubmitContract"
    constraints = client.get(f"/ontologies/{ontology_id}/constraints", headers=headers)
    assert constraints.status_code == 200
    assert constraints.json()["items"]
