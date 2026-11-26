"""Version derivation retains declarations that decide verdicts and access.

Workflows, rule overrides, aggregates, cross-source links, axioms, event types,
scoped policies and anchored knowledge remain usable in the derived version.
Mappings need review again, retaining complete IDs and machine-readable evidence.
Instance observations, events and decisions remain attached to their original version.
"""

from __future__ import annotations

import importlib
import json
import re
import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from ontology_platform.aggregation import AggregateSpec, define_aggregate, list_aggregates
from ontology_platform.auth import create_user
from ontology_platform.axioms import AxiomSpec, declare_axiom, list_axioms
from ontology_platform.bootstrap import prepare_database
from ontology_platform.database import connect, initialize_platform_db, last_insert_id
from ontology_platform.entity_resolution import (
    CrossSourceLink,
    MatchKey,
    declare_cross_source_link,
    list_cross_source_links,
)
from ontology_platform.events import EventType, declare_event_type, list_event_types, record_event
from ontology_platform.governance import (
    _remap_mapping_target,
    bulk_review_semantic_mappings,
    derive_ontology_version,
    publish_ontology,
    review_semantic_mapping,
    upsert_business_rule,
)
from ontology_platform.knowledge_documents import ingest_document, load_confirmed_entries, review_knowledge_entry
from ontology_platform.metadata import register_data_source, scan_data_source
from ontology_platform.ontology import generate_ontology_draft
from ontology_platform.semantic_kernel import assess_instance
from ontology_platform.temporal import record_attribute_version
from ontology_platform.value_mapping import load_value_mappings, register_value_mapping
from ontology_platform.workflow_permission import (
    add_workflow_transition,
    check_permission,
    create_role,
    create_workflow,
    enter_workflow,
    upsert_permission_policy,
)


@pytest.fixture
def published(tmp_path: Path):
    source = tmp_path / "business.sqlite3"
    sqlite3.connect(source).executescript(
        """
        create table contracts (
            id integer primary key,
            amount numeric not null,
            status text not null
        );
        insert into contracts values (1, 100, 'draft');
        """
    )

    platform_db = tmp_path / "platform.sqlite3"
    initialize_platform_db(platform_db)
    with connect(platform_db) as conn:
        prepare_database(conn)

    data_source = register_data_source(platform_db, "业务系统", "sqlite", str(source), domain="合同管理")
    scan_data_source(platform_db, data_source.id)
    ontology_id = generate_ontology_draft(platform_db, data_source.id)["ontology"]["id"]

    with connect(platform_db) as conn:
        object_code = conn.execute("select code from business_object where ontology_id = ?", (ontology_id,)).fetchone()[
            "code"
        ]

    workflow = create_workflow(platform_db, ontology_id, object_code, "合同审批")
    states = [state["code"] for state in workflow["states"]]
    # A guarded, review-requiring transition: the parts of a workflow that make a transition
    # refusable, and therefore the parts whose loss changes behaviour rather than appearance.
    add_workflow_transition(
        platform_db,
        workflow["id"],
        states[0],
        states[-1],
        "fast_approve",
        "加急批准",
        guard_expression="amount > 0",
        requires_review=True,
        review_role="approver",
    )

    with connect(platform_db) as conn:
        conn.execute(
            "update semantic_mapping set status = 'confirmed' where ontology_id = ?",
            (ontology_id,),
        )
        # Rule columns that decide evaluation, set to non-default values so a dropped column
        # is observable. All defaults would make "copied" and "re-defaulted" identical.
        conn.execute(
            """
            update business_rule set priority = 7, category = '合规', depends_on = '["other_rule"]',
                   effective_start = '2026-01-01', effective_end = '2026-12-31'
             where ontology_id = ?
            """,
            (ontology_id,),
        )
    publish_ontology(platform_db, ontology_id, "tester")

    return {
        "platform_db": platform_db,
        "ontology_id": ontology_id,
        "object_code": object_code,
        "workflow_id": workflow["id"],
        "states": states,
    }


def _derive(published) -> int:
    derived = derive_ontology_version(published["platform_db"], published["ontology_id"], "0.2.0", "架构师")
    return int(derived.get("id") or derived["ontology"]["id"])


@pytest.mark.parametrize("version", ["", "   ", "x" * 51, "v2\n", "\tv2", "v\x00two", "v\x85two"])
def test_derivation_rejects_unusable_version_labels_without_writing(published, version) -> None:
    db = published["platform_db"]
    with connect(db) as conn:
        before = conn.execute("select count(*) as n from ontology").fetchone()["n"]
        audits_before = conn.execute("select count(*) as n from audit_log").fetchone()["n"]
    with pytest.raises(ValueError, match="版本号须为"):
        derive_ontology_version(db, published["ontology_id"], version, "architect")
    with connect(db) as conn:
        assert conn.execute("select count(*) as n from ontology").fetchone()["n"] == before
        assert conn.execute("select count(*) as n from audit_log").fetchone()["n"] == audits_before


def test_derivation_normalizes_surrounding_spaces_and_refuses_duplicate_labels(published) -> None:
    db, source_id = published["platform_db"], published["ontology_id"]
    label = "版本-" + "x" * 47
    result = derive_ontology_version(db, source_id, f"  {label}  ", "architect")
    assert result["version"] == label
    with pytest.raises(ValueError, match="本体版本已存在"):
        derive_ontology_version(db, source_id, label, "architect")
    with connect(db) as conn:
        assert conn.execute("select count(*) as n from ontology where version = ?", (label,)).fetchone()["n"] == 1
        detail = json.loads(
            conn.execute("select detail from audit_log where action = 'derive_ontology_version'").fetchone()["detail"]
        )
    assert detail["newVersion"] == label


@pytest.fixture
def derivation_client(published, monkeypatch):
    import ontology_platform.api as api
    import ontology_platform.database as database

    db = published["platform_db"]
    monkeypatch.delenv("ONTOLOGY_AUTH_DISABLED", raising=False)
    monkeypatch.setenv("ONTOLOGY_ADMIN_PASSWORD", "derivation-password-123")
    monkeypatch.setenv("ONTOLOGY_ADMIN_USERNAME", "admin")
    monkeypatch.setattr(database, "_platform_adapter", None)
    monkeypatch.setattr(database, "DEFAULT_PLATFORM_DB", db)
    api = importlib.reload(api)
    monkeypatch.setattr(api, "DEFAULT_PLATFORM_DB", db)
    with TestClient(api.app) as client:
        for username, role in [
            ("engineer", "ontology_engineer"),
            ("expert", "business_expert"),
            ("reader", "analyst"),
        ]:
            create_user(db, username, "derivation-password-123", role_code=role)
        yield client
    database._platform_adapter = None


def _headers(client, username="engineer"):
    token = client.post("/auth/login", json={"username": username, "password": "derivation-password-123"}).json()[
        "token"
    ]
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.parametrize("prefix", ["", "/v1", "/api"])
def test_http_derivation_requires_publish_and_records_the_authenticated_actor(published, derivation_client, prefix):
    client, db = derivation_client, published["platform_db"]
    path = f"{prefix}/ontologies/{published['ontology_id']}/derive"
    assert client.post(path, json={"version": "2"}).status_code == 401
    for username in ("expert", "reader"):
        assert client.post(path, json={"version": "2"}, headers=_headers(client, username)).status_code == 403
    response = client.post(path, json={"version": "  2  ", "actor": "forged"}, headers=_headers(client))
    assert response.status_code == 200, response.text
    result = response.json()
    # Keep the console's declared response contract tied to the real HTTP result.
    type_source = (ROOT / "frontend/src/types/index.ts").read_text(encoding="utf-8")
    interface = re.search(r"export interface OntologyDerivation \{(.*?)\n\}", type_source, re.S)
    assert interface
    assert set(re.findall(r"^\s*(\w+):", interface[1], re.M)) <= result.keys()
    assert result["version"] == "2"
    assert result["status"] == "draft"
    assert result["sourceOntologyId"] == published["ontology_id"]
    assert result["mappingCount"] == result["copiedCounts"]["mappings"] > 0
    with connect(db) as conn:
        audit = conn.execute("select actor, detail from audit_log where action = 'derive_ontology_version'").fetchone()
        assert audit["actor"] == "engineer"
        assert json.loads(audit["detail"])["newOntologyId"] == result["id"]
        assert (
            conn.execute("select status from ontology where id = ?", (published["ontology_id"],)).fetchone()["status"]
            == "published"
        )


@pytest.mark.parametrize("version", ["   ", "x" * 51, "v2\n"])
def test_http_invalid_version_has_a_translatable_refusal(published, derivation_client, version):
    response = derivation_client.post(
        f"/ontologies/{published['ontology_id']}/derive",
        json={"version": version},
        headers=_headers(derivation_client),
    )
    assert response.status_code == 400
    assert response.json()["code"] == "ontology_version_invalid"


def test_http_duplicate_version_is_a_refusal_that_preserves_existing_drafts(published, derivation_client):
    client = derivation_client
    path = f"/ontologies/{published['ontology_id']}/derive"
    headers = _headers(client)
    result = client.post(path, json={"version": "2"}, headers=headers).json()
    response = client.post(path, json={"version": "  2  "}, headers=headers)
    assert response.status_code == 400
    assert response.json()["code"] == "ontology_version_exists"
    with connect(published["platform_db"]) as conn:
        drafts = conn.execute("select id from ontology where version = '2'").fetchall()
        assert [row["id"] for row in drafts] == [result["id"]]


# -- Workflow definitions --


def test_the_workflow_definition_is_carried_forward(published) -> None:
    """Without it, every object in the derived version has nowhere for an instance to go."""
    derived_id = _derive(published)
    with connect(published["platform_db"]) as conn:
        definition = conn.execute(
            "select id, object_code, initial_state, status from workflow_definition where ontology_id = ?",
            (derived_id,),
        ).fetchone()
    assert definition is not None, "派生版本缺少工作流定义"
    assert definition["object_code"] == published["object_code"]


def test_every_state_is_carried_forward(published) -> None:
    derived_id = _derive(published)
    with connect(published["platform_db"]) as conn:
        source_states = {
            row["code"]
            for row in conn.execute(
                "select code from workflow_state where workflow_id = ?", (published["workflow_id"],)
            ).fetchall()
        }
        derived_workflow = conn.execute(
            "select id from workflow_definition where ontology_id = ?", (derived_id,)
        ).fetchone()
        derived_states = {
            row["code"]
            for row in conn.execute(
                "select code from workflow_state where workflow_id = ?", (derived_workflow["id"],)
            ).fetchall()
        }
    assert derived_states == source_states


def test_a_transition_keeps_its_guard_and_review_requirement(published) -> None:
    """The guard is what makes a transition refusable.

    Dropping it would turn every gated transition into an open one -- silently, since the
    transition still exists and still works. It would simply stop refusing anything.
    """
    derived_id = _derive(published)
    with connect(published["platform_db"]) as conn:
        derived_workflow = conn.execute(
            "select id from workflow_definition where ontology_id = ?", (derived_id,)
        ).fetchone()
        transition = conn.execute(
            "select guard_expression, requires_review, review_role from workflow_transition"
            " where workflow_id = ? and action_code = 'fast_approve'",
            (derived_workflow["id"],),
        ).fetchone()

    assert transition is not None, "带 guard 的流转未被复制"
    assert transition["guard_expression"] == "amount > 0", "guard 丢失会让受限流转变成开放流转"
    assert transition["requires_review"], "审核要求丢失"
    assert transition["review_role"] == "approver"


def test_instance_state_is_not_carried_forward(published) -> None:
    """Deliberately not copied.

    A workflow definition is part of the model; an instance's state is data about a specific
    contract. Copying it would assert the contract sits at two points in two state machines at
    once, and reconciling that later needs to know which one the business considers
    authoritative -- which the platform cannot decide for them.
    """
    enter_workflow(published["platform_db"], published["workflow_id"], published["object_code"], "1")
    derived_id = _derive(published)

    with connect(published["platform_db"]) as conn:
        derived_workflow = conn.execute(
            "select id from workflow_definition where ontology_id = ?", (derived_id,)
        ).fetchone()
        instances = conn.execute(
            "select count(*) as total from instance_workflow where workflow_id = ?",
            (derived_workflow["id"],),
        ).fetchone()["total"]
    assert instances == 0, "实例状态不应随定义一起复制"


def test_deriving_without_any_workflow_still_succeeds(tmp_path: Path) -> None:
    """A deployment that never configured a workflow must still be able to derive.

    Zero workflows rather than an error: an absent feature is not a failure.
    """
    source = tmp_path / "b.sqlite3"
    sqlite3.connect(source).executescript("create table t (id integer primary key, name text not null);")
    platform_db = tmp_path / "p.sqlite3"
    initialize_platform_db(platform_db)
    data_source = register_data_source(platform_db, "s", "sqlite", str(source), domain="合同管理")
    scan_data_source(platform_db, data_source.id)
    ontology_id = generate_ontology_draft(platform_db, data_source.id)["ontology"]["id"]

    with connect(platform_db) as conn:
        conn.execute("update semantic_mapping set status = 'confirmed' where ontology_id = ?", (ontology_id,))
        object_code = conn.execute("select code from business_object where ontology_id = ?", (ontology_id,)).fetchone()[
            "code"
        ]
    # The release gate requires at least one published rule, and that gate is correct: an
    # ontology that decides nothing is not a semantic kernel. So the fixture satisfies it
    # rather than working around it.
    upsert_business_rule(
        platform_db,
        ontology_id,
        "name_required",
        "名称不能为空",
        "validation",
        object_code,
        "name != null",
        "blocking",
        "名称不能为空。",
        "tester",
    )
    publish_ontology(platform_db, ontology_id, "tester")

    derived = derive_ontology_version(platform_db, ontology_id, "0.2.0", "tester")
    assert derived.get("id") or derived["ontology"]["id"]
    assert all(
        derived["copiedCounts"][key] == 0
        for key in ("workflows", "aggregates", "axioms", "eventTypes", "crossSourceLinks", "knowledgeDocuments")
    )


# -- Rule columns that decide evaluation --


def test_rule_columns_that_change_evaluation_are_carried_forward(published) -> None:
    """These five were dropped, and losing them changes verdicts rather than only metadata.

    `priority` decides evaluation order, the effective dates decide whether a rule applies at
    all, and `depends_on` is read by the engine. A derived version was therefore evaluating
    the same rules differently from the one it came from.
    """
    derived_id = _derive(published)
    with connect(published["platform_db"]) as conn:
        rule = conn.execute(
            "select priority, category, effective_start, effective_end, depends_on"
            " from business_rule where ontology_id = ? limit 1",
            (derived_id,),
        ).fetchone()

    assert rule is not None, "派生版本缺少规则"
    assert int(rule["priority"]) == 7, "priority 丢失会改变规则求值顺序"
    assert rule["category"] == "合规"
    assert str(rule["effective_start"]) == "2026-01-01", "生效期丢失会让规则在不该生效时生效"
    assert str(rule["effective_end"]) == "2026-12-31"
    assert rule["depends_on"] == '["other_rule"]', "depends_on 丢失会改变依赖求值"


def test_the_audit_entry_reports_what_was_copied(published) -> None:
    """ "How much did this derivation carry over" must be answerable after the fact, without
    diffing two ontologies by hand."""
    import json

    derived_id = _derive(published)
    with connect(published["platform_db"]) as conn:
        row = conn.execute(
            "select detail from audit_log where action = 'derive_ontology_version' order by id desc"
        ).fetchone()
    detail = json.loads(row["detail"])
    assert detail["newOntologyId"] == derived_id
    assert detail["workflows"] == 1, "审计未记录复制的工作流数量"
    assert detail["rules"] >= 1


@pytest.fixture
def declared(tmp_path: Path):
    """A published model whose verdict depends on declarations outside the core tables."""
    source = tmp_path / "contracts.sqlite3"
    with sqlite3.connect(source) as conn:
        conn.executescript(
            """
            create table contracts (id integer primary key, amount numeric not null, status text not null);
            insert into contracts values (1, 100, 'active');
            """
        )
    secondary = tmp_path / "erp.sqlite3"
    with sqlite3.connect(secondary) as conn:
        conn.executescript(
            """
            create table accounts (id integer primary key, credit_limit numeric not null);
            create table charges (id integer primary key, account_id integer, amount numeric, status text);
            insert into accounts values (1, 40);
            insert into charges values (11, 1, 25, 'active'), (12, 1, 75, 'cancelled');
            """
        )
    db = tmp_path / "platform.sqlite3"
    initialize_platform_db(db)
    with connect(db) as conn:
        prepare_database(conn)
    primary_source = register_data_source(db, "contracts", "sqlite", str(source))
    erp_source = register_data_source(db, "erp", "sqlite", str(secondary))
    scan_data_source(db, primary_source.id)
    scan_data_source(db, erp_source.id)
    with connect(db) as conn:
        conn.execute("insert into ontology (name, domain, version, status) values ('Versioned', '', '1', 'draft')")
        ontology_id = last_insert_id(conn)
        table_id = conn.execute(
            "select id from source_table where data_source_id = ? and table_name = 'contracts'",
            (primary_source.id,),
        ).fetchone()["id"]
        for code, parent in (("Entity", ""), ("Contract", "Entity")):
            conn.execute(
                "insert into business_object (ontology_id, code, name, source_table_id, parent_object_code)"
                " values (?, ?, ?, ?, ?)",
                (ontology_id, code, code, table_id, parent),
            )
            object_id = last_insert_id(conn)
            conn.execute(
                "insert into semantic_mapping"
                " (ontology_id, mapping_type, source_ref, target_ref, confidence, status)"
                " values (?, 'table_to_object', 'table:contracts', ?, 1, 'confirmed')",
                (ontology_id, f"business_object:{object_id}"),
            )
            for column in conn.execute("select * from source_column where source_table_id = ?", (table_id,)).fetchall():
                conn.execute(
                    "insert into business_attribute (object_id, code, name, data_type, required, source_column_id)"
                    " values (?, ?, ?, 'number', 1, ?)",
                    (object_id, column["column_name"], column["column_name"], column["id"]),
                )
    for code, scope, expression, overrides in (
        ("large_amount", "Entity", "amount > 1000", ""),
        ("positive_amount", "Contract", "amount > 0", "large_amount"),
        ("within_limit", "Contract", "external_total <= erp_credit_limit", ""),
    ):
        upsert_business_rule(
            db,
            ontology_id,
            code,
            code,
            "validation",
            scope,
            expression,
            "blocking",
            code,
            "author",
            overrides=overrides,
        )
    define_aggregate(
        db,
        ontology_id,
        "Contract",
        AggregateSpec(
            name="external_total",
            function="sum",
            target_table="charges",
            target_column="account_id",
            group_column="id",
            value_column="amount",
            exclude_self=True,
            self_column="id",
            filter_column="status",
            filter_value="active",
            target_data_source_id=erp_source.id,
        ),
        description="Active ERP charges",
    )
    declare_cross_source_link(
        db,
        ontology_id,
        CrossSourceLink("erp_account", "Contract", erp_source.id, "accounts", [MatchKey("id", "id")], prefix="erp"),
    )
    declare_axiom(
        db, ontology_id, AxiomSpec("amount_required", "required_attribute", "Contract.amount", note="Required")
    )
    declare_event_type(
        db,
        ontology_id,
        EventType(
            "signed", "Signed", "Contract", category="lifecycle", payload_fields=["signer"], description="Signature"
        ),
    )
    register_value_mapping(db, ontology_id, "contracts", "status", "active", "business_object:1", actor="author")
    reader = create_role(db, "reader", "Reader")
    upsert_permission_policy(db, reader["id"], "Contract", can_write=True)
    upsert_permission_policy(
        db,
        reader["id"],
        "Contract",
        can_write=False,
        filter_expression="amount < 50",
        description="Restricted contracts",
        ontology_id=ontology_id,
    )
    document = ingest_document(
        db,
        ontology_id,
        "Credit policy",
        "Active charges must remain within the credit limit.",
        object_code="Contract",
        rule_code="within_limit",
        actor="author",
    )
    with connect(db) as conn:
        entry_id = conn.execute(
            "select id from knowledge_entry where document_id = ?", (document["documentId"],)
        ).fetchone()["id"]
    review_knowledge_entry(db, entry_id, "confirmed", reviewer="reviewer")
    publish_ontology(db, ontology_id, "publisher")
    return {"db": db, "ontology_id": ontology_id, "document_id": document["documentId"], "entry_id": entry_id}


def test_derived_runtime_preserves_overrides_aggregates_and_cross_source_values(declared) -> None:
    db, source_id = declared["db"], declared["ontology_id"]
    source = assess_instance(db, source_id, "Contract", "1")
    derived = derive_ontology_version(db, source_id, "2", "architect")
    assessment = assess_instance(db, derived["id"], "Contract", "1")
    expected = {rule["ruleCode"]: rule["passed"] for rule in source["ruleResults"]}
    assert expected == {"positive_amount": True, "within_limit": True}
    assert {rule["ruleCode"]: rule["passed"] for rule in assessment["ruleResults"]} == expected
    assert assessment["decision"]["status"] == source["decision"]["status"] == "approved"
    assert list_aggregates(db, derived["id"]) == list_aggregates(db, source_id)
    assert list_cross_source_links(db, derived["id"]) == list_cross_source_links(db, source_id)


def test_derived_axiom_still_blocks_publication_when_the_model_breaks(declared) -> None:
    db = declared["db"]
    derived = derive_ontology_version(db, declared["ontology_id"], "2", "architect")
    assert list_axioms(db, derived["id"]) == list_axioms(db, declared["ontology_id"])
    with connect(db) as conn:
        conn.execute("update semantic_mapping set status = 'confirmed' where ontology_id = ?", (derived["id"],))
        conn.execute(
            "update business_attribute set required = 0 where code = 'amount'"
            " and object_id in (select id from business_object where ontology_id = ? and code = 'Contract')",
            (derived["id"],),
        )
    with pytest.raises(ValueError, match="公理"):
        publish_ontology(db, derived["id"], "publisher")


def test_event_types_are_reusable_without_copying_past_events(declared) -> None:
    db, source_id = declared["db"], declared["ontology_id"]
    record_event(db, source_id, "Contract", "1", "signed", payload={"signer": "original"})
    derived = derive_ontology_version(db, source_id, "2", "architect")
    assert list_event_types(db, derived["id"]) == list_event_types(db, source_id)
    with connect(db) as conn:
        assert (
            conn.execute("select count(*) as n from business_event where ontology_id = ?", (derived["id"],)).fetchone()[
                "n"
            ]
            == 0
        )
    event = record_event(db, derived["id"], "Contract", "1", "signed", payload={"signer": "new"})
    assert event["payload"] == {"signer": "new"}


def test_scoped_permissions_still_override_global_permissions_after_derivation(declared) -> None:
    db, source_id = declared["db"], declared["ontology_id"]
    derived = derive_ontology_version(db, source_id, "2", "architect")
    for ontology_id in (source_id, derived["id"]):
        assert not check_permission(db, "reader", "Contract", "write", ontology_id=ontology_id)["allowed"]
        result = check_permission(db, "reader", "Contract", ontology_id=ontology_id, instance_id="1")
        assert result["filterApplied"] and result["filterEvaluated"]
        assert result["allowed"] is False
    with connect(db) as conn:
        assert conn.execute("select count(*) as n from permission_policy where ontology_id = 0").fetchone()["n"] == 1


def test_knowledge_keeps_anchors_and_review_provenance_but_has_independent_ids(declared) -> None:
    db, source_id = declared["db"], declared["ontology_id"]
    derived = derive_ontology_version(db, source_id, "2", "architect")
    with connect(db) as conn:
        original = load_confirmed_entries(conn, source_id, object_codes=["Contract"])
        copied = load_confirmed_entries(conn, derived["id"], object_codes=["Contract"])
    assert len(copied) == len(original) == 1
    assert copied[0]["id"] != original[0]["id"]
    assert copied[0]["documentId"] != original[0]["documentId"]
    assert {key: value for key, value in copied[0].items() if key not in {"id", "documentId"}} == {
        key: value for key, value in original[0].items() if key not in {"id", "documentId"}
    }
    review_knowledge_entry(db, copied[0]["id"], "rejected", reviewer="new reviewer")
    with connect(db) as conn:
        assert len(load_confirmed_entries(conn, source_id)) == 1
        assert not load_confirmed_entries(conn, derived["id"])


@pytest.mark.parametrize("status", ["pending", "confirmed", "rejected"])
def test_knowledge_review_status_and_document_metadata_are_inherited(declared, status) -> None:
    db = declared["db"]
    source_id = derive_ontology_version(db, declared["ontology_id"], "2", "architect")["id"]
    with connect(db) as conn:
        entry = conn.execute(
            "select id, document_id from knowledge_entry where ontology_id = ?", (source_id,)
        ).fetchone()
    review_knowledge_entry(db, entry["id"], status, reviewer="last reviewer")
    bulk_review_semantic_mappings(db, source_id, "confirmed", "reviewer")
    publish_ontology(db, source_id, "publisher")
    derived = derive_ontology_version(db, source_id, "3", "architect")
    with connect(db) as conn:
        original = dict(
            conn.execute("select * from knowledge_document where id = ?", (entry["document_id"],)).fetchone()
        )
        copied = dict(
            conn.execute("select * from knowledge_document where ontology_id = ?", (derived["id"],)).fetchone()
        )
        original_entry = dict(conn.execute("select * from knowledge_entry where id = ?", (entry["id"],)).fetchone())
        copied_entry = dict(
            conn.execute("select * from knowledge_entry where ontology_id = ?", (derived["id"],)).fetchone()
        )
    assert copied["status"] == copied_entry["status"] == status
    assert {k: v for k, v in copied.items() if k not in {"id", "ontology_id", "created_at"}} == {
        k: v for k, v in original.items() if k not in {"id", "ontology_id", "created_at"}
    }
    assert {k: v for k, v in copied_entry.items() if k not in {"id", "document_id", "ontology_id", "created_at"}} == {
        k: v for k, v in original_entry.items() if k not in {"id", "document_id", "ontology_id", "created_at"}
    }


def test_a_derived_model_can_be_reviewed_published_and_derived_again(declared) -> None:
    db = declared["db"]
    derived = derive_ontology_version(db, declared["ontology_id"], "2", "architect")
    bulk_review_semantic_mappings(db, derived["id"], "confirmed", "reviewer", note="Ready for publication")
    publish_ontology(db, derived["id"], "publisher")
    next_version = derive_ontology_version(db, derived["id"], "3", "architect")
    assert next_version["copiedCounts"] == derived["copiedCounts"]
    assessment = assess_instance(db, next_version["id"], "Contract", "1")
    assert assessment["decision"]["status"] == "approved"
    assert {rule["ruleCode"] for rule in assessment["ruleResults"]} == {"positive_amount", "within_limit"}
    with connect(db) as conn:
        assert len(load_confirmed_entries(conn, next_version["id"], rule_codes=["within_limit"])) == 1


def test_derivation_leaves_instance_history_and_decisions_in_the_source_version(declared) -> None:
    db, source_id = declared["db"], declared["ontology_id"]
    record_attribute_version(db, source_id, "Contract", "1", "amount", 90)
    assess_instance(db, source_id, "Contract", "1")
    derived = derive_ontology_version(db, source_id, "2", "architect")
    with connect(db) as conn:
        for table in ("attribute_version", "decision_record"):
            assert (
                conn.execute(f"select count(*) as n from {table} where ontology_id = ?", (source_id,)).fetchone()["n"]
                > 0
            )
            assert (
                conn.execute(f"select count(*) as n from {table} where ontology_id = ?", (derived["id"],)).fetchone()[
                    "n"
                ]
                == 0
            )


@pytest.mark.parametrize("bulk", [False, True])
def test_derived_value_mappings_preserve_labels_and_machine_readable_evidence_after_review(declared, bulk) -> None:
    db, source_id = declared["db"], declared["ontology_id"]
    derived = derive_ontology_version(db, source_id, "2", "architect")
    assert not load_value_mappings(db, derived["id"])
    with connect(db) as conn:
        mapping = conn.execute(
            "select * from semantic_mapping where ontology_id = ? and mapping_type = 'value_to_state'",
            (derived["id"],),
        ).fetchone()
    assert mapping["target_ref"] == "business_object:1", "A semantic state label is not a model element ID."
    assert json.loads(mapping["evidence"])["sourceValue"] == "active"
    if bulk:
        bulk_review_semantic_mappings(db, derived["id"], "confirmed", "reviewer", note="Checked the new version")
    else:
        review_semantic_mapping(db, mapping["id"], "confirmed", "reviewer", note="Checked the new version")
    assert load_value_mappings(db, derived["id"]) == load_value_mappings(db, source_id)


def test_copy_counts_are_auditable_and_returned_to_the_caller(declared) -> None:
    derived = derive_ontology_version(declared["db"], declared["ontology_id"], "2", "architect")
    with connect(declared["db"]) as conn:
        audit = conn.execute(
            "select actor, detail from audit_log where action = 'derive_ontology_version' order by id desc"
        ).fetchone()
    detail = json.loads(audit["detail"])
    assert audit["actor"] == "architect"
    for key, expected in {
        "aggregates": 1,
        "axioms": 1,
        "eventTypes": 1,
        "crossSourceLinks": 1,
        "permissionPolicies": 1,
        "knowledgeDocuments": 1,
        "knowledgeEntries": 1,
    }.items():
        assert detail[key] == derived["copiedCounts"][key] == expected


@pytest.mark.parametrize("table", ["ontology_axiom", "knowledge_entry"])
def test_failed_declaration_copy_rolls_back_the_entire_new_version(declared, table) -> None:
    db = declared["db"]
    with connect(db) as conn:
        conn.execute(
            f"create trigger refuse_copied_declaration before insert on {table}"
            f" when new.ontology_id != {int(declared['ontology_id'])}"
            " begin select raise(abort, 'declaration copy rejected'); end"
        )
    with pytest.raises(sqlite3.IntegrityError, match="declaration copy rejected"):
        derive_ontology_version(db, declared["ontology_id"], "2", "architect")
    with connect(db) as conn:
        assert conn.execute("select count(*) as n from ontology where version = '2'").fetchone()["n"] == 0
        assert (
            conn.execute("select count(*) as n from audit_log where action = 'derive_ontology_version'").fetchone()["n"]
            == 0
        )
        assert conn.execute("pragma foreign_key_check").fetchall() == []


def test_every_ontology_scoped_table_has_an_explicit_derivation_policy(declared) -> None:
    """A new model table must make an explicit choice before derivation can forget it."""
    declarations = {
        "business_object",
        "business_relation",
        "business_rule",
        "business_value_type",
        "business_metric",
        "business_operation",
        "semantic_mapping",
        "workflow_definition",
        "cross_object_aggregate",
        "cross_source_link",
        "ontology_axiom",
        "business_event_type",
        "permission_policy",
        "knowledge_document",
        "knowledge_entry",
    }
    observations = {"analytics_bookmark", "attribute_version", "business_event", "decision_record", "conversation"}
    with connect(declared["db"]) as conn:
        tables = conn.execute("select name from sqlite_master where type = 'table'").fetchall()
        scoped = {
            table["name"]
            for table in tables
            if any(
                column["name"] == "ontology_id"
                for column in conn.execute(f'pragma table_info("{table["name"]}")').fetchall()
            )
        }
    assert scoped == declarations | observations


def test_mapping_ids_are_remapped_once_without_prefix_or_cascade_corruption(tmp_path: Path) -> None:
    db = tmp_path / "platform.sqlite3"
    initialize_platform_db(db)
    with connect(db) as conn:
        prepare_database(conn)
        conn.execute("insert into ontology (name, domain, version, status) values ('IDs', '', '1', 'published')")
        source_id = last_insert_id(conn)
        # The old IDs share prefixes. Replacing sequentially would replace the
        # `:1` prefix of `:10` and `:11`.
        for object_id in (1, 10, 11):
            conn.execute(
                "insert into business_object (id, ontology_id, code, name) values (?, ?, ?, ?)",
                (object_id, source_id, f"Object{object_id}", f"Object{object_id}"),
            )
            conn.execute(
                "insert into business_attribute (id, object_id, code, name, data_type)"
                " values (?, ?, 'amount', 'Amount', 'number')",
                (object_id, object_id),
            )
            conn.execute(
                "insert into semantic_mapping"
                " (ontology_id, mapping_type, source_ref, target_ref, confidence, status, reviewer, reviewed_at)"
                " values (?, 'column_to_attribute', ?, ?, 1, 'confirmed', 'reviewer', current_timestamp)",
                (source_id, f"source:{object_id}", f"business_object:{object_id}.attribute:{object_id}"),
            )
    derived = derive_ontology_version(db, source_id, "2", "architect")
    with connect(db) as conn:
        mappings = conn.execute(
            "select m.*, o.code as object_code, a.id as attribute_id, o.id as object_id"
            " from semantic_mapping m"
            " join business_object o on o.ontology_id = m.ontology_id"
            " join business_attribute a on a.object_id = o.id"
            " where m.ontology_id = ? and m.source_ref = 'source:' || substr(o.code, 7)",
            (derived["id"],),
        ).fetchall()
        assert len(mappings) == 3
        for mapping in mappings:
            assert mapping["target_ref"] == (
                f"business_object:{mapping['object_id']}.attribute:{mapping['attribute_id']}"
            )
            assert mapping["status"] == "pending"
            assert mapping["reviewer"] == "" and mapping["reviewed_at"] is None


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("business_object:1", "business_object:10"),
        ("business_object:10", "business_object:20"),
        ("business_object:100", "business_object:100"),
        ("business_object:1.attribute:1", "business_object:10.attribute:10"),
        ("business_object:10.attribute:10", "business_object:20.attribute:20"),
        ("business_object:1.attribute:100", "business_object:10.attribute:100"),
        ("label business_object:1", "label business_object:1"),
    ],
)
def test_complete_reference_tokens_are_not_replaced_again(target: str, expected: str) -> None:
    assert _remap_mapping_target(target, {1: 10, 10: 20}, {1: 10, 10: 20}) == expected
