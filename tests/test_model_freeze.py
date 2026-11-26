"""Publishing freezes definitions while instance operations keep working."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from ontology_platform.aggregation import AggregateSpec, define_aggregate
from ontology_platform.auth import Principal
from ontology_platform.axioms import AxiomSpec, declare_axiom, remove_axiom
from ontology_platform.bootstrap import prepare_database
from ontology_platform.database import connect, initialize_platform_db
from ontology_platform.derived_attributes import DerivedSpec, define_derived_attribute, set_attribute_unit
from ontology_platform.entity_resolution import CrossSourceLink, MatchKey, declare_cross_source_link
from ontology_platform.events import EventType, declare_event_type, record_event
from ontology_platform.governance import (
    bulk_review_semantic_mappings,
    delete_business_rule,
    derive_ontology_version,
    publish_ontology,
    review_semantic_mapping,
    toggle_business_rule_status,
    upsert_business_rule,
)
from ontology_platform.http_runtime import current_principal
from ontology_platform.instance_resolver import ResolverSpec, configure_object_resolver
from ontology_platform.knowledge_documents import ingest_document, load_confirmed_entries, review_knowledge_entry
from ontology_platform.metadata import register_data_source, scan_data_source
from ontology_platform.model_lifecycle import require_editable_model
from ontology_platform.ontology import generate_ontology_draft
from ontology_platform.routers import knowledge_routes, metamodel_routes, workflow_permission_routes
from ontology_platform.semantic_kernel import assess_instance
from ontology_platform.type_hierarchy import declare_subtype
from ontology_platform.value_mapping import register_value_mapping
from ontology_platform.workflow_permission import (
    add_workflow_state,
    add_workflow_transition,
    create_workflow,
    delete_workflow,
    enter_workflow,
    get_workflow_by_object,
    transition_instance,
)


@pytest.fixture
def model(tmp_path: Path):
    source = tmp_path / "source.sqlite3"
    with sqlite3.connect(source) as conn:
        conn.executescript(
            "create table orders (id integer primary key, amount numeric not null);"
            "create table customers (id integer primary key, name text not null);"
            "insert into orders values (1, 10);"
            "insert into customers values (1, 'Ada');"
        )
    db = tmp_path / "platform.sqlite3"
    initialize_platform_db(db)
    with connect(db) as conn:
        prepare_database(conn)
    data_source = register_data_source(db, "Source", "sqlite", str(source), domain="catalog")
    scan_data_source(db, data_source.id)
    ontology_id = generate_ontology_draft(db, data_source.id)["ontology"]["id"]
    with connect(db) as conn:
        codes = {
            row["table_name"]: row["code"]
            for row in conn.execute(
                "select st.table_name, o.code from business_object o"
                " join source_table st on st.id = o.source_table_id where o.ontology_id = ?",
                (ontology_id,),
            ).fetchall()
        }
    code = codes["orders"]
    rule = upsert_business_rule(
        db, ontology_id, "positive", "Positive", "validation", code, "amount > 0", "blocking", "Positive", "author"
    )
    workflow = create_workflow(db, ontology_id, code, "Approval")
    document = ingest_document(db, ontology_id, "Policy", "Amounts must be positive.", object_code=code, actor="author")
    with connect(db) as conn:
        entry_id = conn.execute(
            "select id from knowledge_entry where document_id = ?", (document["documentId"],)
        ).fetchone()["id"]
    review_knowledge_entry(db, entry_id, "confirmed", reviewer="reviewer")
    declare_axiom(db, ontology_id, AxiomSpec("amount_required", "required_attribute", f"{code}.amount"))
    declare_event_type(db, ontology_id, EventType("signed", "Signed", code))
    bulk_review_semantic_mappings(db, ontology_id, "confirmed", "reviewer")
    publish_ontology(db, ontology_id, "publisher")
    return {
        "db": db,
        "source": data_source.id,
        "id": ontology_id,
        "code": code,
        "other": codes["customers"],
        "rule": rule["id"],
        "workflow": workflow["id"],
        "entry": entry_id,
    }


def _snapshot(db):
    with connect(db) as conn:
        return {
            table: [dict(row) for row in conn.execute(f"select * from {table} order by id").fetchall()]
            for table in (
                "business_object",
                "business_attribute",
                "cross_object_aggregate",
                "cross_source_link",
                "business_event_type",
                "semantic_mapping",
                "business_rule",
                "ontology_axiom",
                "knowledge_document",
                "knowledge_entry",
                "workflow_definition",
                "workflow_state",
                "workflow_transition",
                "audit_log",
            )
        }


def _mutate(model, operation: str):
    db, oid, code, wf = model["db"], model["id"], model["code"], model["workflow"]
    if operation == "regenerate":
        return generate_ontology_draft(db, model["source"])
    if operation == "rule_status":
        return toggle_business_rule_status(db, oid, model["rule"], "disabled", "editor")
    if operation == "rule_delete":
        return delete_business_rule(db, oid, model["rule"], "editor")
    if operation == "rule_upsert":
        return upsert_business_rule(
            db, oid, "positive", "Positive", "validation", code, "amount > 100", "blocking", "Positive", "editor"
        )
    if operation == "mapping_review":
        with connect(db) as conn:
            mapping_id = conn.execute(
                "select id from semantic_mapping where ontology_id = ? order by id", (oid,)
            ).fetchone()["id"]
        return review_semantic_mapping(db, mapping_id, "rejected", "editor")
    if operation == "mapping_bulk_review":
        return bulk_review_semantic_mappings(db, oid, "confirmed", "editor")
    if operation == "knowledge_review":
        return review_knowledge_entry(db, model["entry"], "rejected", reviewer="editor")
    if operation == "axiom_declare":
        return declare_axiom(db, oid, AxiomSpec("required_again", "required_attribute", f"{code}.amount"))
    if operation == "axiom_remove":
        return remove_axiom(db, oid, "amount_required")
    if operation == "workflow_create":
        return create_workflow(db, oid, model["other"], "Another workflow")
    if operation == "workflow_delete":
        return delete_workflow(db, wf)
    if operation == "workflow_state":
        return add_workflow_state(db, wf, "special", "Special")
    if operation == "workflow_transition":
        return add_workflow_transition(db, wf, "draft", "approved", "fast_approve", "Fast approve")
    if operation == "aggregate":
        return define_aggregate(db, oid, code, AggregateSpec("order_count", "count", "orders", "id", "id"))
    if operation == "derived_attribute":
        return define_derived_attribute(db, oid, code, DerivedSpec("double", "Double", "amount * 2"))
    if operation == "unit":
        return set_attribute_unit(db, oid, code, "amount", "yuan")
    if operation == "cross_source":
        return declare_cross_source_link(
            db, oid, CrossSourceLink("customer", code, model["source"], "customers", [MatchKey("id", "id")])
        )
    if operation == "resolver":
        return configure_object_resolver(db, oid, code, ResolverSpec(table="orders"))
    if operation == "hierarchy":
        return declare_subtype(db, oid, code, model["other"])
    if operation == "event_type":
        return declare_event_type(db, oid, EventType("returned", "Returned", code))
    if operation == "value_mapping":
        return register_value_mapping(db, oid, "orders", "amount", "10", "Ten")
    raise AssertionError(operation)


OPERATIONS = (
    "rule_status",
    "rule_delete",
    "rule_upsert",
    "mapping_review",
    "mapping_bulk_review",
    "knowledge_review",
    "axiom_declare",
    "axiom_remove",
    "workflow_create",
    "workflow_delete",
    "workflow_state",
    "workflow_transition",
    "aggregate",
    "derived_attribute",
    "unit",
    "cross_source",
    "resolver",
    "hierarchy",
    "event_type",
    "value_mapping",
)


@pytest.mark.parametrize("status", ["published", "deprecated"])
@pytest.mark.parametrize("operation", OPERATIONS)
def test_frozen_versions_refuse_every_definition_write_without_changing_data_or_audit(model, status, operation):
    with connect(model["db"]) as conn:
        conn.execute("update ontology set status = ? where id = ?", (status, model["id"]))
    before = _snapshot(model["db"])
    with pytest.raises(ValueError, match="派生新版本"):
        _mutate(model, operation)
    assert _snapshot(model["db"]) == before


@pytest.mark.parametrize("status", ["published", "deprecated"])
def test_regeneration_cannot_discard_a_frozen_model_or_its_attached_definitions(model, status):
    with connect(model["db"]) as conn:
        conn.execute("update ontology set status = ? where id = ?", (status, model["id"]))
        ontology_before = dict(conn.execute("select * from ontology where id = ?", (model["id"],)).fetchone())
    before = _snapshot(model["db"])
    with pytest.raises(ValueError, match="派生新版本"):
        generate_ontology_draft(model["db"], model["source"])
    assert _snapshot(model["db"]) == before
    with connect(model["db"]) as conn:
        assert dict(conn.execute("select * from ontology where id = ?", (model["id"],)).fetchone()) == ontology_before


@pytest.mark.parametrize("status", ["draft", "reviewing"])
def test_regeneration_still_rebuilds_an_editable_source_model_and_reports_discarded_definitions(model, status):
    with connect(model["db"]) as conn:
        conn.execute("update ontology set status = ? where id = ?", (status, model["id"]))
    regenerated = generate_ontology_draft(model["db"], model["source"])
    assert regenerated["ontology"]["id"] == model["id"]
    assert regenerated["ontology"]["status"] == status
    assert regenerated["objects"]
    assert regenerated["discarded"]["workflows"] == 1
    assert regenerated["discarded"]["documents"] == 1
    with connect(model["db"]) as conn:
        for table in ("workflow_definition", "knowledge_document", "ontology_axiom", "business_event_type"):
            assert (
                conn.execute(f"select count(*) from {table} where ontology_id = ?", (model["id"],)).fetchone()[0] == 0
            )
        assert conn.execute(
            "select count(*) from semantic_mapping where ontology_id = ? and status = 'pending'", (model["id"],)
        ).fetchone()[0]


@pytest.mark.parametrize("operation", OPERATIONS)
def test_the_same_definition_write_succeeds_on_a_derived_draft(model, operation):
    derived = derive_ontology_version(model["db"], model["id"], "2", "architect")
    with connect(model["db"]) as conn:
        rule_id = conn.execute(
            "select id from business_rule where ontology_id = ? and code = 'positive'", (derived["id"],)
        ).fetchone()["id"]
        entry_id = conn.execute("select id from knowledge_entry where ontology_id = ?", (derived["id"],)).fetchone()[
            "id"
        ]
    draft = {
        **model,
        "id": derived["id"],
        "rule": rule_id,
        "entry": entry_id,
        "workflow": get_workflow_by_object(model["db"], derived["id"], model["code"])["id"],
    }
    before = _snapshot(model["db"])
    _mutate(draft, operation)
    assert _snapshot(model["db"]) != before
    assert assess_instance(model["db"], model["id"], model["code"], "1")["decision"]["status"] == "approved"
    with connect(model["db"]) as conn:
        assert len(load_confirmed_entries(conn, model["id"])) == 1


def test_published_workflow_instances_and_events_remain_operable(model):
    db, oid, code, wf = model["db"], model["id"], model["code"], model["workflow"]
    enter_workflow(db, wf, code, "1")
    moved = transition_instance(db, wf, "1", "submit", actor="operator")
    assert moved["current_state"] == "pending_review"
    event = record_event(db, oid, code, "1", "signed", actor="operator")
    assert event["eventCode"] == "signed"


def test_model_lock_is_held_until_the_declaration_transaction_finishes(model):
    db = model["db"]
    derived = derive_ontology_version(db, model["id"], "2", "architect")
    with connect(db) as conn:
        require_editable_model(conn, derived["id"])
        with sqlite3.connect(db, timeout=0) as competing:
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                competing.execute("update ontology set status = 'published' where id = ?", (derived["id"],))
    with sqlite3.connect(db, timeout=0) as competing:
        competing.execute("update ontology set status = 'published' where id = ?", (derived["id"],))


def test_regeneration_holds_the_publication_lock_before_discarding_attached_definitions(model, monkeypatch):
    from ontology_platform import ontology

    db, oid = model["db"], model["id"]
    with connect(db) as conn:
        conn.execute("update ontology set status = 'draft' where id = ?", (oid,))
    count_attached_rows = ontology._count_attached_rows
    attempted_publications = []

    def count_while_publishing(conn, ontology_id):
        with sqlite3.connect(db, timeout=0) as publisher:
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                publisher.execute("update ontology set status = 'published' where id = ?", (ontology_id,))
        attempted_publications.append(ontology_id)
        return count_attached_rows(conn, ontology_id)

    monkeypatch.setattr(ontology, "_count_attached_rows", count_while_publishing)
    generate_ontology_draft(db, model["source"])
    assert attempted_publications == [oid]
    with sqlite3.connect(db, timeout=0) as publisher:
        publisher.execute("update ontology set status = 'published' where id = ?", (oid,))


@pytest.mark.parametrize("dialect", ["mysql", "postgresql"])
def test_status_check_uses_current_locked_state_when_a_prior_read_saw_a_draft(dialect):
    """Simulate an older transaction snapshot without requiring database drivers."""

    class SnapshotConnection:
        _adapter = SimpleNamespace(db_type=dialect)
        locked = False

        def execute(self, sql, _params):
            if sql.startswith("update ontology"):
                self.locked = True
                return SimpleNamespace()
            assert self.locked
            status = "published" if "for update" in sql.lower() else "draft"
            return SimpleNamespace(fetchone=lambda: {"id": 1, "status": status})

    with pytest.raises(ValueError, match="派生新版本"):
        require_editable_model(SnapshotConnection(), 1)


@pytest.mark.parametrize(
    "operation,module_name",
    [
        ("workflow_state", "workflow_permission"),
        ("knowledge_review", "knowledge_documents"),
        ("rule_status", "governance"),
        ("regenerate", "ontology"),
    ],
)
def test_a_version_published_before_the_write_lock_cannot_be_modified(model, monkeypatch, operation, module_name):
    import importlib

    db = model["db"]
    with connect(db) as conn:
        conn.execute("update ontology set status = 'draft' where id = ?", (model["id"],))
    module = importlib.import_module(f"ontology_platform.{module_name}")

    def publish_before_lock(conn, ontology_id, **kwargs):
        with connect(db) as publisher:
            publisher.execute("update ontology set status = 'published' where id = ?", (ontology_id,))
        return require_editable_model(conn, ontology_id, **kwargs)

    monkeypatch.setattr(module, "require_editable_model", publish_before_lock, raising=False)
    before = _snapshot(db)
    with pytest.raises(ValueError, match="派生新版本"):
        _mutate(model, operation)
    assert _snapshot(db) == before


@pytest.fixture
def client(model, monkeypatch):
    app = FastAPI()
    for module in (knowledge_routes, metamodel_routes, workflow_permission_routes):
        monkeypatch.setattr(module, "platform_db", lambda: model["db"])
        app.include_router(module.router)
    app.dependency_overrides[current_principal] = lambda: Principal(
        user_id=1, username="authenticated-editor", display_name="Editor", role_code="admin"
    )
    with TestClient(app) as result:
        yield result


@pytest.mark.parametrize(
    "operation", ["knowledge", "axiom", "workflow_delete", "workflow_state", "workflow_transition"]
)
def test_http_mutations_of_published_definitions_return_a_translated_client_error(model, client, operation):
    before = _snapshot(model["db"])
    wf = model["workflow"]
    if operation == "knowledge":
        response = client.post(f"/knowledge/entries/{model['entry']}/review", json={"status": "rejected"})
    elif operation == "axiom":
        response = client.delete(f"/ontologies/{model['id']}/axioms/amount_required")
    elif operation == "workflow_delete":
        response = client.delete(f"/workflows/{wf}")
    elif operation == "workflow_state":
        response = client.post(f"/workflows/{wf}/states", json={"code": "extra", "name": "Extra"})
    else:
        response = client.post(
            f"/workflows/{wf}/transitions",
            json={"fromState": "draft", "toState": "approved", "actionCode": "fast", "name": "Fast"},
        )
    assert response.status_code in {400, 409}
    assert "派生新版本" in response.json()["detail"]
    from ontology_platform.error_codes import identify

    assert identify(response.json()["detail"]) is not None
    assert _snapshot(model["db"]) == before


@pytest.mark.parametrize(
    "operation", ["workflow_create", "workflow_state", "workflow_transition", "workflow_delete", "axiom"]
)
def test_http_definition_changes_credit_the_authenticated_actor(model, client, operation):
    with connect(model["db"]) as conn:
        conn.execute("update ontology set status = 'draft' where id = ?", (model["id"],))
    wf = model["workflow"]
    if operation == "workflow_create":
        response = client.post(
            "/workflows",
            json={
                "ontologyId": model["id"],
                "objectCode": model["other"],
                "name": "Customer approval",
                "actor": "spoofed",
            },
        )
        action = "create_workflow"
    elif operation == "workflow_state":
        response = client.post(f"/workflows/{wf}/states", json={"code": "extra", "name": "Extra", "actor": "spoofed"})
        action = "add_workflow_state"
    elif operation == "workflow_transition":
        response = client.post(
            f"/workflows/{wf}/transitions",
            json={
                "fromState": "draft",
                "toState": "approved",
                "actionCode": "fast",
                "name": "Fast",
                "actor": "spoofed",
            },
        )
        action = "add_workflow_transition"
    elif operation == "workflow_delete":
        response = client.delete(f"/workflows/{wf}")
        action = "delete_workflow"
    else:
        response = client.put(
            f"/ontologies/{model['id']}/axioms",
            json={
                "code": "required_again",
                "kind": "required_attribute",
                "subject": f"{model['code']}.amount",
                "actor": "spoofed",
            },
        )
        action = "declare_axiom"
    assert response.status_code == 200
    with connect(model["db"]) as conn:
        audit = conn.execute("select actor from audit_log where action = ? order by id desc", (action,)).fetchone()
    assert audit["actor"] == "authenticated-editor"


def test_axiom_removal_audits_the_authenticated_actor_and_keeps_missing_distinct(model, client):
    with connect(model["db"]) as conn:
        conn.execute("update ontology set status = 'draft' where id = ?", (model["id"],))
    response = client.delete(f"/ontologies/{model['id']}/axioms/amount_required")
    assert response.status_code == 200
    with connect(model["db"]) as conn:
        audit = conn.execute("select actor from audit_log where action = 'remove_axiom' order by id desc").fetchone()
    assert audit["actor"] == "authenticated-editor"
    assert client.delete(f"/ontologies/{model['id']}/axioms/amount_required").status_code == 404
