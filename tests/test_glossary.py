"""Business wording: the names people use, resolved to the objects we modelled."""

from __future__ import annotations

import importlib

import pytest
from fastapi.testclient import TestClient
from ontology_platform.bootstrap import prepare_database
from ontology_platform.database import connect, initialize_platform_db
from ontology_platform.glossary import (
    GlossaryError,
    create_term,
    delete_term,
    list_terms,
    preview,
    update_term,
)
from ontology_platform.natural_language import _extract_instance_hint, query_natural_language
from ontology_platform.vocabulary import load_vocabulary

PASSWORD = "glossary-test-password"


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
        contract_table = conn.execute("select id from source_table where table_name = 'contract'").fetchone()["id"]
        conn.execute(
            "insert into source_table (data_source_id, table_name, row_count, primary_key)"
            " values (?, 'party', 3, 'id')",
            (source_id,),
        )
        party_table = conn.execute("select id from source_table where table_name = 'party'").fetchone()["id"]
        conn.execute(
            "insert into ontology (name, domain, version, status) values ('销售合同', '销售', '1.0.0', 'draft')"
        )
        ontology_id = conn.execute("select id from ontology where name = '销售合同'").fetchone()["id"]
        conn.execute(
            "insert into business_object (ontology_id, code, name, source_table_id) values (?, 'contract', '合同', ?)",
            (ontology_id, contract_table),
        )
        conn.execute(
            "insert into business_object (ontology_id, code, name, source_table_id) values (?, 'party', '客户', ?)",
            (ontology_id, party_table),
        )
        conn.commit()
    return {"path": path, "ontology_id": int(ontology_id)}


def test_registered_alias_resolves_a_question_and_an_instance_label(platform):
    path, ontology_id = platform["path"], platform["ontology_id"]
    term = create_term(
        path,
        ontology_id,
        object_code="contract",
        term="契约",
        kind="synonym",
        weight=200,
        actor="admin",
    )
    assert term["objectCode"] == "contract"
    assert term["objectName"] == "合同"
    assert term["dataSourceName"] == "合同库"

    vocabulary = load_vocabulary(path, ontology_id=ontology_id)
    match = vocabulary.detect_match("这份契约什么时候到期？")
    assert match is not None
    assert match[0].code == "contract"
    assert match[1] == "alias"
    assert match[2] == "契约"
    assert _extract_instance_hint("契约 #12 的金额是多少", vocabulary) == "12"

    result = preview(path, ontology_id, "这份契约什么时候到期？")
    assert result == {
        "query": "这份契约什么时候到期？",
        "matched": True,
        "objectCode": "contract",
        "objectName": "合同",
        "matchedBy": "alias",
        "matchedTerm": "契约",
    }


def test_preview_does_not_pretend_a_default_object_matched(platform):
    result = preview(platform["path"], platform["ontology_id"], "今天天气怎么样")
    assert result["matched"] is False
    assert result["objectCode"] == ""


def test_natural_language_routing_uses_the_registered_alias(platform):
    path, ontology_id = platform["path"], platform["ontology_id"]
    create_term(path, ontology_id, object_code="contract", term="契约")
    answer = query_natural_language(path, "契约有哪些业务规则？", ontology_id=ontology_id, use_model=False)
    assert answer["resolved"]["objectCode"] == "contract"
    assert answer["intent"] == "knowledge_overview"


def test_term_cannot_take_another_objects_canonical_name(platform):
    with pytest.raises(GlossaryError, match="冲突") as caught:
        create_term(
            platform["path"],
            platform["ontology_id"],
            object_code="contract",
            term="客户",
        )
    assert caught.value.status == 409


def test_duplicate_term_is_refused_case_insensitively(platform):
    create_term(platform["path"], platform["ontology_id"], object_code="contract", term="Contract")
    with pytest.raises(GlossaryError, match="已登记") as caught:
        create_term(platform["path"], platform["ontology_id"], object_code="contract", term="contract ")
    assert caught.value.status == 409


def test_disabled_term_stops_matching_without_losing_the_record(platform):
    path, ontology_id = platform["path"], platform["ontology_id"]
    term = create_term(path, ontology_id, object_code="contract", term="契约")
    updated = update_term(path, ontology_id, term["id"], status="disabled", actor="admin")
    assert updated["status"] == "disabled"
    assert load_vocabulary(path, ontology_id=ontology_id).detect("这份契约") is None
    listed = list_terms(path, ontology_id, status="disabled")["items"]
    assert [item["term"] for item in listed] == ["契约"]


def test_term_update_and_delete_are_audited(platform):
    path, ontology_id = platform["path"], platform["ontology_id"]
    term = create_term(path, ontology_id, object_code="contract", term="契约", actor="admin")
    update_term(path, ontology_id, term["id"], term="合同契约", weight=300, actor="admin")
    delete_term(path, ontology_id, term["id"], actor="admin")
    with connect(path) as conn:
        actions = [
            row["action"]
            for row in conn.execute(
                "select action from audit_log where target_type = 'glossary_term' order by id"
            ).fetchall()
        ]
    assert actions == ["create_glossary_term", "update_glossary_term", "delete_glossary_term"]


def test_terms_are_scoped_to_the_data_source_behind_the_ontology(platform):
    path, ontology_id = platform["path"], platform["ontology_id"]
    with connect(path) as conn:
        conn.execute(
            "insert into data_source (name, domain, source_type, connection_uri)"
            " values ('另一套合同库', '销售', 'sqlite', '/tmp/other.sqlite3')"
        )
        other_source = conn.execute("select id from data_source where name = '另一套合同库'").fetchone()["id"]
        conn.execute(
            "insert into source_table (data_source_id, table_name, row_count, primary_key)"
            " values (?, 'contract', 1, 'id')",
            (other_source,),
        )
        other_table = conn.execute("select id from source_table where data_source_id = ?", (other_source,)).fetchone()[
            "id"
        ]
        conn.execute(
            "insert into ontology (name, domain, version, status) values ('另一套销售合同', '销售', '1.0.0', 'draft')"
        )
        other_ontology = conn.execute("select id from ontology where name = '另一套销售合同'").fetchone()["id"]
        conn.execute(
            "insert into business_object (ontology_id, code, name, source_table_id) values (?, 'contract', '合同', ?)",
            (other_ontology, other_table),
        )
        conn.commit()
    create_term(path, ontology_id, object_code="contract", term="契约")
    assert list_terms(path, int(other_ontology))["items"] == []


@pytest.fixture
def client(platform, monkeypatch):
    import ontology_platform.api as api
    import ontology_platform.database as database
    from ontology_platform.auth import create_user

    monkeypatch.delenv("ONTOLOGY_AUTH_DISABLED", raising=False)
    monkeypatch.setenv("ONTOLOGY_ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ONTOLOGY_ADMIN_PASSWORD", PASSWORD)
    monkeypatch.setattr(database, "_platform_adapter", None)
    monkeypatch.setattr(database, "DEFAULT_PLATFORM_DB", platform["path"])
    api = importlib.reload(api)
    monkeypatch.setattr(api, "DEFAULT_PLATFORM_DB", platform["path"])
    with TestClient(api.app) as result:
        create_user(platform["path"], "reader", PASSWORD, role_code="analyst")
        result.platform_db = platform["path"]  # type: ignore[attr-defined]
        result.ontology_id = platform["ontology_id"]  # type: ignore[attr-defined]
        yield result
    database._platform_adapter = None


def _login(client: TestClient, username: str) -> dict[str, str]:
    response = client.post("/auth/login", json={"username": username, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


def test_glossary_api_requires_write_for_changes_and_allows_reader_preview(client):
    admin = _login(client, "admin")
    reader = _login(client, "reader")
    ontology_id = client.ontology_id  # type: ignore[attr-defined]
    created = client.post(
        f"/ontologies/{ontology_id}/glossary",
        headers=admin,
        json={"objectCode": "contract", "term": "契约", "kind": "synonym", "weight": 200},
    )
    assert created.status_code == 201, created.text
    assert created.json()["term"] == "契约"

    listed = client.get(f"/ontologies/{ontology_id}/glossary", headers=reader)
    assert listed.status_code == 200
    assert [item["term"] for item in listed.json()["items"]] == ["契约"]

    denied = client.post(
        f"/ontologies/{ontology_id}/glossary",
        headers=reader,
        json={"objectCode": "contract", "term": "合同书"},
    )
    assert denied.status_code == 403

    hit = client.get(
        f"/ontologies/{ontology_id}/glossary/preview",
        headers=reader,
        params={"q": "这份契约什么时候到期"},
    )
    assert hit.status_code == 200
    assert hit.json()["objectCode"] == "contract"
    assert hit.json()["matchedBy"] == "alias"

    term_id = created.json()["id"]
    updated = client.put(
        f"/ontologies/{ontology_id}/glossary/{term_id}",
        headers=admin,
        json={"term": "合同契约", "status": "disabled"},
    )
    assert updated.status_code == 200
    assert updated.json()["status"] == "disabled"
    assert (
        client.delete(
            f"/ontologies/{ontology_id}/glossary/{term_id}",
            headers=admin,
        ).json()["deleted"]
        is True
    )
    with connect(client.platform_db) as conn:  # type: ignore[attr-defined]
        assert conn.execute("select count(*) from glossary_term").fetchone()[0] == 0
        audit = conn.execute(
            "select actor from audit_log where action = 'delete_glossary_term' order by id desc limit 1"
        ).fetchone()
    assert audit["actor"] == "admin"
