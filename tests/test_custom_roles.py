"""Custom permission roles carry the same capability vocabulary as the built-ins."""

from __future__ import annotations

import importlib
import json

import pytest
from fastapi.testclient import TestClient
from ontology_platform.auth import role_capability_map
from ontology_platform.bootstrap import prepare_database
from ontology_platform.database import connect, initialize_platform_db
from ontology_platform.sso import SsoError, declare_group_mapping
from ontology_platform.workflow_permission import list_roles, seed_default_roles_and_policies

PASSWORD = "custom-role-test-password"


@pytest.fixture
def platform(tmp_path):
    path = tmp_path / "platform.sqlite3"
    initialize_platform_db(path)
    with connect(path) as conn:
        prepare_database(conn)
    return path


@pytest.fixture
def client(platform, monkeypatch):
    import ontology_platform.api as api
    import ontology_platform.database as database

    monkeypatch.delenv("ONTOLOGY_AUTH_DISABLED", raising=False)
    monkeypatch.setenv("ONTOLOGY_ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ONTOLOGY_ADMIN_PASSWORD", PASSWORD)
    monkeypatch.setattr(database, "_platform_adapter", None)
    monkeypatch.setattr(database, "DEFAULT_PLATFORM_DB", platform)
    api = importlib.reload(api)
    monkeypatch.setattr(api, "DEFAULT_PLATFORM_DB", platform)
    with TestClient(api.app) as result:
        result.platform_db = platform  # type: ignore[attr-defined]
        yield result
    database._platform_adapter = None


def login(client: TestClient, username: str) -> dict[str, str]:
    response = client.post("/auth/login", json={"username": username, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


def test_a_custom_role_can_be_assigned_to_a_user_and_a_service_key(client):
    admin = login(client, "admin")
    created_role = client.post(
        "/permissions/roles",
        headers=admin,
        json={
            "code": "contract_reviewer",
            "name": "合同复核员",
            "description": "可读合同并执行治理审核",
            "capabilities": ["platform:read", "governance:review"],
        },
    )
    assert created_role.status_code == 200, created_role.text
    assert created_role.json()["capabilities"] == ["governance:review", "platform:read"]
    assert created_role.json()["editable"] is True

    created_user = client.post(
        "/auth/users",
        headers=admin,
        json={
            "username": "reviewer",
            "displayName": "复核员",
            "password": PASSWORD,
            "roleCode": "contract_reviewer",
        },
    )
    assert created_user.status_code == 200, created_user.text
    assert created_user.json()["capabilities"] == ["governance:review", "platform:read"]

    reviewer = login(client, "reviewer")
    own = client.get("/auth/me", headers=reviewer)
    assert own.status_code == 200
    assert own.json()["roleCode"] == "contract_reviewer"
    assert own.json()["capabilities"] == ["governance:review", "platform:read"]
    assert client.get("/permissions/roles", headers=reviewer).status_code == 403
    # Authorization passes for review and then the missing knowledge entry is a 400. The
    # read-only built-in is refused at the policy layer before the handler can look for it.
    assert (
        client.post(
            "/knowledge/entries/999/review",
            headers=reviewer,
            json={"status": "confirmed"},
        ).status_code
        != 403
    )
    missing_execution = client.post(
        "/tools/logs/999/review",
        headers=reviewer,
        json={"decision": "approved"},
    )
    assert missing_execution.status_code == 400
    assert missing_execution.json()["code"] == "tool_execution_not_found"

    created_key = client.post(
        "/auth/api-keys",
        headers=admin,
        json={"name": "contract-review-bot", "roleCode": "contract_reviewer"},
    )
    assert created_key.status_code == 201, created_key.text
    assert created_key.json()["capabilities"] == ["governance:review", "platform:read"]
    key = {"Authorization": f"Bearer {created_key.json()['key']}"}
    assert client.get("/auth/me", headers=key).json()["roleCode"] == "contract_reviewer"
    assert (
        client.post(
            "/knowledge/entries/999/review",
            headers=key,
            json={"status": "confirmed"},
        ).status_code
        != 403
    )

    listed_users = client.get("/auth/users", headers=admin).json()
    assert "contract_reviewer" in listed_users["roles"]
    listed_keys = client.get("/auth/api-keys", headers=admin).json()
    assert "contract_reviewer" in listed_keys["roles"]
    roles = client.get("/permissions/roles", headers=admin).json()["roles"]
    custom = next(role for role in roles if role["code"] == "contract_reviewer")
    assert custom["capabilities"] == ["governance:review", "platform:read"]
    assert custom["editable"] is True
    analyst = next(role for role in roles if role["code"] == "analyst")
    assert analyst["editable"] is False

    # A capability change is live for existing sessions and service keys; neither has to
    # sign in again to lose a grant the administrator just removed.
    reduced = client.put(
        f"/permissions/roles/{custom['id']}/capabilities",
        headers=admin,
        json={"capabilities": ["platform:read"]},
    )
    assert reduced.status_code == 200, reduced.text
    assert reduced.json()["capabilities"] == ["platform:read"]
    assert client.get("/auth/me", headers=reviewer).json()["capabilities"] == ["platform:read"]
    assert (
        client.post(
            "/knowledge/entries/999/review",
            headers=reviewer,
            json={"status": "confirmed"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/knowledge/entries/999/review",
            headers=key,
            json={"status": "confirmed"},
        ).status_code
        == 403
    )

    with connect(client.platform_db) as conn:  # type: ignore[attr-defined]
        audit = conn.execute(
            "select actor, detail from audit_log where action = 'update_role_capabilities' order by id desc limit 1"
        ).fetchone()
    assert audit["actor"] == "admin"
    assert json.loads(audit["detail"]) == {
        "code": "contract_reviewer",
        "before": ["governance:review", "platform:read"],
        "after": ["platform:read"],
    }

    system = client.put(
        "/permissions/roles/1/capabilities",
        headers=admin,
        json={"capabilities": ["platform:read"]},
    )
    assert system.status_code == 400
    assert system.json()["code"] == "role_system_immutable"


def test_invalid_role_definitions_are_named_and_leave_no_role(client):
    admin = login(client, "admin")

    empty_code = client.post(
        "/permissions/roles",
        headers=admin,
        json={"code": " ", "name": "空编码", "capabilities": ["platform:read"]},
    )
    assert empty_code.status_code == 400
    assert empty_code.json()["code"] == "role_code_required"

    empty_name = client.post(
        "/permissions/roles",
        headers=admin,
        json={"code": "empty_name", "name": " ", "capabilities": ["platform:read"]},
    )
    assert empty_name.status_code == 400
    assert empty_name.json()["code"] == "role_name_required"

    unknown = client.post(
        "/permissions/roles",
        headers=admin,
        json={"code": "unknown_capability", "name": "未知能力", "capabilities": ["platform:root"]},
    )
    assert unknown.status_code == 400
    assert unknown.json()["code"] == "role_capability_unknown"

    empty = client.post(
        "/permissions/roles",
        headers=admin,
        json={"code": "empty_capability", "name": "空能力", "capabilities": []},
    )
    assert empty.status_code == 400
    assert empty.json()["code"] == "role_capability_required"

    created = client.post(
        "/permissions/roles",
        headers=admin,
        json={"code": "duplicate_role", "name": "重复角色", "capabilities": ["platform:read"]},
    )
    assert created.status_code == 200
    duplicate = client.post(
        "/permissions/roles",
        headers=admin,
        json={"code": "duplicate_role", "name": "另一个", "capabilities": ["platform:read"]},
    )
    assert duplicate.status_code == 400
    assert duplicate.json()["code"] == "role_exists"

    codes = {role["code"] for role in client.get("/permissions/roles", headers=admin).json()["roles"]}
    assert "empty_name" not in codes
    assert "unknown_capability" not in codes
    assert "empty_capability" not in codes


def test_an_administrator_cannot_remove_admin_from_the_role_they_are_using(client):
    admin = login(client, "admin")
    created_role = client.post(
        "/permissions/roles",
        headers=admin,
        json={
            "code": "delegated_admin",
            "name": "委派管理员",
            "capabilities": ["platform:read", "platform:admin"],
        },
    ).json()
    client.post(
        "/auth/users",
        headers=admin,
        json={
            "username": "delegated",
            "password": PASSWORD,
            "roleCode": "delegated_admin",
        },
    )
    delegated = login(client, "delegated")
    response = client.put(
        f"/permissions/roles/{created_role['id']}/capabilities",
        headers=delegated,
        json={"capabilities": ["platform:read"]},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "role_self_admin_lockout"
    assert "platform:admin" in client.get("/auth/me", headers=delegated).json()["capabilities"]


def test_custom_role_metadata_and_grants_can_be_replaced_together(client):
    admin = login(client, "admin")
    role = client.post(
        "/permissions/roles",
        headers=admin,
        json={
            "code": "contract_auditor",
            "name": "合同审计",
            "description": "初始说明",
            "capabilities": ["platform:read"],
        },
    ).json()
    updated = client.put(
        f"/permissions/roles/{role['id']}",
        headers=admin,
        json={
            "name": "合同审计员",
            "description": "可读合同并审核",
            "capabilities": ["platform:read", "governance:review"],
        },
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["name"] == "合同审计员"
    assert updated.json()["description"] == "可读合同并审核"
    assert updated.json()["capabilities"] == ["governance:review", "platform:read"]
    assert updated.json()["code"] == "contract_auditor"
    with connect(client.platform_db) as conn:  # type: ignore[attr-defined]
        audit = conn.execute(
            "select actor, detail from audit_log where action = 'update_role' order by id desc limit 1"
        ).fetchone()
    assert audit["actor"] == "admin"
    assert json.loads(audit["detail"])["nameAfter"] == "合同审计员"

    unnamed = client.put(
        f"/permissions/roles/{role['id']}",
        headers=admin,
        json={"name": " ", "capabilities": ["platform:read"]},
    )
    assert unnamed.status_code == 400
    assert unnamed.json()["code"] == "role_name_required"


def test_role_deletion_refuses_active_assignments_then_removes_an_unused_role(client):
    admin = login(client, "admin")
    role = client.post(
        "/permissions/roles",
        headers=admin,
        json={
            "code": "temporary_reviewer",
            "name": "临时复核员",
            "capabilities": ["platform:read", "governance:review"],
        },
    ).json()
    client.post(
        "/auth/users",
        headers=admin,
        json={"username": "temporary", "password": PASSWORD, "roleCode": role["code"]},
    )
    key = client.post(
        "/auth/api-keys",
        headers=admin,
        json={"name": "temporary-key", "roleCode": role["code"]},
    ).json()
    mapping = client.put(
        "/auth/sso/mappings",
        headers=admin,
        json={"providerGroup": "temporary-team", "roleCode": role["code"]},
    )
    assert mapping.status_code == 200, mapping.text

    blocked = client.delete(f"/permissions/roles/{role['id']}", headers=admin)
    assert blocked.status_code == 400
    assert blocked.json()["code"] == "role_in_use"
    assert "用户 1" in blocked.json()["detail"]
    assert "有效 API Key 1" in blocked.json()["detail"]
    assert "SSO 映射 1" in blocked.json()["detail"]

    assert (
        client.patch(
            "/auth/users/temporary/role",
            headers=admin,
            json={"roleCode": "analyst"},
        ).status_code
        == 200
    )
    assert client.delete(f"/auth/api-keys/{key['id']}", headers=admin).status_code == 200
    assert client.delete("/auth/sso/mappings/temporary-team", headers=admin).status_code == 200

    policy = client.post(
        "/permissions/policies",
        headers=admin,
        json={"roleId": role["id"], "objectCode": "contract", "canRead": True},
    )
    assert policy.status_code == 200, policy.text
    deleted = client.delete(f"/permissions/roles/{role['id']}", headers=admin)
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["deleted"] is True
    assert deleted.json()["deletedPolicies"] == 1
    remaining = client.get("/permissions/roles", headers=admin).json()["roles"]
    assert role["code"] not in {item["code"] for item in remaining}
    with connect(client.platform_db) as conn:  # type: ignore[attr-defined]
        assert (
            conn.execute(
                "select count(*) from permission_policy where role_id = ?",
                (role["id"],),
            ).fetchone()[0]
            == 0
        )
        audit = conn.execute(
            "select actor, detail from audit_log where action = 'delete_role' order by id desc limit 1"
        ).fetchone()
    assert audit["actor"] == "admin"
    assert json.loads(audit["detail"])["code"] == "temporary_reviewer"

    builtin = client.delete("/permissions/roles/1", headers=admin)
    assert builtin.status_code == 400
    assert builtin.json()["code"] == "role_system_immutable"


def test_an_existing_user_can_be_moved_to_a_custom_role_without_reissuing_their_session(client):
    admin = login(client, "admin")
    created = client.post(
        "/auth/users",
        headers=admin,
        json={"username": "reader", "password": PASSWORD, "roleCode": "analyst"},
    )
    assert created.status_code == 200, created.text
    reader = login(client, "reader")

    editor_role = client.post(
        "/permissions/roles",
        headers=admin,
        json={
            "code": "contract_editor",
            "name": "合同编辑",
            "capabilities": ["platform:read", "platform:write"],
        },
    ).json()
    before = client.post("/ontologies/import-bundle", headers=reader, json={})
    assert before.status_code == 403

    changed = client.patch(
        "/auth/users/reader/role",
        headers=admin,
        json={"roleCode": "contract_editor"},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["roleCode"] == "contract_editor"
    assert changed.json()["capabilities"] == ["platform:read", "platform:write"]

    # The same bearer token is now authorized by the new role; a session is not a cached copy
    # of the old grant. An empty bundle reaches request validation rather than the policy gate.
    assert client.get("/auth/me", headers=reader).json()["roleCode"] == "contract_editor"
    after = client.post("/ontologies/import-bundle", headers=reader, json={})
    assert after.status_code == 422

    denied = client.patch(
        "/auth/users/reader/role",
        headers=reader,
        json={"roleCode": "analyst"},
    )
    assert denied.status_code == 403
    unknown = client.patch(
        "/auth/users/reader/role",
        headers=admin,
        json={"roleCode": "not_a_role"},
    )
    assert unknown.status_code == 400
    assert "not_a_role" in unknown.json()["detail"]
    assert editor_role["code"] == "contract_editor"

    with connect(client.platform_db) as conn:  # type: ignore[attr-defined]
        audit = conn.execute(
            "select actor, detail from audit_log where action = 'change_user_role' order by id desc limit 1"
        ).fetchone()
    assert audit["actor"] == "admin"
    assert json.loads(audit["detail"]) == {"before": "analyst", "after": "contract_editor"}

    self_demotion = client.patch(
        "/auth/users/admin/role",
        headers=admin,
        json={"roleCode": "analyst"},
    )
    assert self_demotion.status_code == 400
    assert self_demotion.json()["code"] == "user_role_self_admin_lockout"
    assert client.get("/auth/me", headers=admin).json()["roleCode"] == "admin"


def test_legacy_custom_roles_keep_read_access_and_can_be_mapped_by_sso(client):
    with connect(client.platform_db) as conn:  # type: ignore[attr-defined]
        conn.execute(
            "insert into permission_role (code, name, description, is_system) values (?, ?, ?, 0)",
            ("legacy_reader", "历史只读角色", "创建于能力列存在之前"),
        )
        conn.commit()
    assert role_capability_map(client.platform_db)["legacy_reader"] == frozenset({"platform:read"})

    declare_group_mapping(client.platform_db, "legacy-team", "legacy_reader", actor="admin")
    with pytest.raises(SsoError, match="未知平台角色"):
        declare_group_mapping(client.platform_db, "missing-team", "not_a_role", actor="admin")


def test_builtin_role_seed_includes_the_missing_ontology_engineer(platform):
    seed_default_roles_and_policies(platform)
    roles = {role["code"]: role for role in list_roles(platform)}
    assert "ontology_engineer" in roles
    assert roles["ontology_engineer"]["capabilities"] == [
        "governance:publish",
        "platform:read",
        "platform:write",
    ]
