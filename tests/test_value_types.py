"""Reusable semantic value types: declarations that attributes can actually rely on."""

from __future__ import annotations

import importlib

import pytest
from fastapi.testclient import TestClient
from ontology_platform.bootstrap import prepare_database
from ontology_platform.codegen import generate_typescript
from ontology_platform.database import connect, initialize_platform_db
from ontology_platform.governance import derive_ontology_version
from ontology_platform.model_editor import ModelEditError, save_model_element
from ontology_platform.ontology_bundle import export_ontology_bundle, import_ontology_bundle
from ontology_platform.value_types import (
    ValueTypeError,
    create_value_type,
    delete_value_type,
    list_value_types,
    update_value_type,
)

PASSWORD = "value-type-test-password"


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
        conn.execute(
            "insert into source_column (source_table_id, column_name, data_type, nullable, ordinal, is_primary_key)"
            " values (?, 'id', 'text', 0, 0, 1)",
            (table_id,),
        )
        conn.execute(
            "insert into source_column (source_table_id, column_name, data_type, nullable, ordinal)"
            " values (?, 'status', 'text', 0, 1)",
            (table_id,),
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
        status_column = conn.execute("select id from source_column where column_name = 'status'").fetchone()["id"]
        conn.commit()
    return {
        "path": path,
        "ontology_id": int(ontology_id),
        "object_id": int(object_id),
        "column_id": int(status_column),
    }


def test_enum_value_type_is_validated_listed_and_audited(platform):
    path, ontology_id = platform["path"], platform["ontology_id"]
    created = create_value_type(
        path,
        ontology_id,
        code="ContractStatus",
        name="合同状态",
        base_type="string",
        enum_values=["draft", "active", "closed"],
        description="合同生命周期",
        example_value="active",
        actor="admin",
    )
    assert created["enumValues"] == ["draft", "active", "closed"]
    assert created["usageCount"] == 0
    assert list_value_types(path, ontology_id)["items"][0]["code"] == "ContractStatus"
    with connect(path) as conn:
        audit = conn.execute(
            "select actor from audit_log where action = 'create_value_type' order by id desc limit 1"
        ).fetchone()
    assert audit["actor"] == "admin"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"code": "bad code", "name": "x", "base_type": "string"},
        {"code": "A", "name": "", "base_type": "string"},
        {"code": "A", "name": "x", "base_type": "json"},
        {"code": "A", "name": "x", "base_type": "string", "enum_values": ["a", 1]},
        {"code": "A", "name": "x", "base_type": "number", "enum_values": ["1", "2"]},
        {"code": "A", "name": "x", "base_type": "string", "pattern": "(["},
        {"code": "A", "name": "x", "base_type": "string", "min_value": 1},
        {"code": "A", "name": "x", "base_type": "number", "min_value": 5, "max_value": 1},
        {"code": "A", "name": "x", "base_type": "string", "min_length": 5, "max_length": 2},
        {"code": "A", "name": "x", "base_type": "string", "status": "gone"},
    ],
)
def test_invalid_value_type_definitions_are_refused(platform, kwargs):
    with pytest.raises(ValueTypeError):
        create_value_type(platform["path"], platform["ontology_id"], **kwargs)


def test_duplicate_code_and_archive_in_use_are_refused(platform):
    path, ontology_id = platform["path"], platform["ontology_id"]
    value_type = create_value_type(
        path, ontology_id, code="ContractStatus", name="合同状态", base_type="string", enum_values=["a"]
    )
    with pytest.raises(ValueTypeError, match="已存在"):
        create_value_type(path, ontology_id, code="ContractStatus", name="重复", base_type="string")
    save_model_element(
        path,
        ontology_id,
        "attributes",
        {
            "code": "status",
            "name": "状态",
            "objectId": platform["object_id"],
            "sourceColumnId": platform["column_id"],
            "dataType": "text",
            "valueTypeCode": value_type["code"],
        },
        actor="admin",
    )
    with pytest.raises(ValueTypeError, match="不能停用"):
        update_value_type(
            path,
            ontology_id,
            value_type["id"],
            name="合同状态",
            base_type="string",
            enum_values=["a"],
            status="archived",
        )
    with pytest.raises(ValueTypeError, match="不能删除"):
        delete_value_type(path, ontology_id, value_type["id"])


def test_attribute_binding_requires_a_compatible_storage_type(platform):
    path, ontology_id = platform["path"], platform["ontology_id"]
    create_value_type(path, ontology_id, code="ContractStatus", name="合同状态", base_type="string", enum_values=["a"])
    with pytest.raises(ModelEditError, match="不兼容"):
        save_model_element(
            path,
            ontology_id,
            "attributes",
            {
                "code": "status",
                "name": "状态",
                "objectId": platform["object_id"],
                "sourceColumnId": platform["column_id"],
                "dataType": "integer",
                "valueTypeCode": "ContractStatus",
            },
            actor="admin",
        )
    detail = save_model_element(
        path,
        ontology_id,
        "attributes",
        {
            "code": "status",
            "name": "状态",
            "objectId": platform["object_id"],
            "sourceColumnId": platform["column_id"],
            "dataType": "text",
            "valueTypeCode": "ContractStatus",
        },
        actor="admin",
    )
    attribute = next(item for item in detail["attributes"] if item["code"] == "status")
    assert attribute["valueTypeCode"] == "ContractStatus"
    assert list_value_types(path, ontology_id)["items"][0]["usageCount"] == 1


def test_published_model_is_frozen_and_derivation_copies_value_types(platform):
    path, ontology_id = platform["path"], platform["ontology_id"]
    create_value_type(
        path,
        ontology_id,
        code="ContractStatus",
        name="合同状态",
        base_type="string",
        enum_values=["draft", "active"],
    )
    save_model_element(
        path,
        ontology_id,
        "attributes",
        {
            "code": "status",
            "name": "状态",
            "objectId": platform["object_id"],
            "sourceColumnId": platform["column_id"],
            "dataType": "text",
            "valueTypeCode": "ContractStatus",
        },
        actor="admin",
    )
    with connect(path) as conn:
        conn.execute("update ontology set status = 'published' where id = ?", (ontology_id,))
    with pytest.raises(ValueTypeError, match="不可修改"):
        create_value_type(path, ontology_id, code="Another", name="另一个", base_type="string")

    derived = derive_ontology_version(path, ontology_id, "2.0.0", "admin")
    assert derived["copiedCounts"]["valueTypes"] == 1
    derived_id = derived["id"]
    items = list_value_types(path, derived_id)["items"]
    assert [item["code"] for item in items] == ["ContractStatus"]
    with connect(path) as conn:
        attribute = conn.execute(
            """
            select ba.value_type_code from business_attribute ba
            join business_object bo on bo.id = ba.object_id
            where bo.ontology_id = ? and ba.code = 'status'
            """,
            (derived_id,),
        ).fetchone()
    assert attribute["value_type_code"] == "ContractStatus"


def test_bundle_round_trip_carries_value_types_and_attribute_bindings(platform):
    path, ontology_id = platform["path"], platform["ontology_id"]
    create_value_type(
        path, ontology_id, code="ContractStatus", name="合同状态", base_type="string", enum_values=["a", "b"]
    )
    save_model_element(
        path,
        ontology_id,
        "attributes",
        {
            "code": "status",
            "name": "状态",
            "objectId": platform["object_id"],
            "sourceColumnId": platform["column_id"],
            "dataType": "text",
            "valueTypeCode": "ContractStatus",
        },
        actor="admin",
    )
    with connect(path) as conn:
        conn.execute("update ontology set status = 'published' where id = ?", (ontology_id,))
        source_id = int(conn.execute("select id from data_source").fetchone()["id"])
    bundle = export_ontology_bundle(path, ontology_id)
    assert bundle["valueTypes"][0]["code"] == "ContractStatus"
    assert bundle["attributes"][0]["valueTypeCode"] == "ContractStatus"
    source_key = bundle["sources"][0]["key"]
    imported = import_ontology_bundle(
        path,
        bundle,
        version="imported-1",
        source_bindings={source_key: source_id},
        actor="admin",
    )
    assert imported["counts"]["valueTypes"] == 1
    items = list_value_types(path, imported["ontologyId"])["items"]
    assert items[0]["enumValues"] == ["a", "b"]
    with connect(path) as conn:
        attribute = conn.execute(
            "select value_type_code from business_attribute where object_id = ("
            "select id from business_object where ontology_id = ? and code = 'contract')",
            (imported["ontologyId"],),
        ).fetchone()
    assert attribute["value_type_code"] == "ContractStatus"


def test_typescript_generation_uses_an_enum_value_type_as_a_literal_union(platform):
    path, ontology_id = platform["path"], platform["ontology_id"]
    create_value_type(
        path,
        ontology_id,
        code="ContractStatus",
        name="合同状态",
        base_type="string",
        enum_values=["draft", "active"],
    )
    save_model_element(
        path,
        ontology_id,
        "attributes",
        {
            "code": "status",
            "name": "状态",
            "objectId": platform["object_id"],
            "sourceColumnId": platform["column_id"],
            "dataType": "text",
            "required": True,
            "valueTypeCode": "ContractStatus",
        },
        actor="admin",
    )
    with connect(path) as conn:
        conn.execute("update ontology set status = 'published' where id = ?", (ontology_id,))
    source = generate_typescript(path, ontology_id)
    assert 'export type ContractStatus = "draft" | "active";' in source
    assert "readonly status: ContractStatus;" not in source
    assert "status: ContractStatus;" in source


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


def test_value_type_api_requires_write_and_reports_compatibility_errors(client):
    login = client.post("/auth/login", json={"username": "admin", "password": PASSWORD})
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['token']}"}
    ontology_id = client.ontology_id  # type: ignore[attr-defined]
    created = client.post(
        f"/ontologies/{ontology_id}/value-types",
        headers=headers,
        json={
            "code": "ContractStatus",
            "name": "合同状态",
            "baseType": "string",
            "enumValues": ["draft", "active"],
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["enumValues"] == ["draft", "active"]
    listed = client.get(f"/ontologies/{ontology_id}/value-types", headers=headers)
    assert [item["code"] for item in listed.json()["items"]] == ["ContractStatus"]
    invalid = client.post(
        f"/ontologies/{ontology_id}/value-types",
        headers=headers,
        json={"code": "A", "name": "整数", "baseType": "integer", "enumValues": ["1"]},
    )
    assert invalid.status_code == 400
    assert invalid.json()["code"] == "value_type_enum_base_invalid"
