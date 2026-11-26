"""A selected review cannot approve unseen mappings or overwrite another review."""

from __future__ import annotations

import importlib
import json
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from ontology_platform.auth import create_user
from ontology_platform.bootstrap import prepare_database
from ontology_platform.database import connect, initialize_platform_db
from ontology_platform.governance import (
    MappingReviewError,
    bulk_review_semantic_mappings,
    list_semantic_mappings,
)


@pytest.fixture
def model(tmp_path):
    db = tmp_path / "platform.sqlite3"
    initialize_platform_db(db)
    with connect(db) as conn:
        prepare_database(conn)
        conn.execute("insert into ontology(name, domain, version, status) values('Sales', 'sales', '1', 'draft')")
        conn.execute("insert into ontology(name, domain, version, status) values('Other', 'sales', '1', 'draft')")
        conn.executemany(
            "insert into semantic_mapping(ontology_id, mapping_type, source_ref, target_ref, confidence, status, evidence)"
            " values(?, 'value_to_state', ?, 'Active', 0.9, ?, ?)",
            [
                (1, "orders.status", "pending", '{"sourceValue":"A"}'),
                (1, "orders.kind", "pending", "Matched by column name"),
                (1, "orders.confirmed", "confirmed", "Reviewed already"),
                (1, "orders.rejected", "rejected", "Not a match"),
                (2, "other.status", "pending", "Another ontology"),
            ],
        )
    return db


def snapshot(db):
    with connect(db) as conn:
        return [dict(row) for row in conn.execute("select * from semantic_mapping order by id")], [
            dict(row) for row in conn.execute("select * from audit_log order by id")
        ]


def review(db, ids, status="confirmed", note=""):
    return bulk_review_semantic_mappings(db, 1, status, "expert", note, mapping_ids=ids)


def test_selection_updates_only_the_chosen_rows_with_json_evidence_and_explicit_audit(model):
    before, _ = snapshot(model)
    result = review(model, [1], note="Checked against source schema")
    assert result == {"ontologyId": 1, "status": "confirmed", "reviewedCount": 1}
    after, audits = snapshot(model)
    assert after[1:] == before[1:]
    assert after[0]["status"] == "confirmed"
    assert after[0]["reviewer"] == "expert"
    assert after[0]["reviewed_at"]
    assert json.loads(after[0]["evidence"]) == {"sourceValue": "A", "reviewNotes": ["Checked against source schema"]}
    assert audits[-1]["actor"] == "expert"
    assert json.loads(audits[-1]["detail"]) == {
        "status": "confirmed",
        "count": 1,
        "note": "Checked against source schema",
        "scope": "selection",
        "mappingIds": [1],
    }


def test_selection_can_reject_several_pending_rows_without_changing_existing_reviews(model):
    before, _ = snapshot(model)
    result = review(model, [2, 1], status="rejected", note="Wrong target")
    after, audits = snapshot(model)
    assert result["reviewedCount"] == 2
    assert all(row["status"] == "rejected" for row in after[:2])
    assert after[2:] == before[2:]
    assert json.loads(audits[-1]["detail"])["mappingIds"] == [1, 2]
    assert "审核意见：Wrong target" in after[1]["evidence"]


@pytest.mark.parametrize("ids", [[], [1, 1], [0], [-1], [True], ["1"], [1.0], [2**63], list(range(1, 202))])
def test_invalid_selection_is_refused_without_any_write(model, ids):
    before = snapshot(model)
    with pytest.raises(MappingReviewError, match="不重复的有效映射") as caught:
        review(model, ids)
    assert caught.value.status == 400
    assert snapshot(model) == before


@pytest.mark.parametrize("ids", [[1, 5], [1, 999999]])
def test_foreign_or_missing_selection_is_an_atomic_conflict_without_disclosing_foreign_data(model, ids):
    before = snapshot(model)
    with pytest.raises(MappingReviewError, match="不存在或不属于当前本体") as caught:
        review(model, ids)
    assert caught.value.status == 409
    assert "Another ontology" not in str(caught.value)
    assert snapshot(model) == before


@pytest.mark.parametrize("ids", [[1, 3], [1, 4]])
def test_already_reviewed_selection_does_not_overwrite_a_decision_or_partially_review(model, ids):
    before = snapshot(model)
    with pytest.raises(MappingReviewError, match="已被审核") as caught:
        review(model, ids)
    assert caught.value.status == 409
    assert snapshot(model) == before


def test_largest_selection_reviews_two_hundred_rows_and_keeps_unselected_rows_pending(model):
    with connect(model) as conn:
        conn.executemany(
            "insert into semantic_mapping(ontology_id, mapping_type, source_ref, target_ref, confidence, status)"
            " values(1, 'value_to_state', ?, 'Active', 0.9, 'pending')",
            [(f"orders.extra_{index}",) for index in range(200)],
        )
    result = review(model, list(range(6, 206)))
    rows, audits = snapshot(model)
    assert result["reviewedCount"] == 200
    assert rows[0]["status"] == rows[1]["status"] == "pending"
    assert all(row["status"] == "confirmed" for row in rows[5:])
    assert json.loads(audits[-1]["detail"])["mappingIds"] == list(range(6, 206))


def test_omitting_the_selection_keeps_the_existing_all_pending_contract(model):
    result = bulk_review_semantic_mappings(model, 1, "confirmed", "expert")
    rows, audits = snapshot(model)
    assert result["reviewedCount"] == 2
    assert [row["status"] for row in rows] == ["confirmed", "confirmed", "confirmed", "rejected", "pending"]
    assert json.loads(audits[-1]["detail"])["scope"] == "all_pending"


@pytest.mark.parametrize("status", ["published", "deprecated"])
def test_selection_cannot_review_a_frozen_version(model, status):
    with connect(model) as conn:
        conn.execute("update ontology set status = ? where id = 1", (status,))
    before = snapshot(model)
    with pytest.raises(ValueError, match="不可直接审核"):
        review(model, [1])
    assert snapshot(model) == before


def test_a_failure_mid_selection_rolls_back_rows_and_audit(model):
    with connect(model) as conn:
        conn.execute(
            "create trigger refuse_second before update on semantic_mapping when new.id = 2"
            " begin select raise(abort, 'review refused'); end"
        )
    before = snapshot(model)
    with pytest.raises(sqlite3.IntegrityError, match="review refused"):
        review(model, [1, 2])
    assert snapshot(model) == before


def test_pending_filter_and_pagination_advance_as_selected_mappings_are_reviewed(model):
    first = list_semantic_mappings(model, 1, "pending", limit=1, offset=0)
    assert first["pagination"]["total"] == 2
    review(model, [first["items"][0]["id"]])
    remaining = list_semantic_mappings(model, 1, "pending", limit=1, offset=0)
    assert remaining["pagination"]["total"] == 1
    assert remaining["items"][0]["id"] == 2
    assert remaining["items"][0]["evidence"] == "Matched by column name"


def test_a_competing_reviewer_commits_before_the_selection_obtains_its_write_lock(model):
    """Actual SQLite connections: the selection must see the committed competing review."""
    started = threading.Event()
    with ThreadPoolExecutor(max_workers=1) as executor:
        with connect(model) as conn:
            conn.execute("update ontology set status = status where id = 1")
            conn.execute("update semantic_mapping set status = 'rejected', reviewer = 'other' where id = 1")

            def selected_review():
                started.set()
                return review(model, [1, 2])

            future = executor.submit(selected_review)
            assert started.wait(2)
            assert not future.done()
        with pytest.raises(MappingReviewError, match="已被审核"):
            future.result(timeout=5)
    rows, audits = snapshot(model)
    assert rows[0]["status"] == "rejected"
    assert rows[0]["reviewer"] == "other"
    assert rows[1]["status"] == "pending"
    assert audits == []


@pytest.fixture
def client(model, monkeypatch):
    import ontology_platform.api as api
    import ontology_platform.database as database

    monkeypatch.delenv("ONTOLOGY_AUTH_DISABLED", raising=False)
    monkeypatch.setenv("ONTOLOGY_ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ONTOLOGY_ADMIN_PASSWORD", "mapping-review-password")
    monkeypatch.setattr(database, "_platform_adapter", None)
    monkeypatch.setattr(database, "DEFAULT_PLATFORM_DB", model)
    api = importlib.reload(api)
    monkeypatch.setattr(api, "DEFAULT_PLATFORM_DB", model)
    with TestClient(api.app) as result:
        create_user(model, "expert", "mapping-review-password", role_code="business_expert")
        create_user(model, "engineer", "mapping-review-password", role_code="ontology_engineer")
        yield result
    database._platform_adapter = None


def headers(client, username="expert"):
    token = client.post("/auth/login", json={"username": username, "password": "mapping-review-password"}).json()[
        "token"
    ]
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.parametrize("prefix", ["", "/v1", "/api"])
def test_http_selection_obeys_review_capability_and_credits_the_authenticated_actor(model, client, prefix):
    path = f"{prefix}/ontologies/1/mappings/review"
    body = {"status": "confirmed", "mappingIds": [1], "note": "Verified", "reviewer": "forged"}
    assert client.post(path, json=body).status_code == 401
    assert client.post(path, json=body, headers=headers(client, "engineer")).status_code == 403
    response = client.post(path, json=body, headers=headers(client))
    assert response.status_code == 200, response.text
    assert response.json()["reviewedCount"] == 1
    rows, audits = snapshot(model)
    assert rows[0]["reviewer"] == audits[-1]["actor"] == "expert"
    assert rows[1]["status"] == "pending"


@pytest.mark.parametrize("ids", [[1, 3], [1, 5], [1, 999999]])
def test_http_conflict_has_a_stable_translatable_code_and_leaves_data_intact(model, client, ids):
    auth = headers(client)
    before = snapshot(model)
    response = client.post(
        "/ontologies/1/mappings/review",
        headers=auth,
        json={"status": "confirmed", "mappingIds": ids},
    )
    assert response.status_code == 409
    assert response.json()["code"] in {"mapping_review_selection_missing", "mapping_review_selection_stale"}
    assert snapshot(model) == before


@pytest.mark.parametrize("ids", [[], [True], ["1"], list(range(201))])
def test_http_malformed_selection_is_not_coerced_or_broadened_to_all_pending(model, client, ids):
    auth = headers(client)
    before = snapshot(model)
    response = client.post(
        "/ontologies/1/mappings/review",
        headers=auth,
        json={"status": "confirmed", "mappingIds": ids},
    )
    assert response.status_code == 422
    assert snapshot(model) == before


@pytest.mark.parametrize("ids", [[0], [-1], [1, 1], [2**63]])
def test_http_invalid_identifiers_have_a_stable_code_without_database_writes(model, client, ids):
    auth = headers(client)
    before = snapshot(model)
    response = client.post(
        "/ontologies/1/mappings/review",
        headers=auth,
        json={"status": "confirmed", "mappingIds": ids},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "mapping_review_selection_invalid"
    assert snapshot(model) == before
