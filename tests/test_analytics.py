"""Grounded analytics: questions produce a visible, permission-aware SQL plan."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from ontology_platform.analytics import (
    AnalyticsError,
    compile_filter_sql,
    create_bookmark,
    delete_bookmark,
    execute_query,
    list_bookmarks,
    plan_query,
    run_bookmark,
)
from ontology_platform.bootstrap import prepare_database
from ontology_platform.database import connect, initialize_platform_db
from ontology_platform.demo import run_contract_demo
from ontology_platform.metric_definitions import create_metric
from ontology_platform.workflow_permission import seed_default_roles_and_policies

PASSWORD = "analytics-test-password"


@pytest.fixture
def platform(tmp_path):
    path = tmp_path / "platform.sqlite3"
    initialize_platform_db(path)
    with connect(path) as conn:
        prepare_database(conn)
    result = run_contract_demo(path, tmp_path / "contracts.sqlite3")
    seed_default_roles_and_policies(path)
    create_metric(
        path,
        result["ontologyId"],
        code="ContractCount",
        name="合同总数",
        object_code=result["objectCode"],
        aggregation="count",
        description="当前版本下的合同总数",
        actor="tester",
    )
    return {"path": path, "ontology_id": result["ontologyId"], "object_code": result["objectCode"]}


def test_governed_metric_produces_sql_and_rows(platform):
    result = execute_query(
        platform["path"],
        platform["ontology_id"],
        "现在的合同总数是多少？",
        role_code="analyst",
    )
    assert result["requiresClarification"] is False
    assert result["plan"]["metricCode"] == "ContractCount"
    assert result["plan"]["aggregation"] == "count"
    assert "count(*)" in result["plan"]["sql"]
    assert result["rows"][0]["value"] == 3
    assert result["chart"]["type"] == "kpi"


def test_plan_does_not_invent_an_object_or_measure(platform):
    result = plan_query(
        platform["path"],
        platform["ontology_id"],
        "最近情况怎么样？",
        role_code="analyst",
    )
    assert result["requiresClarification"] is True
    assert result["plan"] is None
    assert result["suggestions"]


def test_inferred_sum_query_uses_a_scoped_metric_first(platform):
    result = plan_query(
        platform["path"],
        platform["ontology_id"],
        "合同总数",
        role_code="analyst",
    )
    assert result["plan"]["source"] == "metric"
    assert result["plan"]["metricCode"] == "ContractCount"


def test_filter_compilation_parameterises_literals_and_maps_business_names():
    sql, params = compile_filter_sql(
        'status == "active\' OR 1=1 --" and amount > 0',
        {"status": "credit_status", "amount": "amount"},
        dialect="sqlite",
    )
    assert "credit_status" in sql and "amount" in sql
    assert "active' OR 1=1" not in sql
    assert params == ["active' OR 1=1 --", 0]


def test_row_level_permission_filter_is_part_of_the_query(platform):
    with connect(platform["path"]) as conn:
        role_id = conn.execute("select id from permission_role where code = 'analyst'").fetchone()["id"]
        conn.execute(
            "update permission_policy set filter_expression = 'amount > 1000000000' where role_id = ?",
            (role_id,),
        )
    result = execute_query(
        platform["path"],
        platform["ontology_id"],
        "合同总数",
        role_code="analyst",
    )
    assert result["plan"]["permissionFilterExpression"] == "amount > 1000000000"
    assert "amount" in result["plan"]["sql"]
    assert result["rows"][0]["value"] == 0


def test_bookmark_stores_the_plan_and_can_be_run_again(platform):
    bookmark = create_bookmark(
        platform["path"],
        platform["ontology_id"],
        name="合同总数看板",
        question="合同总数",
        role_code="analyst",
        metric_code="ContractCount",
        chart_type="kpi",
        actor="analyst",
    )
    assert bookmark["chartSpec"]["type"] == "kpi"
    assert bookmark["queryPlan"]["sql"]
    assert list_bookmarks(platform["path"], platform["ontology_id"])[0]["name"] == "合同总数看板"
    result = run_bookmark(
        platform["path"],
        platform["ontology_id"],
        bookmark["id"],
        role_code="analyst",
    )
    assert result["rows"][0]["value"] == 3
    with connect(platform["path"]) as conn:
        audit = conn.execute(
            "select actor, action from audit_log where action = 'create_analytics_bookmark' order by id desc limit 1"
        ).fetchone()
    assert (audit["actor"], audit["action"]) == ("analyst", "create_analytics_bookmark")


def test_only_the_owner_or_an_administrator_deletes_a_bookmark(platform):
    bookmark = create_bookmark(
        platform["path"],
        platform["ontology_id"],
        name="个人看板",
        question="合同总数",
        role_code="analyst",
        metric_code="ContractCount",
        actor="alice",
    )
    with pytest.raises(AnalyticsError, match="创建者或管理员"):
        delete_bookmark(
            platform["path"],
            platform["ontology_id"],
            bookmark["id"],
            actor="bob",
        )
    assert delete_bookmark(
        platform["path"],
        platform["ontology_id"],
        bookmark["id"],
        actor="admin",
        is_admin=True,
    )["deleted"]


def test_duplicate_or_unsupported_chart_choices_are_refused(platform):
    first = create_bookmark(
        platform["path"],
        platform["ontology_id"],
        name="看板",
        question="合同总数",
        role_code="analyst",
        metric_code="ContractCount",
        actor="alice",
    )
    assert first["id"]
    with pytest.raises(AnalyticsError, match="名称已存在"):
        create_bookmark(
            platform["path"],
            platform["ontology_id"],
            name="看板",
            question="合同总数",
            role_code="analyst",
            metric_code="ContractCount",
            actor="alice",
        )
    with pytest.raises(AnalyticsError, match="图表类型"):
        create_bookmark(
            platform["path"],
            platform["ontology_id"],
            name="另一个看板",
            question="合同总数",
            role_code="analyst",
            metric_code="ContractCount",
            chart_type="radar",
            actor="alice",
        )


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


def test_http_plan_query_and_bookmark_flow(client):
    login = client.post("/auth/login", json={"username": "admin", "password": PASSWORD})
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['token']}"}
    ontology_id = client.ontology_id  # type: ignore[attr-defined]
    planned = client.post(
        f"/ontologies/{ontology_id}/analytics/plan",
        headers=headers,
        json={"question": "合同总数", "metricCode": "ContractCount"},
    )
    assert planned.status_code == 200, planned.text
    assert planned.json()["plan"]["metricCode"] == "ContractCount"
    executed = client.post(
        f"/ontologies/{ontology_id}/analytics/query",
        headers=headers,
        json={"question": "合同总数", "metricCode": "ContractCount", "chartType": "kpi"},
    )
    assert executed.status_code == 200, executed.text
    assert executed.json()["rows"][0]["value"] == 3
    saved = client.post(
        f"/ontologies/{ontology_id}/analytics/bookmarks",
        headers=headers,
        json={
            "name": "合同总数",
            "question": "合同总数",
            "metricCode": "ContractCount",
            "chartType": "kpi",
        },
    )
    assert saved.status_code == 201, saved.text
    bookmark_id = saved.json()["id"]
    listed = client.get(f"/ontologies/{ontology_id}/analytics/bookmarks", headers=headers)
    assert listed.json()["items"][0]["name"] == "合同总数"
    rerun = client.post(
        f"/ontologies/{ontology_id}/analytics/bookmarks/{bookmark_id}/run",
        headers=headers,
    )
    assert rerun.status_code == 200, rerun.text
    assert rerun.json()["rows"][0]["value"] == 3
    deleted = client.delete(
        f"/ontologies/{ontology_id}/analytics/bookmarks/{bookmark_id}",
        headers=headers,
    )
    assert deleted.status_code == 200, deleted.text
