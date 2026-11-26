"""A release reviewer sees declaration changes, not regenerated storage IDs."""

from __future__ import annotations

import importlib
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from ontology_platform.aggregation import AggregateSpec, define_aggregate
from ontology_platform.auth import create_user
from ontology_platform.axioms import AxiomSpec, declare_axiom
from ontology_platform.bootstrap import prepare_database
from ontology_platform.database import connect, initialize_platform_db
from ontology_platform.entity_resolution import CrossSourceLink, MatchKey, declare_cross_source_link
from ontology_platform.events import EventType, declare_event_type, record_event
from ontology_platform.governance import bulk_review_semantic_mappings, derive_ontology_version, publish_ontology
from ontology_platform.knowledge_documents import ingest_document, review_knowledge_entry
from ontology_platform.metadata import register_data_source, scan_data_source
from ontology_platform.model_comparison import compare_ontology_versions
from ontology_platform.ontology import generate_ontology_draft
from ontology_platform.value_mapping import register_value_mapping
from ontology_platform.workflow_permission import (
    create_role,
    create_workflow,
    enter_workflow,
    transition_instance,
    upsert_permission_policy,
)


@pytest.fixture
def pair(tmp_path):
    source = tmp_path / "source.sqlite3"
    with sqlite3.connect(source) as conn:
        conn.executescript(
            "create table customers(id integer primary key, name text);"
            "create table orders(id integer primary key, customer_id integer references customers(id), "
            "amount numeric not null, status text);"
            "insert into customers values(1, 'Ada');"
            "insert into orders values(1, 1, 10, 'A');"
        )
    db = tmp_path / "platform.sqlite3"
    initialize_platform_db(db)
    with connect(db) as conn:
        prepare_database(conn)
    ds = register_data_source(db, "Sales", "sqlite", str(source), domain="sales")
    scan_data_source(db, ds.id)
    oid = generate_ontology_draft(db, ds.id)["ontology"]["id"]
    workflow = create_workflow(db, oid, "orders", "Order approval")
    define_aggregate(
        db, oid, "orders", AggregateSpec("customer_orders", "count", "orders", "customer_id", "customer_id")
    )
    declare_axiom(db, oid, AxiomSpec("amount_required", "required_attribute", "orders.amount"))
    declare_event_type(db, oid, EventType("signed", "Signed", "orders", payload_fields=["signer"]))
    declare_cross_source_link(
        db, oid, CrossSourceLink("customer", "orders", ds.id, "customers", [MatchKey("customer_id", "id")])
    )
    role = create_role(db, "reviewer", "Reviewer")
    upsert_permission_policy(db, role["id"], "orders", can_read=True, filter_expression="amount > 0", ontology_id=oid)
    upsert_permission_policy(db, role["id"], "customers", can_read=True)
    document = ingest_document(
        db, oid, "Policy", "Article 1\nOrders must have a positive amount.", object_code="orders"
    )
    with connect(db) as conn:
        entry = conn.execute(
            "select id from knowledge_entry where document_id = ?", (document["documentId"],)
        ).fetchone()
        conn.execute(
            "update business_object set resolver_spec = ? where ontology_id = ? and code = 'orders'",
            ('{"kind":"table","table":"orders","primary_key":"id"}', oid),
        )
    review_knowledge_entry(db, entry["id"], "confirmed", reviewer="reviewer")
    register_value_mapping(db, oid, "orders", "status", "A", "Active")
    bulk_review_semantic_mappings(db, oid, "confirmed", "reviewer")
    publish_ontology(db, oid, "publisher", force=True)
    derived = derive_ontology_version(db, oid, "2.0.0", "architect")
    return {"db": db, "base": oid, "target": derived["id"], "source": source, "workflow": workflow["id"]}


def compare(pair, **kwargs):
    return compare_ontology_versions(pair["db"], pair["target"], pair["base"], **kwargs)


def test_a_complete_derived_version_has_no_declaration_differences(pair):
    result = compare(pair, include_permissions=True)
    assert result["items"] == []
    assert result["summary"]["declarations"]["modified"] == 0
    assert result["summary"]["declarations"]["unchanged"] > 20
    assert result["summary"]["reviews"]["modified"] > 0
    assert result["permissionsIncluded"]
    # Review evidence and new storage IDs must not make the model look changed.
    reviews = compare(pair, reviews=True)
    assert {item["kind"] for item in reviews["items"]} == {"mappings"}
    assert all(
        item["before"] == {"status": "confirmed"} and item["after"] == {"status": "pending"}
        for item in reviews["items"]
    )
    bulk_review_semantic_mappings(pair["db"], pair["target"], "confirmed", "another-reviewer", "Reviewed again")
    assert compare(pair, reviews=True)["items"] == []
    assert compare(pair)["items"] == []


@pytest.mark.parametrize(
    "table,column,value,kind,field",
    [
        ("ontology", "domain", "retail", "ontology", "domain"),
        ("business_object", "resolver_spec", '{"kind":"table","table":"archived_orders"}', "objects", "resolverSpec"),
        ("business_object", "parent_object_code", "customers", "objects", "parentObjectCode"),
        ("business_attribute", "derived_expression", "amount * 2", "attributes", "derivedExpression"),
        ("business_attribute", "unit", "yuan", "attributes", "unit"),
        ("business_attribute", "required", 0, "attributes", "required"),
        ("business_relation", "cardinality", "one_to_one", "relations", "cardinality"),
        ("business_rule", "status", "disabled", "rules", "status"),
        ("business_rule", "expression", "amount > 1000", "rules", "expression"),
        ("business_rule", "priority", 99, "rules", "priority"),
        ("business_rule", "overrides", "old_rule", "rules", "overrides"),
        ("business_rule", "depends_on", '["other_rule"]', "rules", "dependsOn"),
        ("cross_object_aggregate", "function", "sum", "aggregates", "function"),
        ("ontology_axiom", "note", "Revised obligation", "axioms", "note"),
        ("business_event_type", "payload_fields", '["signer", "amount"]', "eventTypes", "payloadFields"),
        ("cross_source_link", "require_unique", 0, "crossSourceLinks", "requireUnique"),
        ("workflow_definition", "initial_state", "approved", "workflows", "initialState"),
        ("workflow_state", "is_terminal", 1, "workflowStates", "isTerminal"),
        ("workflow_transition", "guard_expression", "amount > 1000", "workflowTransitions", "guardExpression"),
        ("knowledge_document", "title", "Updated policy", "knowledgeDocuments", "title"),
        ("knowledge_entry", "content", "Orders require manual approval.", "knowledgeEntries", "content"),
        ("permission_policy", "filter_expression", "amount > 1000", "permissionPolicies", "filterExpression"),
        ("semantic_mapping", "confidence", 0.01, "mappings", "confidence"),
    ],
)
def test_reviewers_see_changes_to_every_kind_of_declaration(pair, table, column, value, kind, field):
    oid = pair["target"]
    with connect(pair["db"]) as conn:
        if table == "ontology":
            condition = "id = ?"
        elif table == "business_attribute":
            condition = "object_id in (select id from business_object where ontology_id = ?) and code = 'amount'"
        elif table in {"workflow_state", "workflow_transition"}:
            condition = "workflow_id in (select id from workflow_definition where ontology_id = ?)"
        else:
            condition = "ontology_id = ?"
        conn.execute(f'update {table} set "{column}" = ? where {condition}', (value, oid))
    result = compare(pair, include_permissions=True)
    changes = [item for item in result["items"] if item["kind"] == kind]
    assert changes, (kind, result)
    assert all(item["change"] == "modified" for item in changes)
    assert any(field in item["fields"] and item["before"][field] != item["after"][field] for item in changes)


def test_json_formatting_is_ignored_but_json_content_is_compared(pair):
    with connect(pair["db"]) as conn:
        conn.execute(
            "update business_object set resolver_spec = ? where ontology_id = ? and code = 'orders'",
            ('{ "primary_key": "id", "table": "orders", "kind": "table" }', pair["target"]),
        )
    assert compare(pair)["items"] == []


def test_comparing_a_version_with_itself_has_no_changes_in_either_scope(pair):
    for reviews in (False, True):
        result = compare_ontology_versions(pair["db"], pair["base"], pair["base"], reviews=reviews)
        assert result["items"] == []
        assert result["summary"]["declarations"]["unchanged"] > 20
        assert result["summary"]["reviews"]["modified"] == 0


def test_comparison_does_not_require_optional_feature_schemas(tmp_path):
    db = tmp_path / "core.sqlite3"
    initialize_platform_db(db)
    with connect(db) as conn:
        conn.execute("insert into ontology(name, domain, version, status) values('Catalog', 'sales', '1', 'published')")
        conn.execute("insert into ontology(name, domain, version, status) values('Catalog', 'sales', '2', 'draft')")
    assert compare_ontology_versions(db, 2, 1)["items"] == []


def test_every_comparison_category_has_a_console_label():
    from ontology_platform import model_comparison

    labels = (Path(__file__).resolve().parents[1] / "frontend/src/i18n/labels.ts").read_text()
    comparison_labels = labels.split("export const MODEL_COMPARISON_KIND: LabelMap = {", 1)[1].split("};", 1)[0]
    assert all(f"{kind}: {{ zh:" in comparison_labels for kind in model_comparison._KINDS)


def test_knowledge_review_and_its_document_status_change_only_the_review_scope(pair):
    with connect(pair["db"]) as conn:
        entry_id = conn.execute("select id from knowledge_entry where ontology_id = ?", (pair["target"],)).fetchone()[
            "id"
        ]
    review_knowledge_entry(pair["db"], entry_id, "rejected", reviewer="reviewer")
    assert compare(pair)["items"] == []
    changes = compare(pair, reviews=True)["items"]
    knowledge = [item for item in changes if item["kind"].startswith("knowledge")]
    assert {item["kind"] for item in knowledge} == {"knowledgeDocuments", "knowledgeEntries"}
    assert all(item["fields"] == ["status"] and item["after"] == {"status": "rejected"} for item in knowledge)


def test_value_mapping_label_changes_align_by_the_raw_source_value(pair):
    with connect(pair["db"]) as conn:
        conn.execute(
            "update semantic_mapping set target_ref = 'Enabled' where ontology_id = ? and mapping_type = 'value_to_state'",
            (pair["target"],),
        )
    result = compare(pair)
    assert len(result["items"]) == 1
    change = result["items"][0]
    assert change["change"] == "modified"
    assert change["fields"] == ["target"]
    assert change["before"]["target"] == "Active"
    assert change["after"]["target"] == "Enabled"


def test_additions_removals_duplicates_and_paging_are_not_lost(pair):
    with connect(pair["db"]) as conn:
        conn.execute("delete from ontology_axiom where ontology_id = ?", (pair["target"],))
        conn.execute(
            "insert into business_object(ontology_id, code, name) values(?, 'new', 'New object')", (pair["target"],)
        )
        conn.execute(
            "insert into semantic_mapping(ontology_id, mapping_type, source_ref, target_ref, confidence, status, evidence) "
            "select ontology_id, mapping_type, source_ref, target_ref, confidence, status, evidence "
            "from semantic_mapping where ontology_id = ? order by id limit 1",
            (pair["target"],),
        )
    result = compare(pair, limit=1)
    assert result["summary"]["declarations"]["added"] == 2
    assert result["summary"]["declarations"]["removed"] == 1
    assert result["pagination"] == {"limit": 1, "offset": 0, "total": 3, "hasMore": True}
    pages = [compare(pair, limit=1, offset=i)["items"][0] for i in range(3)]
    assert len({item["id"] for item in pages}) == 3
    assert {item["kind"] for item in pages} == {"axioms", "objects", "mappings"}
    reversed_result = compare_ontology_versions(pair["db"], pair["base"], pair["target"])
    assert reversed_result["summary"]["declarations"]["added"] == 1
    assert reversed_result["summary"]["declarations"]["removed"] == 2
    assert compare(pair, offset=999)["items"] == []
    assert compare(pair, limit=-1, offset=-1)["pagination"]["limit"] == 1


def test_instance_activity_and_source_availability_do_not_affect_model_comparisons(pair):
    enter_workflow(pair["db"], pair["workflow"], "orders", "1")
    transition_instance(pair["db"], pair["workflow"], "1", "submit")
    record_event(pair["db"], pair["base"], "orders", "1", "signed")
    pair["source"].unlink()
    with connect(pair["db"]) as conn:
        before = [dict(row) for row in conn.execute("select * from audit_log order by id")]
    assert compare(pair, include_permissions=True)["items"] == []
    with connect(pair["db"]) as conn:
        assert [dict(row) for row in conn.execute("select * from audit_log order by id")] == before


def test_an_explicit_workflow_event_customization_is_still_a_declaration_change(pair):
    declare_event_type(pair["db"], pair["target"], EventType("state_init", "Custom entry event", "orders"))
    changes = compare(pair)["items"]
    assert len(changes) == 1
    assert changes[0]["kind"] == "eventTypes"
    assert changes[0]["change"] == "modified"
    assert changes[0]["after"]["name"] == "Custom entry event"


def test_a_shared_action_code_does_not_compare_differently_based_on_which_state_used_it_first(pair):
    with connect(pair["db"]) as conn:
        for oid in (pair["base"], pair["target"]):
            workflow_id = conn.execute("select id from workflow_definition where ontology_id = ?", (oid,)).fetchone()[
                "id"
            ]
            conn.execute("update workflow_definition set initial_state = 'approved' where id = ?", (workflow_id,))
            conn.execute(
                "insert into workflow_transition(workflow_id, from_state, to_state, action_code, name) "
                "values(?, 'approved', 'completed', 'submit', 'Submit closure')",
                (workflow_id,),
            )
    assert compare(pair)["items"] == []
    enter_workflow(pair["db"], pair["workflow"], "orders", "1")
    transition_instance(pair["db"], pair["workflow"], "1", "submit")
    assert compare(pair)["items"] == []


def test_one_comparison_does_not_mix_snapshots_when_an_editor_commits_between_the_reads(pair, monkeypatch):
    from ontology_platform import model_comparison

    snapshot = model_comparison._snapshot
    edited = False

    def edit_between_versions(conn, ontology, **kwargs):
        nonlocal edited
        result = snapshot(conn, ontology, **kwargs)
        if not edited:
            edited = True
            with connect(pair["db"]) as editor:
                editor.execute(
                    "update business_rule set expression = 'amount > 1000' where ontology_id = ?", (pair["target"],)
                )
        return result

    monkeypatch.setattr(model_comparison, "_snapshot", edit_between_versions)
    assert compare(pair)["items"] == []
    assert any(item["kind"] == "rules" for item in compare(pair)["items"])


@pytest.fixture
def client(pair, monkeypatch):
    import ontology_platform.api as api
    import ontology_platform.database as database

    monkeypatch.delenv("ONTOLOGY_AUTH_DISABLED", raising=False)
    monkeypatch.setenv("ONTOLOGY_ADMIN_PASSWORD", "comparison-password-123")
    monkeypatch.setenv("ONTOLOGY_ADMIN_USERNAME", "admin")
    monkeypatch.setattr(database, "_platform_adapter", None)
    monkeypatch.setattr(database, "DEFAULT_PLATFORM_DB", pair["db"])
    api = importlib.reload(api)
    monkeypatch.setattr(api, "DEFAULT_PLATFORM_DB", pair["db"])
    with TestClient(api.app) as result:
        create_user(pair["db"], "reader", "reader-password-123", role_code="analyst")
        yield result
    database._platform_adapter = None


@pytest.mark.parametrize("prefix", ["", "/v1", "/api"])
def test_http_authentication_policy_visibility_missing_versions_and_direction(pair, client, prefix):
    with connect(pair["db"]) as conn:
        conn.execute(
            "update permission_policy set filter_expression = 'amount > 999' where ontology_id = ?", (pair["target"],)
        )
    path = f"{prefix}/ontologies/{pair['target']}/compare"
    params = {"baseOntologyId": pair["base"]}
    assert client.get(path, params=params).status_code == 401
    for username, password in [("reader", "reader-password-123"), ("admin", "comparison-password-123")]:
        token = client.post("/auth/login", json={"username": username, "password": password}).json()["token"]
        headers = {"Authorization": f"Bearer {token}"}
        response = client.get(path, params=params, headers=headers)
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["base"]["id"] == pair["base"]
        assert result["target"]["id"] == pair["target"]
        assert result["permissionsIncluded"] is (username == "admin")
        assert ("permissionPolicies" in result["kinds"]) is (username == "admin")
        assert bool(result["items"]) is (username == "admin")
        assert "amount > 999" in response.text if username == "admin" else "amount > 999" not in response.text
        missing = client.get(path, params={"baseOntologyId": 999999}, headers=headers)
        assert missing.status_code == 404
        assert missing.json()["code"] == "ontology_not_found"
        assert client.get(path, params={"baseOntologyId": "bad"}, headers=headers).status_code == 422
    assert "connection_uri" not in json.dumps(result)
