"""Service credentials: hashed at rest, role-bound, expiring and independently revocable."""

from __future__ import annotations

import hashlib
import importlib
import json
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from ontology_platform.auth import (
    API_KEY_PREFIX,
    ApiKeyError,
    AuthenticationError,
    Principal,
    create_api_key,
    format_moment,
    list_api_keys,
    resolve_principal,
    revoke_api_key,
    utc_now,
)
from ontology_platform.bootstrap import prepare_database
from ontology_platform.cli import main
from ontology_platform.database import connect, initialize_platform_db

PASSWORD = "api-key-test-password"


@pytest.fixture
def platform(tmp_path):
    path = tmp_path / "platform.sqlite3"
    initialize_platform_db(path)
    with connect(path) as conn:
        prepare_database(conn)
    return path


def test_creation_returns_the_secret_once_and_stores_only_its_digest(platform):
    created = create_api_key(platform, "ci-release", "ontology_engineer", expires_days=90, actor="admin")
    assert created["key"].startswith(API_KEY_PREFIX)
    assert len(created["key"]) > 40
    assert created["keyPrefix"] == created["key"][:12]
    assert created["roleCode"] == "ontology_engineer"
    assert created["capabilities"] == ["governance:publish", "platform:read", "platform:write"]
    assert created["status"] == "active"
    assert created["createdBy"] == "admin"

    listed = list_api_keys(platform)
    assert len(listed) == 1
    assert "key" not in listed[0]
    assert "keyHash" not in listed[0]
    assert listed[0]["keyPrefix"] == created["keyPrefix"]

    with connect(platform) as conn:
        row = conn.execute("select * from platform_api_key").fetchone()
        audits = conn.execute("select actor, action, detail from audit_log where action = 'create_api_key'").fetchall()
    assert row["key_hash"] == hashlib.sha256(created["key"].encode()).hexdigest()
    assert row["key_hash"] != created["key"]
    assert created["key"] not in row["key_hash"]
    assert audits[0]["actor"] == "admin"
    assert created["key"] not in audits[0]["detail"]
    assert json.loads(audits[0]["detail"])["roleCode"] == "ontology_engineer"


def test_listing_and_revocation_never_reveal_or_restore_the_secret(platform):
    first = create_api_key(platform, "first", "analyst", actor="admin")
    second = create_api_key(platform, "second", "operator", actor="admin")
    revoked = revoke_api_key(platform, first["id"], "admin")
    assert revoked["status"] == "revoked"
    assert revoked["revoked"] is True
    assert all("key" not in item for item in list_api_keys(platform))

    with connect(platform) as conn:
        audits = conn.execute(
            "select actor, action, detail from audit_log where target_type = 'platform_api_key' order by id"
        ).fetchall()
    assert [row["action"] for row in audits] == ["create_api_key", "create_api_key", "revoke_api_key"]
    assert json.loads(audits[-1]["detail"]) == {"name": "first"}
    assert first["key"] not in json.dumps([dict(row) for row in audits])
    assert second["id"] != first["id"]

    # Revocation is idempotent; a repeated DELETE is not an error and does not forge another audit row.
    revoke_api_key(platform, first["id"], "admin")
    with connect(platform) as conn:
        assert conn.execute("select count(*) from audit_log where action = 'revoke_api_key'").fetchone()[0] == 1


@pytest.mark.parametrize(
    ("name", "role", "days"),
    [
        ("", "analyst", 30),
        ("   ", "analyst", 30),
        ("bad\nname", "analyst", 30),
        ("x" * 101, "analyst", 30),
        ("valid", "unknown", 30),
        ("valid", "analyst", 0),
        ("valid", "analyst", 3651),
        ("valid", "analyst", 1.5),
        ("valid", "analyst", True),
    ],
)
def test_invalid_api_key_definitions_are_refused_without_rows(platform, name, role, days):
    with pytest.raises(ApiKeyError):
        create_api_key(platform, name, role, expires_days=days)
    assert list_api_keys(platform) == []


def test_duplicate_name_and_missing_key_have_stable_statuses(platform):
    create_api_key(platform, "duplicate", "analyst")
    with pytest.raises(ApiKeyError, match="名称已存在") as caught:
        create_api_key(platform, "duplicate", "operator")
    assert caught.value.status == 409
    with pytest.raises(ApiKeyError, match="不存在") as caught:
        revoke_api_key(platform, 99999, "admin")
    assert caught.value.status == 404


def test_api_key_authentication_uses_the_role_and_tracks_last_use(platform):
    created = create_api_key(platform, "sync", "analyst", actor="admin")
    principal = resolve_principal(platform, created["key"])
    assert isinstance(principal, Principal)
    assert principal.username == "api-key:sync"
    assert principal.actor == "api-key:sync"
    assert principal.role_code == "analyst"
    assert principal.credential_type == "api_key"
    assert principal.capabilities == frozenset({"platform:read"})
    with connect(platform) as conn:
        assert conn.execute("select last_used_at from platform_api_key").fetchone()["last_used_at"]


def test_invalid_revoked_expired_and_unknown_role_keys_are_refused(platform):
    with pytest.raises(AuthenticationError, match="无效"):
        resolve_principal(platform, f"{API_KEY_PREFIX}not-a-real-key")

    revoked = create_api_key(platform, "revoked", "analyst")
    revoke_api_key(platform, revoked["id"], "admin")
    with pytest.raises(AuthenticationError, match="失效"):
        resolve_principal(platform, revoked["key"])

    expired = create_api_key(platform, "expired", "analyst")
    with connect(platform) as conn:
        conn.execute(
            "update platform_api_key set expires_at = ? where id = ?",
            (format_moment(utc_now() - timedelta(seconds=1)), expired["id"]),
        )
    with pytest.raises(AuthenticationError, match="过期"):
        resolve_principal(platform, expired["key"])

    unknown = create_api_key(platform, "unknown-role", "analyst")
    with connect(platform) as conn:
        conn.execute("update platform_api_key set role_code = 'removed_role' where id = ?", (unknown["id"],))
    with pytest.raises(AuthenticationError, match="角色"):
        resolve_principal(platform, unknown["key"])


@pytest.fixture
def client(platform, monkeypatch):
    import ontology_platform.api as api
    import ontology_platform.database as database
    from ontology_platform.auth import create_user

    monkeypatch.delenv("ONTOLOGY_AUTH_DISABLED", raising=False)
    monkeypatch.setenv("ONTOLOGY_ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ONTOLOGY_ADMIN_PASSWORD", PASSWORD)
    monkeypatch.setattr(database, "_platform_adapter", None)
    monkeypatch.setattr(database, "DEFAULT_PLATFORM_DB", platform)
    api = importlib.reload(api)
    monkeypatch.setattr(api, "DEFAULT_PLATFORM_DB", platform)
    with TestClient(api.app) as result:
        create_user(platform, "expert", PASSWORD, role_code="business_expert")
        create_user(platform, "reader", PASSWORD, role_code="analyst")
        result.platform_db = platform  # type: ignore[attr-defined]
        yield result
    database._platform_adapter = None


def login(client: TestClient, username: str) -> dict[str, str]:
    response = client.post("/auth/login", json={"username": username, "password": PASSWORD})
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['token']}"}


@pytest.mark.parametrize("prefix", ["", "/v1", "/api"])
def test_http_key_management_is_admin_only_and_shows_the_secret_once(client, prefix):
    reader = login(client, "reader")
    assert client.get(f"{prefix}/auth/api-keys", headers=reader).status_code == 403
    assert (
        client.post(
            f"{prefix}/auth/api-keys", headers=reader, json={"name": "forbidden", "roleCode": "analyst"}
        ).status_code
        == 403
    )

    admin = login(client, "admin")
    created = client.post(
        f"{prefix}/auth/api-keys",
        headers=admin,
        json={"name": "ci-release", "roleCode": "ontology_engineer", "expiresDays": 30},
    )
    assert created.status_code == 201, created.text
    payload = created.json()
    assert payload["key"].startswith(API_KEY_PREFIX)
    assert payload["capabilities"] == ["governance:publish", "platform:read", "platform:write"]

    listed = client.get(f"{prefix}/auth/api-keys", headers=admin)
    assert listed.status_code == 200
    assert listed.json()["roles"] == sorted(
        ["admin", "ontology_engineer", "business_expert", "operator", "analyst", "ai_agent"]
    )
    assert "key" not in listed.json()["items"][0]
    assert "key_hash" not in listed.text and "keyHash" not in listed.text

    own = client.get(f"{prefix}/auth/me", headers={"Authorization": f"Bearer {payload['key']}"})
    assert own.status_code == 200
    assert own.json()["credentialType"] == "api_key"
    assert own.json()["username"] == "api-key:ci-release"
    assert client.get(f"{prefix}/ontologies", headers={"Authorization": f"Bearer {payload['key']}"}).status_code == 200

    # A user session still works independently of the key.
    assert client.get(f"{prefix}/auth/me", headers=admin).status_code == 200


def test_an_api_key_cannot_masquerade_as_a_user_session(client):
    admin = login(client, "admin")
    created = client.post(
        "/auth/api-keys",
        headers=admin,
        json={"name": "no-session", "roleCode": "analyst"},
    ).json()
    key = {"Authorization": f"Bearer {created['key']}"}

    logout = client.post("/auth/logout", headers=key)
    assert logout.status_code == 400
    assert logout.json()["code"] == "api_key_session_only"
    password = client.post(
        "/auth/change-password",
        headers=key,
        json={"currentPassword": PASSWORD, "newPassword": "Different-passw0rd!"},
    )
    assert password.status_code == 400
    assert password.json()["code"] == "api_key_session_only"

    revoke = client.delete(f"/auth/api-keys/{created['id']}", headers=admin)
    assert revoke.status_code == 200
    assert revoke.json()["status"] == "revoked"
    assert client.get("/auth/me", headers=key).status_code == 401


def test_write_capability_is_required_even_for_a_readable_route(client):
    admin = login(client, "admin")
    created = client.post(
        "/auth/api-keys",
        headers=admin,
        json={"name": "reader-only", "roleCode": "analyst"},
    ).json()
    key = {"Authorization": f"Bearer {created['key']}"}
    # The body need not be valid: authorization runs before request validation.
    response = client.post("/ontologies/import-bundle", headers=key, json={})
    assert response.status_code == 403
    assert response.json()["roleCode"] == "analyst"


def test_http_errors_are_named_and_attempts_are_audited_by_the_session_actor(client):
    admin = login(client, "admin")
    duplicate = client.post(
        "/auth/api-keys",
        headers=admin,
        json={"name": "duplicate", "roleCode": "analyst"},
    )
    assert duplicate.status_code == 201
    repeated = client.post(
        "/auth/api-keys",
        headers=admin,
        json={"name": "duplicate", "roleCode": "operator"},
    )
    assert repeated.status_code == 409
    assert repeated.json()["code"] == "api_key_name_exists"
    missing = client.delete("/auth/api-keys/999999", headers=admin)
    assert missing.status_code == 404
    assert missing.json()["code"] == "api_key_not_found"

    with connect(client.platform_db) as conn:  # type: ignore[attr-defined]
        actors = [
            row["actor"]
            for row in conn.execute("select actor from audit_log where action = 'create_api_key' order by id")
        ]
    assert actors == ["admin"]


def test_administrator_resets_a_password_revokes_sessions_and_audits_the_actor(client):
    reader = login(client, "reader")
    admin = login(client, "admin")
    reset = client.post(
        "/auth/users/reader/reset-password",
        headers=admin,
        json={"newPassword": "Replacement-reader-2026!"},
    )
    assert reset.status_code == 200, reset.text
    assert reset.json()["revokedSessions"] == 1
    assert client.get("/auth/me", headers=reader).status_code == 401
    new_login = client.post(
        "/auth/login",
        json={"username": "reader", "password": "Replacement-reader-2026!"},
    )
    assert new_login.status_code == 200
    reader_again = {"Authorization": f"Bearer {new_login.json()['token']}"}

    denied = client.post(
        "/auth/users/expert/reset-password",
        headers=reader_again,
        json={"newPassword": "Not-allowed-2026!"},
    )
    assert denied.status_code == 403
    with connect(client.platform_db) as conn:  # type: ignore[attr-defined]
        audit = conn.execute(
            "select actor from audit_log where action = 'reset_password' order by id desc limit 1"
        ).fetchone()
    assert audit["actor"] == "admin"


def test_administrator_cannot_disable_the_account_they_are_signed_in_with(client):
    admin = login(client, "admin")
    response = client.patch("/auth/users/admin/status", headers=admin, json={"status": "disabled"})
    assert response.status_code == 400
    assert response.json()["code"] == "user_self_disable"
    assert client.get("/auth/me", headers=admin).status_code == 200


def test_administrator_deletes_a_user_and_all_of_their_sessions(client):
    reader = login(client, "reader")
    admin = login(client, "admin")
    deleted = client.delete("/auth/users/reader", headers=admin)
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["deleted"] is True
    assert deleted.json()["revokedSessions"] == 1
    assert client.get("/auth/me", headers=reader).status_code == 401
    assert (
        client.post(
            "/auth/login",
            json={"username": "reader", "password": PASSWORD},
        ).status_code
        == 401
    )
    missing = client.delete("/auth/users/reader", headers=admin)
    assert missing.status_code == 400
    assert missing.json()["code"] == "user_not_found"
    with connect(client.platform_db) as conn:  # type: ignore[attr-defined]
        audit = conn.execute(
            "select actor, detail from audit_log where action = 'delete_user' order by id desc limit 1"
        ).fetchone()
    assert audit["actor"] == "admin"
    assert json.loads(audit["detail"])["roleCode"] == "analyst"


def test_a_user_cannot_delete_their_own_account(client):
    admin = login(client, "admin")
    response = client.delete("/auth/users/admin", headers=admin)
    assert response.status_code == 400
    assert response.json()["code"] == "user_self_delete"
    assert client.get("/auth/me", headers=admin).status_code == 200


def test_an_admin_api_key_cannot_reset_a_persons_password(client):
    admin = login(client, "admin")
    created = client.post(
        "/auth/api-keys",
        headers=admin,
        json={"name": "admin-automation", "roleCode": "admin"},
    ).json()
    key = {"Authorization": f"Bearer {created['key']}"}

    reset = client.post(
        "/auth/users/reader/reset-password",
        headers=key,
        json={"newPassword": "Machine-chosen-2026!"},
    )
    assert reset.status_code == 400
    assert reset.json()["code"] == "api_key_session_only"
    assert (
        client.post(
            "/auth/login",
            json={"username": "reader", "password": PASSWORD},
        ).status_code
        == 200
    )


def test_cli_manages_keys_without_displaying_a_secret_twice(platform, capsys):
    exit_code = main(
        [
            "--platform-db",
            str(platform),
            "api-key-create",
            "release-pipeline",
            "--role",
            "ontology_engineer",
            "--expires-days",
            "30",
            "--actor",
            "release-admin",
        ]
    )
    captured = capsys.readouterr()
    assert exit_code == 0, captured.err
    created = json.loads(captured.out)
    assert created["key"].startswith(API_KEY_PREFIX)
    assert created["roleCode"] == "ontology_engineer"

    exit_code = main(["--platform-db", str(platform), "api-key-list"])
    captured = capsys.readouterr()
    assert exit_code == 0
    listed = json.loads(captured.out)["items"]
    assert len(listed) == 1
    assert "key" not in listed[0]
    assert created["key"] not in captured.out

    exit_code = main(
        [
            "--platform-db",
            str(platform),
            "api-key-revoke",
            str(created["id"]),
            "--actor",
            "release-admin",
        ]
    )
    captured = capsys.readouterr()
    assert exit_code == 0
    assert json.loads(captured.out)["status"] == "revoked"
    with pytest.raises(AuthenticationError, match="失效"):
        resolve_principal(platform, created["key"])

    with connect(platform) as conn:
        actors = [
            row["actor"]
            for row in conn.execute(
                "select actor from audit_log where action in ('create_api_key', 'revoke_api_key') order by id"
            )
        ]
    assert actors == ["release-admin", "release-admin"]


def test_cli_api_key_errors_are_actionable_and_localised(platform, capsys, monkeypatch):
    exit_code = main(
        [
            "--platform-db",
            str(platform),
            "api-key-create",
            "bad-role",
            "--role",
            "missing-role",
        ]
    )
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "角色不受支持" in captured.err
    assert "Traceback" not in captured.err

    monkeypatch.setenv("ONTOLOGY_LANG", "en")
    with pytest.raises(SystemExit) as caught:
        main(["--platform-db", str(platform), "api-key-create", "--help"])
    assert caught.value.code == 0
    assert "Lifetime in days" in capsys.readouterr().out
