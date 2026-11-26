"""Draft authoring preserves release governance, identity and source provenance."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from ontology_platform.access_policy import required_capability
from ontology_platform.auth import Principal
from ontology_platform.bootstrap import prepare_database
from ontology_platform.database import connect, initialize_platform_db
from ontology_platform.governance import bulk_review_semantic_mappings, derive_ontology_version, publish_ontology
from ontology_platform.metadata import register_data_source, scan_data_source
from ontology_platform.model_editor import (
    ModelEditError,
    auto_match_object_mappings,
    delete_model_element,
    model_catalog,
    save_model_element,
)
from ontology_platform.ontology import generate_ontology_draft
from ontology_platform.routers import metamodel_routes
from ontology_platform.semantic_kernel import available_rule_names, build_runtime


@pytest.fixture
def model(tmp_path: Path):
    source = tmp_path / "source.sqlite3"
    with sqlite3.connect(source) as conn:
        conn.executescript(
            "create table customer(id integer primary key, name text, extra text);"
            "create table orders(id integer primary key, customer_id integer);"
            "insert into customer values (1, 'Ada', 'gold');"
        )
    platform = tmp_path / "platform.sqlite3"
    initialize_platform_db(platform)
    with connect(platform) as conn:
        prepare_database(conn)
    data_source = register_data_source(platform, "CRM", "sqlite", str(source), domain="customers")
    scan_data_source(platform, data_source.id)
    draft = generate_ontology_draft(platform, data_source.id)
    ontology_id = draft["ontology"]["id"]
    table = next(item for item in model_catalog(platform, ontology_id)["tables"] if item["name"] == "customer")
    return platform, ontology_id, table, draft


def _object(model, code="vip"):
    platform, ontology_id, table, _ = model
    detail = save_model_element(
        platform, ontology_id, "objects", {"code": code, "name": "VIP", "sourceTableId": table["id"]}, actor="modeler"
    )
    return next(item for item in detail["objects"] if item["code"] == code)


def _attribute(model, owner):
    platform, ontology_id, table, _ = model
    values = {
        "code": "title",
        "name": "Title",
        "objectId": owner["id"],
        "dataType": "text",
        "sourceColumnId": next(item["id"] for item in table["columns"] if item["name"] == "name"),
    }
    result = save_model_element(platform, ontology_id, "attributes", values, actor="modeler")
    return values, next(item for item in result["attributes"] if item["objectId"] == owner["id"])


def test_same_name_mapping_creates_pending_review_rows_once(model):
    platform, ontology_id, table, _ = model
    owner = _object(model, "auto_mapped")
    name_column = next(item["id"] for item in table["columns"] if item["name"] == "name")
    extra_column = next(item["id"] for item in table["columns"] if item["name"] == "extra")
    with connect(platform) as conn:
        for code, column_id in (("name", name_column), ("extra", extra_column)):
            conn.execute(
                "insert into business_attribute (object_id, code, name, data_type, source_column_id) "
                "values (?, ?, ?, 'text', ?)",
                (owner["id"], code, code.title(), column_id),
            )

    first = auto_match_object_mappings(platform, ontology_id, "auto_mapped", actor="modeler")
    assert first["created"] == 2
    assert first["sourceTable"] == "customer"
    assert {item["attributeCode"] for item in first["matched"]} == {"name", "extra"}

    second = auto_match_object_mappings(platform, ontology_id, "auto_mapped", actor="modeler")
    assert second["created"] == 0

    with connect(platform) as conn:
        rows = conn.execute(
            "select target_ref, source_ref, status from semantic_mapping "
            "where ontology_id = ? and mapping_type = 'column_to_attribute' "
            "and target_ref like ? order by target_ref",
            (ontology_id, f"business_object:{owner['id']}.attribute:%"),
        ).fetchall()
        audit = conn.execute(
            "select actor, action from audit_log where action = 'auto_match_object_mappings' order by id desc limit 1"
        ).fetchone()
    assert len(rows) == 2
    assert {row["status"] for row in rows} == {"pending"}
    assert {row["source_ref"] for row in rows} == {
        "table:customer.column:name",
        "table:customer.column:extra",
    }
    assert (audit["actor"], audit["action"]) == ("modeler", "auto_match_object_mappings")


def test_complete_model_lifecycle_and_review_invalidation(model):
    platform, ontology_id, _, _ = model
    owner = _object(model)
    values, attribute = _attribute(model, owner)
    other = _object(model, "buyer")
    relation_values = {
        "code": "vip_buyer",
        "name": "Buyer",
        "sourceObjectId": owner["id"],
        "targetObjectId": other["id"],
        "cardinality": "many_to_one",
        "relationKind": "association",
    }
    detail = save_model_element(platform, ontology_id, "relations", relation_values, actor="modeler")
    relation = next(item for item in detail["relations"] if item["code"] == "vip_buyer")
    bulk_review_semantic_mappings(platform, ontology_id, "confirmed", "reviewer")
    values["name"] = "Customer title"
    save_model_element(platform, ontology_id, "attributes", values, element_id=attribute["id"], actor="editor")
    with connect(platform) as conn:
        mapping = conn.execute(
            "select * from semantic_mapping where target_ref = ?",
            (f"business_object:{owner['id']}.attribute:{attribute['id']}",),
        ).fetchone()
        assert mapping["status"] == "pending"
        assert mapping["reviewer"] == ""
        assert mapping["reviewed_at"] is None
        audit = conn.execute("select * from audit_log where actor = 'editor'").fetchone()
        assert json.loads(audit["detail"])["before"]["name"] == "Title"
    relation_values["name"] = "Purchaser"
    save_model_element(platform, ontology_id, "relations", relation_values, element_id=relation["id"], actor="editor")
    delete_model_element(platform, ontology_id, "relations", relation["id"], actor="editor")
    delete_model_element(platform, ontology_id, "attributes", attribute["id"], actor="editor")
    detail = delete_model_element(platform, ontology_id, "objects", owner["id"], actor="editor")
    assert all(item["id"] != owner["id"] for item in detail["objects"])
    # Authoring never writes the registered source.
    with sqlite3.connect(Path(platform).parent / "source.sqlite3") as conn:
        assert conn.execute("select * from customer").fetchall() == [(1, "Ada", "gold")]


@pytest.mark.parametrize("status", ["published", "reviewing", "deprecated"])
def test_only_drafts_are_editable(model, status):
    platform, ontology_id, table, _ = model
    owner = _object(model)
    with connect(platform) as conn:
        conn.execute("update ontology set status = ? where id = ?", (status, ontology_id))
    with pytest.raises(ModelEditError, match="草案"):
        save_model_element(
            platform,
            ontology_id,
            "objects",
            {"code": "vip", "name": "changed", "sourceTableId": table["id"]},
            element_id=owner["id"],
            actor="editor",
        )
    with pytest.raises(ModelEditError, match="草案"):
        delete_model_element(platform, ontology_id, "objects", owner["id"], actor="editor")


def test_pending_manual_mapping_cannot_be_force_published(model):
    platform, ontology_id, _, _ = model
    bulk_review_semantic_mappings(platform, ontology_id, "confirmed", "reviewer")
    _object(model)
    with pytest.raises(ValueError, match="待审核"):
        publish_ontology(platform, ontology_id, "publisher", force=True)


def test_references_must_belong_to_the_same_ontology_and_source_table(model):
    platform, ontology_id, table, _ = model
    owner = _object(model)
    with connect(platform) as conn:
        conn.execute("insert into ontology(name, domain, version, status) values ('Other', 'x', '1', 'draft')")
        other_id = conn.execute("select id from ontology where name = 'Other'").fetchone()["id"]
    values = {
        "code": "title",
        "name": "Title",
        "objectId": owner["id"],
        "sourceColumnId": table["columns"][0]["id"],
        "dataType": "text",
    }
    with pytest.raises(ModelEditError, match="不存在"):
        save_model_element(platform, other_id, "attributes", values, actor="editor")
    wrong_table = next(item for item in model_catalog(platform, ontology_id)["tables"] if item["name"] == "orders")
    values["sourceColumnId"] = wrong_table["columns"][0]["id"]
    with pytest.raises(ModelEditError, match="绑定不合法"):
        save_model_element(platform, ontology_id, "attributes", values, actor="editor")
    with connect(platform) as conn:
        assert not conn.execute("select id from business_attribute where object_id = ?", (owner["id"],)).fetchall()


@pytest.mark.parametrize("reference", ["title", "name"])
def test_deletes_refuse_structural_and_semantic_dependencies(model, reference):
    platform, ontology_id, _, _ = model
    owner = _object(model)
    _, attribute = _attribute(model, owner)
    with pytest.raises(ModelEditError, match="business_attribute"):
        delete_model_element(platform, ontology_id, "objects", owner["id"], actor="editor")
    with connect(platform) as conn:
        conn.execute(
            "insert into business_rule(ontology_id, code, name, rule_type, scope_object_code, expression, "
            "severity, natural_language) values (?, 'title_check', 'Check', 'validation', 'vip', "
            "?, 'blocking', 'Check title')",
            (ontology_id, f"{reference} != None"),
        )
    with pytest.raises(ModelEditError, match="business_rule"):
        delete_model_element(platform, ontology_id, "attributes", attribute["id"], actor="editor")


def test_duplicate_code_and_identity_changes_do_not_mutate_the_draft(model):
    platform, ontology_id, table, _ = model
    owner = _object(model)
    with pytest.raises(ModelEditError, match="已存在"):
        _object(model)
    with pytest.raises(ModelEditError, match="标识不可修改"):
        save_model_element(
            platform,
            ontology_id,
            "objects",
            {"code": "renamed", "name": "New", "sourceTableId": table["id"]},
            element_id=owner["id"],
            actor="editor",
        )
    with connect(platform) as conn:
        assert conn.execute("select code from business_object where id = ?", (owner["id"],)).fetchone()["code"] == "vip"


def test_binding_changes_with_attributes_are_rejected(model):
    platform, ontology_id, _, _ = model
    owner = _object(model)
    _attribute(model, owner)
    other = next(item for item in model_catalog(platform, ontology_id)["tables"] if item["name"] == "orders")
    with pytest.raises(ModelEditError, match="依赖"):
        save_model_element(
            platform,
            ontology_id,
            "objects",
            {"code": "vip", "name": "VIP", "sourceTableId": other["id"]},
            element_id=owner["id"],
            actor="editor",
        )


def test_authored_attribute_alias_is_available_to_rules_and_tracks_binding_changes(model):
    platform, ontology_id, table, _ = model
    owner = _object(model)
    values, attribute = _attribute(model, owner)
    assert "title" in available_rule_names(platform, ontology_id, "vip")
    with connect(platform) as conn:
        assert build_runtime(conn, ontology_id, "vip", "1").context["title"] == "Ada"
    values["sourceColumnId"] = next(item["id"] for item in table["columns"] if item["name"] == "extra")
    save_model_element(platform, ontology_id, "attributes", values, element_id=attribute["id"], actor="editor")
    with connect(platform) as conn:
        assert build_runtime(conn, ontology_id, "vip", "1").context["title"] == "gold"
    values["code"] = "id"
    with pytest.raises(ModelEditError, match="冲突"):
        save_model_element(platform, ontology_id, "attributes", values, actor="editor")


@pytest.mark.parametrize("prefix", ["", "/v1", "/api"])
def test_every_model_write_requires_authoring_capability(prefix):
    for kind in ("objects", "attributes", "relations"):
        for method, suffix in (("POST", ""), ("PUT", "/1"), ("DELETE", "/1")):
            assert required_capability(method, f"{prefix}/ontologies/1/{kind}{suffix}") == "platform:write"
    assert required_capability("GET", f"{prefix}/ontologies/1/model-catalog") == "platform:read"


def test_failed_save_rolls_back_mapping_audit_and_declaration(model, monkeypatch):
    import ontology_platform.model_editor as editing

    platform, _, _, original = model

    def failed_summary(*args):
        raise RuntimeError("response serialization failed")

    monkeypatch.setattr(editing, "summarize_ontology", failed_summary)
    with pytest.raises(RuntimeError):
        _object(model)
    with connect(platform) as conn:
        assert not conn.execute("select id from business_object where code = 'vip'").fetchone()
        assert not conn.execute("select id from audit_log where action = 'save_model_element'").fetchone()
        # Only the generated model's mappings remain.
        assert conn.execute("select count(*) as n from semantic_mapping").fetchone()["n"] == len(original["mappings"])


def test_an_edit_during_release_assessment_is_rechecked_before_publication(model, monkeypatch):
    import ontology_platform.governance as governance

    platform, ontology_id, _, _ = model
    bulk_review_semantic_mappings(platform, ontology_id, "confirmed", "reviewer")

    def assess(*args):
        _object(model)
        return {"gates": []}

    monkeypatch.setattr(governance, "_assess_release_gates", assess)
    with pytest.raises(ValueError, match="发布前复核"):
        publish_ontology(platform, ontology_id, "publisher", force=True)
    with connect(platform) as conn:
        assert conn.execute("select status from ontology where id = ?", (ontology_id,)).fetchone()["status"] == "draft"


def test_deriving_a_draft_preserves_authored_relation_and_attribute_semantics(model):
    platform, ontology_id, _, _ = model
    owner = _object(model)
    parent = _object(model, "buyer")
    _attribute(model, owner)
    result = save_model_element(
        platform,
        ontology_id,
        "relations",
        {
            "code": "vip_buyers",
            "name": "Buyers",
            "sourceObjectId": owner["id"],
            "targetObjectId": parent["id"],
            "cardinality": "one_to_many",
            "relationKind": "composition",
            "optional": False,
        },
        actor="author",
    )
    relation = next(item for item in result["relations"] if item["code"] == "vip_buyers")
    # Existing expression/resolver authoring paths write these columns on the same model.
    with connect(platform) as conn:
        conn.execute(
            "update business_object set parent_object_code = 'buyer', resolver_spec = ? where id = ?",
            (
                json.dumps(
                    {
                        "kind": "discriminated",
                        "table": "customer",
                        "primaryKey": "id",
                        "discriminatorColumn": "extra",
                        "discriminatorValue": "gold",
                    }
                ),
                owner["id"],
            ),
        )
        conn.execute(
            "insert into business_attribute(object_id, code, name, data_type, derived_expression, unit) "
            "values (?, 'derived_size', 'Size', 'number', 'len(title)', 'gram')",
            (owner["id"],),
        )
        conn.execute("update ontology set status = 'published' where id = ?", (ontology_id,))
    derived = derive_ontology_version(platform, ontology_id, "0.2.0", "publisher")
    new_id = derived["id"]
    with connect(platform) as conn:
        new_object = conn.execute(
            "select * from business_object where ontology_id = ? and code = 'vip'", (new_id,)
        ).fetchone()
        assert new_object["parent_object_code"] == "buyer"
        assert json.loads(new_object["resolver_spec"])["kind"] == "discriminated"
        new_attribute = conn.execute(
            "select * from business_attribute where object_id = ? and code = 'derived_size'", (new_object["id"],)
        ).fetchone()
        assert new_attribute["derived_expression"] == "len(title)"
        assert new_attribute["unit"] == "gram"
        new_relation = conn.execute(
            "select * from business_relation where ontology_id = ? and code = ?", (new_id, relation["code"])
        ).fetchone()
        assert (new_relation["cardinality"], new_relation["relation_kind"], bool(new_relation["optional"])) == (
            "one_to_many",
            "composition",
            False,
        )


def test_http_validation_actor_and_error_status(model, monkeypatch):
    platform, ontology_id, table, _ = model
    monkeypatch.setattr(metamodel_routes, "platform_db", lambda: platform)
    app = FastAPI()
    app.include_router(metamodel_routes.router)
    app.dependency_overrides[metamodel_routes.current_principal] = lambda: Principal(
        user_id=1, username="author", display_name="Author", role_code="ontology_engineer"
    )
    with TestClient(app) as client:
        path = f"/ontologies/{ontology_id}/objects"
        values = {"code": "manual", "name": "Manual", "sourceTableId": table["id"]}
        response = client.post(path, json={**values, "actor": "admin"})
        assert response.status_code == 422
        response = client.post(path, json=values)
        assert response.status_code == 200, response.text
        created = next(item for item in response.json()["objects"] if item["code"] == "manual")
        assert client.post(path, json=values).status_code == 409
        assert client.delete(f"{path}/{created['id']}").status_code == 200
        assert client.delete(f"{path}/{created['id']}").status_code == 404
    with connect(platform) as conn:
        assert (
            conn.execute("select actor from audit_log where action = 'save_model_element'").fetchone()["actor"]
            == "author"
        )
