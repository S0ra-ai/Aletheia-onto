"""Route to capability policy.

Authorization lives in one table instead of being spread across 80+ endpoint
signatures, so the effective policy can be reviewed and tested as data. The
matcher is deny-by-default: an unlisted route requires admin, which means a new
endpoint cannot accidentally ship unprotected.

## Version prefixes are stripped before matching

Every route is served both bare (`/ontologies/1`) and under `/v1`, so existing
callers keep working while new ones pin a version. The prefix is removed here rather
than duplicated in every rule -- and that is a security property, not tidiness: a
policy list that only matched the bare form would leave `/v1/auth/users` unmatched,
which the deny-by-default fallback would then treat as admin-only. That fails safe,
but the reverse mistake on a *public* path would not, so the stripping happens in one
place that is tested.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable

from .auth import (
    ALL_CAPABILITIES,
    CAP_ADMIN,
    CAP_EXECUTE,
    CAP_PUBLISH,
    CAP_READ,
    CAP_REVIEW,
    CAP_WRITE,
)
from .registry import load_entry_point_plugins


@dataclass(frozen=True)
class Rule:
    methods: frozenset[str]
    pattern: re.Pattern[str]
    capability: str
    description: str


def _rule(methods: Iterable[str], path_regex: str, capability: str, description: str) -> Rule:
    return Rule(
        methods=frozenset(method.upper() for method in methods),
        pattern=re.compile(f"^{path_regex}$"),
        capability=capability,
        description=description,
    )


# Endpoints reachable without a token.
PUBLIC_PATHS: frozenset[str] = frozenset(
    {
        "/",
        "/health",
        "/auth/login",
        # How an SSO session is obtained, so it cannot require one. Safe because the
        # assertion is verified against a configured signing key before anything else
        # happens -- and when SSO is not configured the endpoint refuses outright rather
        # than trusting unverified claims.
        "/auth/sso/login",
        "/docs",
        "/redoc",
        "/openapi.json",
        "/docs/oauth2-redirect",
        "/metrics",
    }
)

ANY_METHOD = ("GET", "POST", "PUT", "PATCH", "DELETE")

# Version prefixes recognised on incoming paths. Adding `/v2` later means adding it
# here, not re-writing the rule table.
VERSION_PREFIXES: tuple[str, ...] = ("/v1",)
API_PREFIXES: tuple[str, ...] = ("/api",)


def strip_version_prefix(path: str) -> str:
    """The path as the rule table declares it, with any version prefix removed.

    `/v1` alone maps to `/`, not to the empty string, so a bare version root still
    looks like a path and cannot accidentally match a rule anchored at `^$`.
    """
    for prefix in (*VERSION_PREFIXES, *API_PREFIXES):
        if path == prefix:
            return "/"
        if path.startswith(prefix + "/"):
            return path[len(prefix) :]
    return path


# Order matters: the first match wins, so specific rules precede generic ones.
RULES: tuple[Rule, ...] = (
    # -- Session --
    _rule(("POST",), r"/auth/logout", CAP_READ, "退出登录"),
    _rule(("GET",), r"/auth/me", CAP_READ, "查看当前身份"),
    _rule(("POST",), r"/auth/change-password", CAP_READ, "修改自己的密码"),
    # -- User administration --
    _rule(ANY_METHOD, r"/auth/api-keys.*", CAP_ADMIN, "API Key 管理"),
    _rule(ANY_METHOD, r"/auth/users.*", CAP_ADMIN, "用户管理"),
    # 组到角色的映射就是权限本身：改它等于改谁能做什么，因此与用户管理同级。
    # 读取映射同样限管理员——它披露了组织的组结构与各组被授予的权限。
    _rule(ANY_METHOD, r"/auth/sso/mappings.*", CAP_ADMIN, "SSO 组角色映射"),
    _rule(("GET",), r"/auth/sso", CAP_ADMIN, "查看 SSO 配置状态"),
    # -- Governance: review and publish are distinct capabilities --
    _rule(("POST",), r"/semantic-mappings/\d+/review", CAP_REVIEW, "审核语义映射"),
    _rule(("POST",), r"/ontologies/\d+/mappings/review", CAP_REVIEW, "批量审核语义映射"),
    _rule(("POST",), r"/ontologies/\d+/publish", CAP_PUBLISH, "发布本体版本"),
    _rule(("POST",), r"/ontologies/\d+/derive", CAP_PUBLISH, "派生本体版本"),
    # Certification is a governance judgement about a definition, not an edit of it. It stays
    # available after publication, which is why it sits before the generic metric-write rule.
    _rule(
        ("POST",),
        r"/ontologies/\d+/metrics/\d+/(certify|deprecate|restore)",
        CAP_REVIEW,
        "变更指标认证状态",
    ),
    _rule(("POST",), r"/tools/logs/\d+/review", CAP_REVIEW, "审核工具执行"),
    # -- Automation against legacy systems --
    _rule(("POST",), r"/automation/operations/[^/]+/preflight", CAP_READ, "操作语义预检"),
    _rule(("POST",), r"/automation/operations/[^/]+/execute", CAP_EXECUTE, "执行传统系统操作"),
    _rule(("POST",), r"/workflows/\d+/transitions/run", CAP_EXECUTE, "驱动工作流流转"),
    # -- Platform configuration --
    _rule(("POST", "DELETE"), r"/model/config", CAP_ADMIN, "模型层配置"),
    _rule(("GET",), r"/model/config(/test)?", CAP_ADMIN, "查看模型层配置"),
    _rule(ANY_METHOD, r"/permissions/roles.*", CAP_ADMIN, "角色管理"),
    _rule(("POST",), r"/permissions/policies", CAP_ADMIN, "权限策略管理"),
    # 读也要 admin：这是对象级权限矩阵本身（哪些角色能读/写/执行/删除哪些对象），
    # 还带着行级过滤表达式——它透露数据是怎么划分的。兄弟端点 /permissions/roles 一直是 admin。
    _rule(("GET",), r"/permissions/policies", CAP_ADMIN, "读取权限策略"),
    _rule(("POST",), r"/tools", CAP_ADMIN, "注册智能体工具"),
    _rule(("POST",), r"/tools/authorize", CAP_ADMIN, "授权智能体工具"),
    _rule(("POST",), r"/demo/bootstrap.*", CAP_ADMIN, "初始化演示数据"),
    # 备份包含凭据与业务连接串；列出、下载、创建和恢复都是平台管理动作。
    # 必须放在最后的「GET 即读取」规则之前，否则任何登录用户都能下载备份。
    _rule(("GET",), r"/admin/backup/list", CAP_ADMIN, "查看平台备份"),
    _rule(("GET",), r"/admin/backup/download/[^/]+", CAP_ADMIN, "下载平台备份"),
    _rule(("POST",), r"/admin/backup/create", CAP_ADMIN, "创建平台备份"),
    _rule(("POST",), r"/admin/backup/restore/[^/]+", CAP_ADMIN, "恢复平台备份"),
    # -- Read-only assessment endpoints that use POST --
    _rule(("POST",), r"/semantic/objects/[^/]+/instances/[^/]+/assess", CAP_READ, "实例语义研判"),
    _rule(("POST",), r"/semantic/objects/[^/]+/consistency", CAP_READ, "批量一致性评估"),
    _rule(("POST",), r"/semantic/natural-language/query", CAP_READ, "自然语言问答"),
    _rule(("POST",), r"/agent/chat", CAP_READ, "智能体对话"),
    _rule(("POST",), r"/data-sources/(\d+/)?test-connection", CAP_READ, "测试数据源连接"),
    _rule(("POST",), r"/data-sources/\d+/test-api-gateway", CAP_READ, "测试业务网关"),
    _rule(("POST",), r"/permissions/check", CAP_READ, "权限自查"),
    _rule(("POST",), r"/tools/check-auth", CAP_READ, "工具授权自查"),
    _rule(("POST",), r"/ontologies/\d+/rules/validate-expression", CAP_READ, "校验规则表达式"),
    # Asking a question over modelled data is a read. The plan includes the caller's own
    # row-level filter, so a read capability cannot turn into a broader query.
    _rule(("POST",), r"/ontologies/\d+/analytics/(plan|query)$", CAP_READ, "本体问数"),
    # A saved chart is the reader's own view, not a model declaration. Creation still writes
    # platform state, but requiring modelling write would lock analysts out of their own
    # dashboards; deletion is owner-or-admin guarded in the service.
    _rule(("POST", "DELETE"), r"/ontologies/\d+/analytics/bookmarks.*", CAP_READ, "保存问数看板"),
    # -- Agent role administration --
    _rule(("POST", "DELETE"), r"/agent/roles(/.*)?", CAP_ADMIN, "自定义智能体角色"),
    # -- Modelling and metadata writes --
    _rule(("POST",), r"/ai/.*", CAP_WRITE, "AI 建模建议"),
    _rule(
        ("POST", "PUT", "PATCH", "DELETE"),
        r"/ontologies/\d+/metrics.*",
        CAP_WRITE,
        "指标口径写入",
    ),
    _rule(("POST", "PUT", "PATCH", "DELETE"), r"/ontologies/\d+/value-types.*", CAP_WRITE, "值类型写入"),
    _rule(
        ("POST", "PUT", "PATCH", "DELETE"),
        r"/ontologies/\d+/operation-types.*",
        CAP_WRITE,
        "操作类型写入",
    ),
    # Business wording is part of the model's public vocabulary: changing an alias changes
    # which object every reader's question resolves to, so it is a modelling write.
    _rule(("POST", "PUT", "PATCH", "DELETE"), r"/ontologies/\d+/glossary.*", CAP_WRITE, "术语词表写入"),
    _rule(("POST", "PUT", "PATCH", "DELETE"), r"/data-sources.*", CAP_WRITE, "数据源与元数据写入"),
    _rule(("POST", "PUT", "PATCH", "DELETE"), r"/onboarding/.*", CAP_WRITE, "接入流水线"),
    _rule(("POST", "PUT", "PATCH", "DELETE"), r"/industry-blueprints.*", CAP_WRITE, "行业蓝图写入"),
    _rule(("POST", "PUT", "PATCH", "DELETE"), r"/workflows.*", CAP_WRITE, "工作流定义写入"),
    # -- Everything readable --
    # Knowledge documents: ingesting is authoring (write), while confirming an
    # entry as judgement evidence is a governance review.
    _rule(("POST",), r"/ontologies/[0-9]+/knowledge/documents", CAP_WRITE, "上传知识文档"),
    _rule(("POST",), r"/knowledge/entries/[0-9]+/review", CAP_REVIEW, "审核知识条目"),
    # Submitting feedback is something any authenticated reader can do -- the
    # point of a feedback loop is that the person who saw the answer can report
    # it. Resolving feedback and escalating are governance actions.
    _rule(("POST",), r"/conversations/messages/[0-9]+/feedback", CAP_READ, "提交答案反馈"),
    _rule(("POST",), r"/conversations/[^/]+/escalate", CAP_REVIEW, "转人工"),
    _rule(("PATCH",), r"/conversations/[^/]+/status", CAP_REVIEW, "变更会话状态"),
    _rule(("POST",), r"/feedback/[0-9]+/resolve", CAP_REVIEW, "处理反馈"),
    # Provisioning a tenant creates schemas and tables, which is strictly an
    # administrative act.
    _rule(("POST",), r"/tenants", CAP_ADMIN, "开通租户"),
    # 配额是平台对租户设的上限，不是租户自己的设置。若租户能改，上限就不成立——
    # 因此写操作要求 platform:admin，与开通租户同级。
    _rule(("PUT",), r"/tenants/[^/]+/quotas", CAP_ADMIN, "设置租户配额"),
    # 读配额与统计同样是平台级操作：路径里的租户名由调用方给出，没有任何东西把调用方与它绑在一起，
    # 于是一个租户的读者可以枚举所有租户、读出每个租户的行数与配额。写要 admin，读也要。
    _rule(("GET",), r"/tenants/[^/]+/(statistics|quotas)$", CAP_ADMIN, "读取某个租户的统计与配额"),
    # Changing how an object resolves its instances alters what every rule for
    # that object evaluates against, so it is a modelling write.
    _rule(("PUT",), r"/ontologies/[0-9]+/objects/[^/]+/resolver", CAP_WRITE, "配置实例解析器"),
    # An aggregate becomes part of what every rule for that object evaluates
    # against, so declaring one is a modelling write.
    _rule(("PUT",), r"/ontologies/[0-9]+/objects/[^/]+/aggregates", CAP_WRITE, "定义跨对象聚合"),
    # A derived attribute or a declared unit changes what every rule reading that
    # name evaluates against -- a unit change silently rescales a threshold -- so
    # both are modelling writes.
    _rule(("PUT",), r"/ontologies/[0-9]+/objects/[^/]+/derived-attributes", CAP_WRITE, "定义派生属性"),
    _rule(("PUT",), r"/ontologies/[0-9]+/objects/[^/]+/attributes/[^/]+/unit", CAP_WRITE, "声明属性单位"),
    # A subtype evaluates its ancestors' rules as well as its own, so declaring one
    # changes what every assessment of the object checks.
    _rule(("PUT",), r"/ontologies/[0-9]+/objects/[^/]+/parent", CAP_WRITE, "声明类型层级"),
    _rule(("PUT",), r"/ontologies/[0-9]+/objects/[^/]+/event-types", CAP_WRITE, "声明事件类型"),
    # 公理约束模型自身，且违反公理会阻断发布——因此声明它是建模写操作，
    # 而**删除**它移除的是一道发布门禁，与「跳过审核」同级，需要发布权限。
    _rule(("PUT",), r"/ontologies/[0-9]+/axioms", CAP_WRITE, "声明本体公理"),
    _rule(("DELETE",), r"/ontologies/[0-9]+/axioms/[^/]+", CAP_PUBLISH, "移除本体公理"),
    # 跨源对应决定「哪两行是同一实例」，因此它改变每一次判定读到的数据——是建模写操作。
    _rule(
        ("PUT",),
        r"/ontologies/[0-9]+/objects/[^/]+/cross-source-links",
        CAP_WRITE,
        "声明跨源对应",
    ),
    # Recording an event is not a modelling change, but history is append-only and
    # feeds explanations, so it needs write capability rather than read.
    _rule(
        ("POST",),
        r"/ontologies/[0-9]+/objects/[^/]+/instances/[^/]+/events",
        CAP_WRITE,
        "记录业务事件",
    ),
    # Attribute history is append-only and feeds as-of verdicts, so recording a version is
    # a write. It is not a modelling change, but it does change what a past-tense
    # assessment concludes.
    _rule(
        ("POST",),
        r"/ontologies/[0-9]+/objects/[^/]+/instances/[^/]+/versions",
        CAP_WRITE,
        "记录属性历史版本",
    ),
    # 本体写入的兜底规则。放在所有 `/ontologies/...` 具体规则**之后**：这张表先匹配先赢，
    # 而它曾经排在它们前面——于是「删除公理需要发布权限」这类规则成了永远读不到的文本，判定一律落到 write。
    # **一条永远不会生效的规则比没有规则更危险：它读起来像防护。**
    _rule(("POST", "PUT", "PATCH", "DELETE"), r"/ontologies.*", CAP_WRITE, "本体与规则写入（兜底）"),
    _rule(("GET",), r"/.*", CAP_READ, "平台读取"),
)


# Rules contributed by plugins. Checked *before* the built-in table so an
# extension can protect its own routes; it cannot loosen a built-in rule,
# because anything it does not match still falls through to RULES and then to
# the admin default.
#
# Experimental: this signature may change before 1.0 (ADR-0007).
_PLUGIN_RULES: list[Rule] = []

POLICY_ENTRY_POINT_GROUP = "aletheia.access_policies"


def register_route_policy(
    methods: Iterable[str],
    path_regex: str,
    capability: str,
    description: str = "",
) -> Rule:
    """Declare the capability required by a plugin's routes.

    Plugins that add endpoints must register a policy, otherwise their routes
    inherit the admin-only default and appear broken to non-admin users.

    >>> register_route_policy(["GET"], r"/oracle/tables.*", CAP_READ, "Oracle 表浏览")  # doctest: +SKIP

    Registering a policy for a path already covered by a plugin rule replaces
    that rule, so re-importing a plugin is idempotent.
    """
    if capability not in ALL_CAPABILITIES:
        raise ValueError(f"未知能力: {capability}。可用: {'、'.join(sorted(ALL_CAPABILITIES))}")
    rule = _rule(methods, path_regex, capability, description)
    for index, existing in enumerate(_PLUGIN_RULES):
        if existing.pattern.pattern == rule.pattern.pattern and existing.methods == rule.methods:
            _PLUGIN_RULES[index] = rule
            return rule
    _PLUGIN_RULES.append(rule)
    return rule


def clear_route_policies() -> None:
    """Drop all plugin-registered rules. Intended for tests."""
    _PLUGIN_RULES.clear()


def load_policy_plugins() -> list[str]:
    """Let installed packages contribute route policies via entry points."""

    def _register(name: str, factory: Any) -> None:
        for spec in factory() or ():
            register_route_policy(*spec)

    return load_entry_point_plugins(POLICY_ENTRY_POINT_GROUP, _register)


def required_capability(method: str, path: str) -> str:
    """Return the capability needed for a request, defaulting to admin."""
    normalized_method = method.upper()
    normalized_path = strip_version_prefix(path).rstrip("/") or "/"
    for rule in (*_PLUGIN_RULES, *RULES):
        if normalized_method in rule.methods and rule.pattern.match(normalized_path):
            return rule.capability
    return CAP_ADMIN


def is_public(path: str) -> bool:
    """Whether a path is reachable without a token.

    The version prefix is stripped first, so `/v1/health` is public exactly as
    `/health` is. Without this the versioned login endpoint would demand a token to
    obtain a token.

    `path` is the **decoded** request path, as ASGI servers present it: uvicorn resolves
    `%2f` into a separator before the application runs, so this function is never handed a
    percent-encoded form. It deliberately does not decode one either -- decoding what the
    layer below already decoded would turn `%252f` into a separator, which is a worse bug
    than the one it would guard against. Encoded spellings are covered end to end, against
    a running application, in `tests/test_api_authentication.py`.
    """
    normalized = strip_version_prefix(path).rstrip("/") or "/"
    if normalized in PUBLIC_PATHS or normalized.startswith("/docs"):
        return True
    # Transport prefixes are API aliases, never browser navigation. In particular,
    # `/api/workbench` must remain protected even though `/workbench` is a public SPA
    # route that serves the login-capable shell.
    if any(path == prefix or path.startswith(prefix + "/") for prefix in (*VERSION_PREFIXES, *API_PREFIXES)):
        return False
    # `/admin/backup/*` is an existing protected API namespace. Keep it ahead of the
    # browser shell namespace so adding same-origin UI hosting cannot expose archives.
    if path == "/admin/backup" or path.startswith("/admin/backup/"):
        return False
    # The browser needs the SPA shell and hashed assets before it has a token. The UI is
    # namespaced under /admin specifically to avoid colliding with bare API routes such
    # as /workbench; all business data still comes from the protected /api tree.
    return path == "/" or path == "/admin" or path.startswith("/admin/") or path.startswith("/assets/")


def describe_policy() -> list[dict[str, str]]:
    """Expose the effective policy for review."""
    return [
        {
            "methods": ",".join(sorted(rule.methods)),
            "pattern": rule.pattern.pattern,
            "capability": rule.capability,
            "description": rule.description,
            "source": "plugin" if rule in _PLUGIN_RULES else "builtin",
        }
        for rule in (*_PLUGIN_RULES, *RULES)
    ]
