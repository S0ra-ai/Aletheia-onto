"""Metric definitions: one agreed formula, and the governance around it."""

from __future__ import annotations

import importlib
import json

import pytest
from fastapi.testclient import TestClient
from ontology_platform.bootstrap import prepare_database
from ontology_platform.codegen import generate_typescript
from ontology_platform.database import connect, initialize_platform_db
from ontology_platform.governance import derive_ontology_version
from ontology_platform.metric_definitions import (
    MetricError,
    certify_metric,
    create_metric,
    delete_metric,
    deprecate_metric,
    list_metrics,
    restore_metric,
    update_metric,
)
from ontology_platform.ontology_bundle import export_ontology_bundle, import_ontology_bundle

PASSWORD = "metric-test-password"


@pytest.fixture
def platform(tmp_path):
    path = tmp_path / "platform.sqlite3"
    initialize_platform_db(path)
    with connect(path) as conn:
        prepare_database(conn)
        conn.execute(
            "insert into data_source (name, domain, source_type, connection_uri)"
            " values ('合同库', '销售', 'sqlite', '/tmp/does-not-exist.sqlite3')"
        )
        source_id = conn.execute("select id from data_source where name = '合同库'").fetchone()["id"]
        conn.execute(
            "insert into source_table (data_source_id, table_name, row_count, primary_key)"
            " values (?, 'contract', 3, 'id')",
            (source_id,),
        )
        table_id = conn.execute("select id from source_table where table_name = 'contract'").fetchone()["id"]
        for ordinal, column, data_type, nullable, primary in (
            (0, "id", "text", 0, 1),
            (1, "amount", "number", 0, 0),
            (2, "status", "text", 0, 0),
            (3, "signed_at", "date", 1, 0),
        ):
            conn.execute(
                "insert into source_column"
                " (source_table_id, column_name, data_type, nullable, ordinal, is_primary_key)"
                " values (?, ?, ?, ?, ?, ?)",
                (table_id, column, data_type, nullable, ordinal, primary),
            )
        conn.execute(
            "insert into ontology (name, domain, version, status) values ('销售合同', '销售', '1.0.0', 'draft')"
        )
        ontology_id = conn.execute("select id from ontology where name = '销售合同'").fetchone()["id"]
        conn.execute(
            "insert into business_object (ontology_id, code, name, source_table_id) values (?, 'contract', '合同', ?)",
            (ontology_id, table_id),
        )
        object_id = conn.execute("select id from business_object where code = 'contract'").fetchone()["id"]
        for code, name, data_type, source_column in (
            ("id", "编号", "text", "id"),
            ("amount", "金额", "number", "amount"),
            ("status", "状态", "text", "status"),
            ("signedAt", "签订日期", "date", "signed_at"),
        ):
            column_id = conn.execute("select id from source_column where column_name = ?", (source_column,)).fetchone()[
                "id"
            ]
            conn.execute(
                """
                insert into business_attribute
                (object_id, code, name, data_type, required, source_column_id, unit)
                values (?, ?, ?, ?, 0, ?, ?)
                """,
                (object_id, code, name, data_type, column_id, "元" if code == "amount" else ""),
            )
        conn.commit()
    return {"path": path, "ontology_id": int(ontology_id), "object_id": int(object_id)}


def test_metric_is_validated_listed_and_audited(platform):
    path, ontology_id = platform["path"], platform["ontology_id"]
    created = create_metric(
        path,
        ontology_id,
        code="ActiveContractAmount",
        name="有效合同金额",
        object_code="contract",
        aggregation="sum",
        measure_attribute_code="amount",
        dimensions=["status"],
        filter_expression="status == 'active'",
        description="已生效合同的金额合计",
        actor="alice",
    )
    assert created["status"] == "draft"
    assert created["formula"] == "SUM(contract.amount) BY contract.status WHERE status == 'active'"
    listed = list_metrics(path, ontology_id)
    assert [item["code"] for item in listed["items"]] == ["ActiveContractAmount"]
    assert listed["objects"][0]["attributes"][0]["code"] == "amount"
    with connect(path) as conn:
        audit = conn.execute(
            "select actor, detail from audit_log where action = 'create_metric' order by id desc limit 1"
        ).fetchone()
    assert audit["actor"] == "alice"
    assert json.loads(audit["detail"])["aggregation"] == "sum"


@pytest.mark.parametrize(
    "kwargs,message",
    [
        ({"code": "bad code"}, "指标编码"),
        ({"name": ""}, "指标名称不能为空"),
        ({"object_code": "missing"}, "业务对象不存在"),
        ({"aggregation": "median"}, "聚合方式不受支持"),
        ({"measure_attribute_code": "missing"}, "度量属性不存在"),
        ({"measure_attribute_code": "status"}, "数值类型"),
        ({"dimensions": ["missing"]}, "维度必须是当前对象"),
        ({"dimensions": ["status", "status"]}, "维度重复"),
        ({"filter_expression": "unknown > 1"}, "不存在的属性"),
        ({"filter_expression": "amount >"}, "不可执行"),
    ],
)
def test_invalid_metric_definitions_are_refused(platform, kwargs, message):
    values = {
        "code": "ContractAmount",
        "name": "合同金额",
        "object_code": "contract",
        "aggregation": "sum",
        "measure_attribute_code": "amount",
    }
    values.update(kwargs)
    with pytest.raises(MetricError, match=message):
        create_metric(platform["path"], platform["ontology_id"], **values)


def test_certification_survives_publication_but_editing_resets_it(platform):
    path, ontology_id = platform["path"], platform["ontology_id"]
    metric = create_metric(
        path,
        ontology_id,
        code="ContractCount",
        name="合同数",
        object_code="contract",
        aggregation="count",
    )
    certified = certify_metric(path, ontology_id, metric["id"], note="财务口径已确认", actor="reviewer")
    assert certified["status"] == "certified"
    assert certified["certifiedBy"] == "reviewer"
    assert certified["certificationNote"] == "财务口径已确认"
    with connect(path) as conn:
        conn.execute("update ontology set status = 'published' where id = ?", (ontology_id,))
    # Certification is a governance decision, not a model edit, so publication does not block it.
    deprecated = deprecate_metric(path, ontology_id, metric["id"], note="口径下线", actor="reviewer")
    assert deprecated["status"] == "deprecated"
    restored = restore_metric(path, ontology_id, metric["id"], note="重新启用", actor="reviewer")
    assert restored["status"] == "draft"
    with pytest.raises(MetricError, match="不可修改"):
        update_metric(
            path,
            ontology_id,
            metric["id"],
            name="合同数量",
            object_code="contract",
            aggregation="count",
        )
    with connect(path) as conn:
        conn.execute("update ontology set status = 'draft' where id = ?", (ontology_id,))
    updated = update_metric(
        path,
        ontology_id,
        metric["id"],
        name="有效合同数",
        object_code="contract",
        aggregation="count",
        filter_expression="status == 'active'",
        actor="alice",
    )
    assert updated["name"] == "有效合同数"
    assert updated["status"] == "draft"


def test_certified_metric_edit_resets_certification(platform):
    path, ontology_id = platform["path"], platform["ontology_id"]
    metric = create_metric(
        path,
        ontology_id,
        code="ContractAmount",
        name="合同金额",
        object_code="contract",
        aggregation="sum",
        measure_attribute_code="amount",
    )
    certify_metric(path, ontology_id, metric["id"], note="已复核", actor="reviewer")
    updated = update_metric(
        path,
        ontology_id,
        metric["id"],
        name="有效合同金额",
        object_code="contract",
        aggregation="sum",
        measure_attribute_code="amount",
        filter_expression="status == 'active'",
        actor="alice",
    )
    assert updated["status"] == "draft"
    assert updated["certifiedBy"] == ""
    assert updated["certificationNote"] == ""
    with connect(path) as conn:
        detail = json.loads(
            conn.execute(
                "select detail from audit_log where action = 'update_metric' order by id desc limit 1"
            ).fetchone()["detail"]
        )
    assert detail["certificationReset"] is True


def test_deprecated_metric_cannot_be_edited_or_deleted(platform):
    path, ontology_id = platform["path"], platform["ontology_id"]
    metric = create_metric(
        path,
        ontology_id,
        code="ContractCount",
        name="合同数",
        object_code="contract",
        aggregation="count",
    )
    deprecate_metric(path, ontology_id, metric["id"], actor="reviewer")
    with pytest.raises(MetricError, match="不能直接编辑"):
        update_metric(
            path,
            ontology_id,
            metric["id"],
            name="合同数",
            object_code="contract",
            aggregation="count",
        )
    with pytest.raises(MetricError, match="只有草案指标"):
        delete_metric(path, ontology_id, metric["id"])


def test_published_formula_is_frozen_but_derivation_copies_it_as_draft(platform):
    path, ontology_id = platform["path"], platform["ontology_id"]
    metric = create_metric(
        path,
        ontology_id,
        code="ContractAmount",
        name="合同金额",
        object_code="contract",
        aggregation="sum",
        measure_attribute_code="amount",
    )
    certify_metric(path, ontology_id, metric["id"], note="原版本已复核", actor="reviewer")
    with connect(path) as conn:
        conn.execute("update ontology set status = 'published' where id = ?", (ontology_id,))
    with pytest.raises(MetricError, match="不可修改"):
        create_metric(
            path,
            ontology_id,
            code="NewMetric",
            name="新指标",
            object_code="contract",
            aggregation="count",
        )
    derived = derive_ontology_version(path, ontology_id, "2.0.0", "architect")
    assert derived["copiedCounts"]["metrics"] == 1
    copied = list_metrics(path, derived["id"])["items"][0]
    assert copied["code"] == "ContractAmount"
    assert copied["status"] == "draft"
    assert copied["certifiedBy"] == ""


def test_bundle_round_trip_carries_metric_definitions_and_resets_certification(platform):
    path, ontology_id = platform["path"], platform["ontology_id"]
    metric = create_metric(
        path,
        ontology_id,
        code="ContractAmount",
        name="合同金额",
        object_code="contract",
        aggregation="sum",
        measure_attribute_code="amount",
        dimensions=["status"],
        filter_expression="amount > 0",
    )
    certify_metric(path, ontology_id, metric["id"], note="已复核", actor="reviewer")
    with connect(path) as conn:
        conn.execute("update ontology set status = 'published' where id = ?", (ontology_id,))
        source_id = int(conn.execute("select id from data_source").fetchone()["id"])
    bundle = export_ontology_bundle(path, ontology_id)
    assert bundle["metrics"][0]["code"] == "ContractAmount"
    assert bundle["counts"]["metrics"] == 1
    source_key = bundle["sources"][0]["key"]
    imported = import_ontology_bundle(
        path,
        bundle,
        version="imported-1",
        source_bindings={source_key: source_id},
        actor="alice",
    )
    assert imported["counts"]["metrics"] == 1
    copied = list_metrics(path, imported["ontologyId"])["items"][0]
    assert copied["formula"] == "SUM(contract.amount) BY contract.status WHERE amount > 0"
    assert copied["status"] == "draft"


def test_typescript_exposes_metric_codes_and_definitions(platform):
    path, ontology_id = platform["path"], platform["ontology_id"]
    create_metric(
        path,
        ontology_id,
        code="ContractAmount",
        name="合同金额",
        object_code="contract",
        aggregation="sum",
        measure_attribute_code="amount",
    )
    with connect(path) as conn:
        conn.execute("update ontology set status = 'published' where id = ?", (ontology_id,))
    source = generate_typescript(path, ontology_id)
    assert 'export type MetricCode = "ContractAmount";' in source
    assert "export interface MetricDefinition" in source
    assert 'formula: "SUM(contract.amount)"' in source


@pytest.fixture
def client(platform, monkeypatch):
    import ontology_platform.api as api
    import ontology_platform.database as database

    monkeypatch.delenv("ONTOLOGY_AUTH_DISABLED", raising=False)
    monkeypatch.setenv("ONTOLOGY_ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ONTOLOGY_ADMIN_PASSWORD", PASSWORD)
    monkeypatch.setattr(database, "_platform_adapter", None)
    monkeypatch.setattr(database, "DEFAULT_PLATFORM_DB", platform["path"])
    api = importlib.reload(api)
    monkeypatch.setattr(api, "DEFAULT_PLATFORM_DB", platform["path"])
    with TestClient(api.app) as result:
        result.ontology_id = platform["ontology_id"]  # type: ignore[attr-defined]
        yield result
    database._platform_adapter = None


def test_metric_api_creates_lists_and_certifies(client):
    login = client.post("/auth/login", json={"username": "admin", "password": PASSWORD})
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['token']}"}
    ontology_id = client.ontology_id  # type: ignore[attr-defined]
    created = client.post(
        f"/ontologies/{ontology_id}/metrics",
        headers=headers,
        json={
            "code": "ActiveContractAmount",
            "name": "有效合同金额",
            "objectCode": "contract",
            "aggregation": "sum",
            "measureAttributeCode": "amount",
            "dimensions": ["status"],
            "filterExpression": "status == 'active'",
        },
    )
    assert created.status_code == 201, created.text
    metric = created.json()
    assert metric["formula"] == "SUM(contract.amount) BY contract.status WHERE status == 'active'"
    listed = client.get(f"/ontologies/{ontology_id}/metrics", headers=headers)
    assert listed.status_code == 200
    assert listed.json()["items"][0]["code"] == "ActiveContractAmount"
    certified = client.post(
        f"/ontologies/{ontology_id}/metrics/{metric['id']}/certify",
        headers=headers,
        json={"note": "口径确认"},
    )
    assert certified.status_code == 200, certified.text
    assert certified.json()["status"] == "certified"
