"""Authentication and user administration routes.

Login, logout, the caller's own identity, password change, user administration, and a
read-only view of the effective authorization policy.

`/auth/login` is the one route here that must be reachable without a token -- it is how
a token is obtained. That exemption lives in `access_policy.PUBLIC_PATHS`, not in this
module, so the set of unauthenticated routes can be reviewed in one place rather than
discovered by reading every router.

`/auth/access-policy` returns the policy rather than enforcing anything. An
authorization matrix nobody can read gets worked around instead of corrected.

Stability: internal. Routers are an implementation detail of the HTTP layer.
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from .. import http_runtime
from ..access_policy import PUBLIC_PATHS, describe_policy
from ..auth import (
    ApiKeyError,
    AuthenticationError,
    Principal,
    change_password,
    change_user_role,
    count_users,
    create_api_key,
    create_user,
    delete_user,
    list_api_keys,
    list_users,
    login,
    logout,
    reset_password,
    revoke_api_key,
    role_capability_map,
    set_user_status,
)
from ..http_runtime import bearer_token, current_principal, platform_db
from ..pagination import page_block, resolve_page
from ..sso import (
    SsoError,
    declare_group_mapping,
    describe_sso,
    list_group_mappings,
    login_with_assertion,
    remove_group_mapping,
)

router = APIRouter()


class SsoLogin(BaseModel):
    assertion: str


class SsoGroupMapping(BaseModel):
    providerGroup: str
    roleCode: str
    note: str = ""


class LoginCreate(BaseModel):
    username: str
    password: str


class UserCreate(BaseModel):
    username: str
    password: str
    roleCode: str = "analyst"
    displayName: str = ""


class UserStatusUpdate(BaseModel):
    status: str


class UserPasswordReset(BaseModel):
    newPassword: str


class UserRoleUpdate(BaseModel):
    roleCode: str


class PasswordChange(BaseModel):
    currentPassword: str
    newPassword: str


class ApiKeyCreate(BaseModel):
    name: str
    roleCode: str = "analyst"
    expiresDays: int = 365


def _require_user_session(principal: Principal) -> None:
    if principal.credential_type == "api_key":
        raise HTTPException(status_code=400, detail="该操作需要用户会话，API Key 不能执行。")


@router.post("/auth/login")
def auth_login(payload: LoginCreate) -> dict[str, object]:
    try:
        return login(platform_db(), payload.username, payload.password)
    except AuthenticationError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post("/auth/logout")
def auth_logout(
    request: Request,
    principal: Principal = Depends(current_principal),
) -> dict[str, object]:
    _require_user_session(principal)
    return logout(platform_db(), bearer_token(request))


@router.get("/auth/me")
def auth_me(principal: Principal = Depends(current_principal)) -> dict[str, object]:
    return principal.public_dict()


@router.post("/auth/change-password")
def auth_change_password(
    payload: PasswordChange,
    principal: Principal = Depends(current_principal),
) -> dict[str, object]:
    _require_user_session(principal)
    try:
        return change_password(platform_db(), principal.username, payload.currentPassword, payload.newPassword)
    except AuthenticationError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get("/auth/api-keys")
def auth_list_api_keys() -> dict[str, object]:
    return {"items": list_api_keys(platform_db()), "roles": sorted(role_capability_map(platform_db()))}


@router.post("/auth/api-keys", status_code=201)
def auth_create_api_key(
    payload: ApiKeyCreate,
    principal: Principal = Depends(current_principal),
) -> dict[str, object]:
    try:
        return create_api_key(
            platform_db(),
            payload.name,
            payload.roleCode,
            expires_days=payload.expiresDays,
            actor=principal.actor,
        )
    except ApiKeyError as error:
        raise HTTPException(status_code=error.status, detail=str(error)) from error


@router.delete("/auth/api-keys/{key_id}")
def auth_revoke_api_key(
    key_id: int,
    principal: Principal = Depends(current_principal),
) -> dict[str, object]:
    try:
        return revoke_api_key(platform_db(), key_id, principal.actor)
    except ApiKeyError as error:
        raise HTTPException(status_code=error.status, detail=str(error)) from error


@router.get("/auth/users")
def auth_list_users(limit: Optional[int] = None, offset: int = 0) -> dict[str, object]:
    resolved_limit, resolved_offset = resolve_page(limit, offset)
    items = list_users(platform_db(), limit=resolved_limit, offset=resolved_offset)
    total = count_users(platform_db()) if resolved_limit is not None else len(items)
    return {
        "items": items,
        "roles": sorted(role_capability_map(platform_db())),
        "pagination": page_block(limit=resolved_limit, offset=resolved_offset, total=total, returned=len(items)),
    }


@router.post("/auth/users")
def auth_create_user(
    payload: UserCreate,
    principal: Principal = Depends(current_principal),
) -> dict[str, object]:
    try:
        return create_user(
            platform_db(),
            payload.username,
            payload.password,
            payload.roleCode,
            payload.displayName,
            actor=principal.actor,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.patch("/auth/users/{username}/status")
def auth_set_user_status(
    username: str,
    payload: UserStatusUpdate,
    principal: Principal = Depends(current_principal),
) -> dict[str, object]:
    try:
        return set_user_status(platform_db(), username, payload.status, actor=principal.actor)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.patch("/auth/users/{username}/role")
def auth_change_user_role(
    username: str,
    payload: UserRoleUpdate,
    principal: Principal = Depends(current_principal),
) -> dict[str, object]:
    try:
        return change_user_role(
            platform_db(),
            username,
            payload.roleCode,
            actor=principal.actor,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post("/auth/users/{username}/reset-password")
def auth_reset_user_password(
    username: str,
    payload: UserPasswordReset,
    principal: Principal = Depends(current_principal),
) -> dict[str, object]:
    _require_user_session(principal)
    try:
        return reset_password(platform_db(), username, payload.newPassword, actor=principal.actor)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.delete("/auth/users/{username}")
def auth_delete_user(
    username: str,
    principal: Principal = Depends(current_principal),
) -> dict[str, object]:
    _require_user_session(principal)
    try:
        return delete_user(platform_db(), username, actor=principal.actor)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get("/auth/access-policy")
def auth_access_policy() -> dict[str, object]:
    """Effective route-to-capability policy, for review."""
    return {
        # Read through the module, not through a `from ... import` copy bound at import
        # time. This endpoint is how an operator checks whether authentication is on; a
        # stale copy here would report "on" while the middleware ran with it off, which
        # is worse than not reporting it at all.
        "authEnabled": http_runtime.AUTH_ENABLED,
        "roles": {role: sorted(caps) for role, caps in role_capability_map(platform_db()).items()},
        "rules": describe_policy(),
        "publicPaths": sorted(PUBLIC_PATHS),
    }


# -- SSO --


@router.get("/auth/sso")
def sso_status() -> dict[str, object]:
    """Whether SSO is usable, and what it would grant. Never the signing secret.

    Reports whether any group is mapped, because SSO that verifies correctly and maps
    nothing rejects every login -- and "configured but nobody can sign in" is otherwise
    indistinguishable from a signature problem.
    """
    return describe_sso(platform_db())


@router.post("/auth/sso/login")
def sso_login(payload: SsoLogin) -> dict[str, object]:
    """Exchange a verified provider assertion for a platform session.

    Public like `/auth/login`: it is how a token is obtained. What makes that safe is that
    the assertion is verified against a configured key before anything else happens -- an
    unverified token is a token the caller wrote themselves.

    An identity whose groups map to no platform role is refused rather than given a default
    one. A default would silently grant every employee read access to every business object
    the platform reaches.
    """
    try:
        return login_with_assertion(platform_db(), payload.assertion)
    except SsoError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error


@router.get("/auth/sso/mappings")
def sso_mappings() -> dict[str, object]:
    return {"items": list_group_mappings(platform_db())}


@router.put("/auth/sso/mappings")
def declare_sso_mapping(
    payload: SsoGroupMapping,
    principal: Principal = Depends(current_principal),
) -> dict[str, object]:
    """Map a provider group to a platform role.

    This is where authority is decided, which is why it is separate from the provider: an
    OIDC token can carry any claim including `role: admin`, and trusting it would move the
    authorization boundary into someone else's configuration.
    """
    try:
        return declare_group_mapping(
            platform_db(),
            payload.providerGroup,
            payload.roleCode,
            note=payload.note,
            actor=principal.actor,
        )
    except SsoError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.delete("/auth/sso/mappings/{provider_group}")
def remove_sso_mapping(
    provider_group: str,
    principal: Principal = Depends(current_principal),
) -> dict[str, object]:
    try:
        return remove_group_mapping(platform_db(), provider_group, actor=principal.actor)
    except SsoError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
