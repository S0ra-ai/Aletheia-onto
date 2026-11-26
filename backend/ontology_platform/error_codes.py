"""The platform's own refusals, named as well as said.

Every sentence here is one a route returns to a person who asked for something it will not
do. They were Chinese-only, and the console in English mode printed them verbatim: the
translations of advice, gate verdicts, audit findings and instance explanations had all been
done, and **the one category left was the message a reader gets when something fails** --
which is the moment they most need to understand it.

The shape is the same one `advice.py` uses, for the same reason: a registry of
`(code, sentence)` pairs, the sentence kept because the CLI and third-party clients read it,
and the code added because a console needs something to key a translation on. What is
different is the direction of the lookup. Advice *emits* pairs, so it can carry the code
alongside the text in its payload. A refusal is raised as an exception deep in a domain
module, and by the time it reaches HTTP all that is left is `str(error)` -- threading a code
through 103 `raise` sites and every function between them would be a rewrite of the whole
domain layer for a display concern.

So this module identifies the sentence instead. Every string below is written by this
platform and by nothing else, which makes a match an identification rather than a guess --
the same argument `advice.recommendation_code` makes for the sentences it recovers.

## Templates, because most refusals name something

`本体不存在: 1` and `本体不存在` are the same refusal with and without the id, and both are
raised. A template is the sentence with its values replaced by `{name}`, and it is matched by
walking its literal parts in order, so the values come back out as facts the console can put
in its own sentence -- in either language, and in the word order that language needs.

## What is not here

A refusal with no code is not an error. `decorate` leaves the body as it was, and the
console falls back to the server's sentence exactly as it does for an advice code it does not
know. That is the honest behaviour for a sentence nobody has translated yet, and
`tests/test_error_codes.py` measures how much of the surface is left rather than asserting it
is zero.

Two categories are deliberately absent rather than overlooked:

**Quota exceeded.** Its sentence names the resource by its display label -- 「本体」 -- which
is itself Chinese, written by the module that declares the quotas. A fact carrying a Chinese
noun into an English sentence is not a translation, and looking a translation up by that label
would be worse. It needs the resource *code* in the message first, which is a change to what
the quota module says rather than to how it is named.

**Anything written by a driver or the standard library.** `errors.py` owns those, and it
already restates them in Chinese for the person holding the problem. They are English
internals in the argument rather than refusals this platform authored.
"""

from __future__ import annotations

import re
from typing import Any

__all__ = ["CODES", "TEMPLATES", "decorate", "identify", "sentence_for"]

# -- Authentication and accounts --
AUTH_LOGIN_FAILED = "login_failed"
AUTH_ACCOUNT_DISABLED = "account_disabled"
AUTH_CURRENT_PASSWORD_WRONG = "current_password_wrong"
AUTH_PASSWORD_TOO_SHORT = "password_too_short"
AUTH_USERNAME_REQUIRED = "username_required"
# The auth middleware already puts these two on its own responses (`api.py`), and a second
# spelling for the same refusal would be one more thing for a client to learn. The sentence is
# the same one `auth.py` raises when a token is missing or a role lacks a capability, so the
# registry and the middleware agree by construction rather than by being kept in step.
AUTH_TOKEN_MISSING = "unauthenticated"
AUTH_FORBIDDEN = "forbidden"
AUTH_TOKEN_INVALID = "token_invalid"
AUTH_TOKEN_EXPIRED = "token_expired"
AUTH_TOKEN_REVOKED = "token_revoked"
AUTH_USER_NOT_FOUND = "user_not_found"
AUTH_USER_STATUS_INVALID = "user_status_invalid"
USER_SELF_DISABLE = "user_self_disable"
USER_ROLE_SELF_ADMIN_LOCKOUT = "user_role_self_admin_lockout"
USER_SELF_DELETE = "user_self_delete"
API_KEY_NAME_INVALID = "api_key_name_invalid"
API_KEY_ROLE_UNSUPPORTED = "api_key_role_unsupported"
API_KEY_EXPIRY_INVALID = "api_key_expiry_invalid"
API_KEY_NAME_EXISTS = "api_key_name_exists"
API_KEY_NOT_FOUND = "api_key_not_found"
API_KEY_SESSION_ONLY = "api_key_session_only"
TOOL_EXECUTION_NOT_FOUND = "tool_execution_not_found"

# -- Things that are not there --
ONTOLOGY_NOT_FOUND = "ontology_not_found"
DATA_SOURCE_NOT_FOUND = "data_source_not_found"
OBJECT_NOT_FOUND = "object_not_found"
INSTANCE_NOT_FOUND = "instance_not_found"
RULE_NOT_FOUND = "rule_not_found"
CONVERSATION_NOT_FOUND = "conversation_not_found"
WORKFLOW_NOT_FOUND = "workflow_not_found"
BACKUP_NOT_FOUND = "backup_not_found"
KNOWLEDGE_ENTRY_NOT_FOUND = "knowledge_entry_not_found"

# -- Objects that are not usable yet --
OBJECT_NOT_BOUND_TO_SOURCE = "object_not_bound_to_source"
OBJECT_NOT_BOUND_TO_TABLE = "object_not_bound_to_table"
SOURCE_TABLE_NOT_SCANNED = "source_table_not_scanned"
NO_OBJECTS_MODELLED = "no_objects_modelled"

# -- Governance refusals --
PUBLISH_NEEDS_CONFIRMED_MAPPINGS = "publish_needs_confirmed_mappings"
PUBLISHED_MAPPINGS_IMMUTABLE = "published_mappings_immutable"
PUBLISHED_RULES_IMMUTABLE = "published_rules_immutable"
PUBLISHED_RULES_UNDELETABLE = "published_rules_undeletable"
PUBLISHED_KNOWLEDGE_IMMUTABLE = "published_knowledge_immutable"
MODEL_VERSION_IMMUTABLE = "model_version_immutable"
PUBLISHED_CANNOT_REGENERATE = "published_cannot_regenerate"
DERIVE_REQUIRES_PUBLISHED = "derive_requires_published"
MAPPINGS_STILL_PENDING = "mappings_still_pending"
ONTOLOGY_NOT_PUBLISHABLE = "ontology_not_publishable"
ONTOLOGY_VERSION_EXISTS = "ontology_version_exists"
ONTOLOGY_VERSION_INVALID = "ontology_version_invalid"
RELEASE_GATE_BLOCKED = "release_gate_blocked"
MAPPING_NOT_FOUND = "mapping_not_found"
MAPPING_REVIEW_SELECTION_INVALID = "mapping_review_selection_invalid"
MAPPING_REVIEW_SELECTION_MISSING = "mapping_review_selection_missing"
MAPPING_REVIEW_SELECTION_STALE = "mapping_review_selection_stale"
RULE_SCOPE_OBJECT_NOT_FOUND = "rule_scope_object_not_found"
RULE_TYPE_UNSUPPORTED = "rule_type_unsupported"
RULE_SEVERITY_UNSUPPORTED = "rule_severity_unsupported"
RULE_EXPRESSION_NOT_EXECUTABLE = "rule_expression_not_executable"
RULE_OVERRIDE_NOT_SUPERIOR = "rule_override_not_superior"
RULE_OVERRIDE_SELF = "rule_override_self"
RULE_OVERRIDDEN_MISSING = "rule_overridden_missing"
CODEGEN_REQUIRES_PUBLISHED = "codegen_requires_published"
CODEGEN_NO_OBJECTS = "codegen_no_objects"
CODEGEN_IDENTIFIER_INVALID = "codegen_identifier_invalid"
CODEGEN_TYPE_COLLISION = "codegen_type_collision"
CODEGEN_FIELD_COLLISION = "codegen_field_collision"
BUNDLE_INVALID = "bundle_invalid"
BUNDLE_REQUIRES_PUBLISHED = "bundle_requires_published"
BUNDLE_SOURCE_BINDING_INCOMPLETE = "bundle_source_binding_incomplete"
BUNDLE_SOURCE_TABLE_MISSING = "bundle_source_table_missing"
BUNDLE_SOURCE_COLUMN_MISSING = "bundle_source_column_missing"
BUNDLE_LIMIT_EXCEEDED = "bundle_limit_exceeded"

# The same refusal in eleven modules: each declares its own editable artefact on a published
# ontology, and all of them say the same thing with a different noun. One code, one sentence
# per noun -- the noun is the fact, so the console says it in the reader's language.
PUBLISHED_AGGREGATION_IMMUTABLE = "aggregation_immutable"
PUBLISHED_DERIVED_ATTRIBUTE_IMMUTABLE = "derived_attribute_immutable"
PUBLISHED_UNIT_IMMUTABLE = "unit_immutable"
PUBLISHED_CROSS_SOURCE_IMMUTABLE = "cross_source_immutable"
PUBLISHED_EVENT_TYPE_IMMUTABLE = "event_type_immutable"
PUBLISHED_INSTANCE_RESOLVER_IMMUTABLE = "instance_resolver_immutable"
PUBLISHED_TYPE_HIERARCHY_IMMUTABLE = "type_hierarchy_immutable"
PUBLISHED_VALUE_MAPPING_IMMUTABLE = "value_mapping_immutable"
# The two above are registered separately because their wording differs slightly
# (`不可直接修改` / `不可直接删除` / `不可新增`), so they are not this family.

# -- Data sources and their files --
SOURCE_DIRECTORY_REQUIRED = "source_directory_required"
SOURCE_DIRECTORY_MISSING = "source_directory_missing"
SOURCE_FILE_MISSING = "source_file_missing"
MYSQL_URI_FORMAT = "mysql_uri_format"
OPENAPI_PATHS_MISSING = "openapi_paths_missing"
OPENAPI_URL_INVALID = "openapi_url_invalid"
OPENAPI_URL_NOT_JSON = "openapi_url_not_json"
TEST_CONNECTION_INPUT_REQUIRED = "test_connection_input_required"

# -- Documents and imports --
UPLOAD_FORMAT_UNSUPPORTED = "upload_format_unsupported"
DOCUMENT_TITLE_REQUIRED = "document_title_required"
DOCUMENT_ALREADY_IMPORTED = "document_already_imported"
WORD_NO_RULES_FOUND = "word_no_rules_found"
WORD_NOT_A_DOCX = "word_not_a_docx"
WORD_SUPPORT_MISSING = "word_support_missing"

# -- Rules and modelling --
SCOPE_OBJECT_REQUIRED = "scope_object_required"
NO_ONTOLOGY_TO_EXPLAIN = "no_ontology_to_explain"
DATA_SOURCE_NOT_READY = "data_source_not_ready"
INSTANCE_HINT_REQUIRED = "instance_hint_required"

# -- The model endpoint --
MODEL_KEY_MISSING = "model_key_missing"
MODEL_AUTH_STYLE_UNSUPPORTED = "model_auth_style_unsupported"
MODEL_AUTH_HEADER_REQUIRED = "model_auth_header_required"
MODEL_RESPONSE_NOT_JSON = "model_response_not_json"

# -- Tenancy --
TENANT_ID_REQUIRED = "tenant_id_required"
TENANT_ID_INVALID = "tenant_id_invalid"
QUOTA_RESOURCE_UNKNOWN = "quota_resource_unknown"
QUOTA_LIMIT_NEGATIVE = "quota_limit_negative"
CROSS_TENANT_ACCESS = "cross_tenant_access"

# -- Single sign-on --
SSO_GROUP_REQUIRED = "sso_group_required"
SSO_ROLE_UNKNOWN = "sso_role_unknown"
SSO_MAPPING_MISSING = "sso_mapping_missing"
SSO_IDENTITY_UNMAPPED = "sso_identity_unmapped"
SSO_NOT_ENABLED = "sso_not_enabled"
SSO_ALGORITHM_UNSUPPORTED = "sso_algorithm_unsupported"
SSO_ASSERTION_EXPIRED = "sso_assertion_expired"
SSO_ASSERTION_NO_EXPIRY = "sso_assertion_no_expiry"
SSO_ASSERTION_MALFORMED = "sso_assertion_malformed"
SSO_SIGNATURE_INVALID = "sso_signature_invalid"
SSO_ISSUER_MISMATCH = "sso_issuer_mismatch"
SSO_AUDIENCE_MISMATCH = "sso_audience_mismatch"

# -- Workflow --
WORKFLOW_NOT_CONFIGURED = "workflow_not_configured"
INSTANCE_NOT_IN_WORKFLOW = "instance_not_in_workflow"
INSTANCE_ALREADY_IN_WORKFLOW = "instance_already_in_workflow"
TRANSITION_NOT_ALLOWED = "transition_not_allowed"
GUARD_REJECTED = "guard_rejected"

# -- Requests --
QUESTION_REQUIRED = "question_required"
FILE_NAME_REQUIRED = "file_name_required"
FILE_CONTENT_EMPTY = "file_content_empty"
UNSUPPORTED_STATUS = "unsupported_status"
RULE_FUNCTION_NOT_ALLOWED = "rule_function_not_allowed"
MIGRATION_FAILED = "migration_failed"
SCAFFOLD_PROJECT_NAME_INVALID = "scaffold_project_name_invalid"
SCAFFOLD_FILES_EXIST = "scaffold_files_exist"
SCAFFOLD_EXTENSION_UNKNOWN = "scaffold_extension_unknown"
ROLE_CODE_REQUIRED = "role_code_required"
ROLE_NAME_REQUIRED = "role_name_required"
ROLE_EXISTS = "role_exists"
ROLE_CAPABILITY_UNKNOWN = "role_capability_unknown"
ROLE_CAPABILITY_REQUIRED = "role_capability_required"
ROLE_NOT_FOUND = "role_not_found"
ROLE_SYSTEM_IMMUTABLE = "role_system_immutable"
ROLE_SELF_ADMIN_LOCKOUT = "role_self_admin_lockout"
ROLE_IN_USE = "role_in_use"
GLOSSARY_TERM_REQUIRED = "glossary_term_required"
GLOSSARY_TERM_INVALID = "glossary_term_invalid"
GLOSSARY_KIND_UNSUPPORTED = "glossary_kind_unsupported"
GLOSSARY_STATUS_INVALID = "glossary_status_invalid"
GLOSSARY_WEIGHT_INVALID = "glossary_weight_invalid"
GLOSSARY_OBJECT_UNBOUND = "glossary_object_unbound"
GLOSSARY_NAME_CONFLICT = "glossary_name_conflict"
GLOSSARY_TERM_EXISTS = "glossary_term_exists"
GLOSSARY_TERM_NOT_FOUND = "glossary_term_not_found"
GLOSSARY_QUERY_REQUIRED = "glossary_query_required"
VALUE_TYPE_IDENTIFIER_INVALID = "value_type_identifier_invalid"
VALUE_TYPE_NAME_REQUIRED = "value_type_name_required"
VALUE_TYPE_BASE_UNSUPPORTED = "value_type_base_unsupported"
VALUE_TYPE_STATUS_INVALID = "value_type_status_invalid"
VALUE_TYPE_ENUM_LIST_INVALID = "value_type_enum_list_invalid"
VALUE_TYPE_ENUM_LIMIT = "value_type_enum_limit"
VALUE_TYPE_ENUM_VALUE_INVALID = "value_type_enum_value_invalid"
VALUE_TYPE_ENUM_VALUE_EMPTY = "value_type_enum_value_empty"
VALUE_TYPE_ENUM_VALUE_LENGTH = "value_type_enum_value_length"
VALUE_TYPE_ENUM_DUPLICATE = "value_type_enum_duplicate"
VALUE_TYPE_ENUM_BASE_INVALID = "value_type_enum_base_invalid"
VALUE_TYPE_PATTERN_BASE_INVALID = "value_type_pattern_base_invalid"
VALUE_TYPE_PATTERN_TOO_LONG = "value_type_pattern_too_long"
VALUE_TYPE_PATTERN_INVALID = "value_type_pattern_invalid"
VALUE_TYPE_RANGE_BASE_INVALID = "value_type_range_base_invalid"
VALUE_TYPE_LENGTH_BASE_INVALID = "value_type_length_base_invalid"
VALUE_TYPE_BOUND_INVALID = "value_type_bound_invalid"
VALUE_TYPE_BOUND_ORDER = "value_type_bound_order"
VALUE_TYPE_LENGTH_INTEGER = "value_type_length_integer"
VALUE_TYPE_LENGTH_BOUNDS = "value_type_length_bounds"
VALUE_TYPE_LENGTH_ORDER = "value_type_length_order"
VALUE_TYPE_EXAMPLE_INVALID = "value_type_example_invalid"
VALUE_TYPE_EXISTS = "value_type_exists"
VALUE_TYPE_NOT_FOUND = "value_type_not_found"
VALUE_TYPE_IN_USE = "value_type_in_use"
VALUE_TYPE_ARCHIVED = "value_type_archived"
VALUE_TYPE_INCOMPATIBLE = "value_type_incompatible"
METRIC_CODE_INVALID = "metric_code_invalid"
METRIC_NAME_INVALID = "metric_name_invalid"
METRIC_DESCRIPTION_INVALID = "metric_description_invalid"
METRIC_OBJECT_NOT_FOUND = "metric_object_not_found"
METRIC_AGGREGATION_UNSUPPORTED = "metric_aggregation_unsupported"
METRIC_MEASURE_FORBIDDEN = "metric_measure_forbidden"
METRIC_MEASURE_REQUIRED = "metric_measure_required"
METRIC_MEASURE_NOT_FOUND = "metric_measure_not_found"
METRIC_MEASURE_TYPE_INVALID = "metric_measure_type_invalid"
METRIC_DIMENSION_INVALID = "metric_dimension_invalid"
METRIC_DIMENSION_DUPLICATE = "metric_dimension_duplicate"
METRIC_DIMENSION_LIMIT = "metric_dimension_limit"
METRIC_DIMENSION_NOT_FOUND = "metric_dimension_not_found"
METRIC_FILTER_INVALID = "metric_filter_invalid"
METRIC_FILTER_NOT_EXECUTABLE = "metric_filter_not_executable"
METRIC_FILTER_UNKNOWN = "metric_filter_unknown"
METRIC_STATUS_INVALID = "metric_status_invalid"
METRIC_EXISTS = "metric_exists"
METRIC_NOT_FOUND = "metric_not_found"
METRIC_NOTE_INVALID = "metric_note_invalid"
METRIC_WRITE_BLOCKED = "metric_write_blocked"
METRIC_TRANSITION_INVALID = "metric_transition_invalid"
ANALYTICS_EXPRESSION_UNSUPPORTED = "analytics_expression_unsupported"
ANALYTICS_BOOKMARK_INVALID = "analytics_bookmark_invalid"
ANALYTICS_ADAPTER_UNSUPPORTED = "analytics_adapter_unsupported"
ANALYTICS_OBJECT_REQUIRED = "analytics_object_required"
ANALYTICS_QUESTION_INVALID = "analytics_question_invalid"
OPERATION_CODE_INVALID = "operation_code_invalid"
OPERATION_NAME_INVALID = "operation_name_invalid"
OPERATION_DESCRIPTION_INVALID = "operation_description_invalid"
OPERATION_OBJECT_NOT_FOUND = "operation_object_not_found"
OPERATION_TYPE_UNSUPPORTED = "operation_type_unsupported"
OPERATION_ATTRIBUTE_INVALID = "operation_attribute_invalid"
OPERATION_ATTRIBUTE_DUPLICATE = "operation_attribute_duplicate"
OPERATION_ATTRIBUTE_NOT_FOUND = "operation_attribute_not_found"
OPERATION_PRECONDITION_INVALID = "operation_precondition_invalid"
OPERATION_PRECONDITION_NOT_EXECUTABLE = "operation_precondition_not_executable"
OPERATION_PRECONDITION_UNKNOWN = "operation_precondition_unknown"
OPERATION_REVIEW_ROLE_INVALID = "operation_review_role_invalid"
OPERATION_EXISTS = "operation_exists"
OPERATION_NOT_FOUND = "operation_not_found"


# `code -> the sentences that mean it`, in the platform's own words.
#
# A code with more than one template is not duplication: the same refusal is worded for a
# reader who has the id to hand and for one who does not, and both are raised. The extra
# spellings are listed against the code rather than merged into one sentence, because
# changing what a domain module says is a different change from naming what it says.
TEMPLATES: dict[str, tuple[str, ...]] = {
    "model_draft_required": ("模型编辑要求草案版本，请先派生新版本。",),
    "model_identifier_invalid": ("模型编码需为字母或下划线开头的标识符，最长 64 字符。",),
    "model_name_required": ("模型名称不能为空。",),
    "model_identity_immutable": ("模型标识不可修改，请新建模型项。",),
    "model_attribute_collision": ("模型属性编码与来源字段冲突: {elementCode}",),
    "model_element_missing": ("模型项不存在: {kind}/{elementId}",),
    "model_element_exists": ("模型项已存在: {elementCode}",),
    "model_dependencies": ("模型项仍被依赖: {reference}",),
    "model_binding_invalid": (
        "模型来源绑定不合法: source_table:{elementId}",
        "模型来源绑定不合法: source_column:{elementId}",
    ),
    "model_type_invalid": ("模型类型不支持: {value}",),
    AUTH_LOGIN_FAILED: ("用户名或密码不正确",),
    AUTH_ACCOUNT_DISABLED: ("用户已被禁用",),
    AUTH_CURRENT_PASSWORD_WRONG: ("当前密码不正确",),
    AUTH_PASSWORD_TOO_SHORT: ("密码长度至少 8 位",),
    AUTH_USERNAME_REQUIRED: ("用户名不能为空",),
    AUTH_TOKEN_MISSING: ("缺少访问令牌",),
    AUTH_FORBIDDEN: ("角色 {roleCode} 缺少所需权限 {capability}",),
    AUTH_TOKEN_INVALID: ("访问令牌无效",),
    AUTH_TOKEN_EXPIRED: ("访问令牌已过期，请重新登录",),
    AUTH_TOKEN_REVOKED: ("访问令牌已失效，请重新登录",),
    AUTH_USER_NOT_FOUND: ("用户不存在: {username}",),
    AUTH_USER_STATUS_INVALID: ("用户状态只能是 active 或 disabled",),
    USER_SELF_DISABLE: ("不能禁用当前登录账号。",),
    USER_ROLE_SELF_ADMIN_LOCKOUT: ("不能移除当前登录账号的平台管理能力。",),
    USER_SELF_DELETE: ("不能删除当前登录账号。",),
    API_KEY_NAME_INVALID: ("API Key 名称须为 1 至 100 个字符，且不能包含控制字符。",),
    API_KEY_ROLE_UNSUPPORTED: ("API Key 角色不受支持: {roleCode}",),
    API_KEY_EXPIRY_INVALID: ("API Key 有效期须为 1 至 {limit} 天。",),
    API_KEY_NAME_EXISTS: ("API Key 名称已存在: {name}",),
    API_KEY_NOT_FOUND: ("API Key 不存在: {keyId}",),
    API_KEY_SESSION_ONLY: ("该操作需要用户会话，API Key 不能执行。",),
    TOOL_EXECUTION_NOT_FOUND: ("工具执行记录不存在: {logId}",),
    ONTOLOGY_NOT_FOUND: ("本体不存在: {ontologyId}",),
    DATA_SOURCE_NOT_FOUND: ("数据源不存在: {dataSourceId}", "数据源不存在"),
    OBJECT_NOT_FOUND: ("业务对象不存在: {objectCode}",),
    INSTANCE_NOT_FOUND: ("实例不存在: {objectCode}/{instanceId}",),
    RULE_NOT_FOUND: ("规则不存在: {ruleId}",),
    CONVERSATION_NOT_FOUND: ("会话不存在: {sessionId}",),
    WORKFLOW_NOT_FOUND: ("工作流 {workflowId} 不存在",),
    BACKUP_NOT_FOUND: ("备份文件不存在: {name}",),
    KNOWLEDGE_ENTRY_NOT_FOUND: ("知识条目不存在: {entryId}",),
    OBJECT_NOT_BOUND_TO_SOURCE: ("业务对象未绑定可用数据源: {objectCode}",),
    OBJECT_NOT_BOUND_TO_TABLE: ("业务对象未绑定来源表: {objectCode}",),
    SOURCE_TABLE_NOT_SCANNED: ("数据表未经扫描或不属于该数据源",),
    NO_OBJECTS_MODELLED: ("尚未建模任何业务对象，请先接入数据源并生成本体草案",),
    PUBLISH_NEEDS_CONFIRMED_MAPPINGS: ("没有已确认的语义映射，不能发布本体。",),
    PUBLISHED_MAPPINGS_IMMUTABLE: ("已发布本体的语义映射不可直接审核，请派生新版本。",),
    PUBLISHED_RULES_IMMUTABLE: ("已发布本体的规则不可直接修改，请派生新版本。",),
    PUBLISHED_RULES_UNDELETABLE: ("已发布本体的规则不可直接删除，请派生新版本。",),
    PUBLISHED_KNOWLEDGE_IMMUTABLE: ("已发布本体不可新增知识条目，请派生新版本。",),
    MODEL_VERSION_IMMUTABLE: ("当前本体版本不可修改模型声明，请派生新版本。",),
    # Eight more artefacts on a published ontology, each with its own noun written into the
    # sentence by the module that owns it. One code each rather than one parameterised code:
    # the noun is not a variable in the source, so a single template cannot match all eight,
    # and an English sentence that could not name the noun would be vaguer than the Chinese.
    PUBLISHED_AGGREGATION_IMMUTABLE: ("已发布本体不可修改聚合定义，请派生新版本。",),
    PUBLISHED_DERIVED_ATTRIBUTE_IMMUTABLE: ("已发布本体不可修改派生属性，请派生新版本。",),
    PUBLISHED_UNIT_IMMUTABLE: ("已发布本体不可修改属性单位，请派生新版本。",),
    PUBLISHED_CROSS_SOURCE_IMMUTABLE: ("已发布本体不可修改跨源对应，请派生新版本。",),
    PUBLISHED_EVENT_TYPE_IMMUTABLE: ("已发布本体不可修改事件定义，请派生新版本。",),
    PUBLISHED_INSTANCE_RESOLVER_IMMUTABLE: ("已发布本体不可修改实例解析器，请派生新版本。",),
    PUBLISHED_TYPE_HIERARCHY_IMMUTABLE: ("已发布本体不可修改类型层级，请派生新版本。",),
    PUBLISHED_VALUE_MAPPING_IMMUTABLE: ("已发布本体不可修改值域映射，请派生新版本。",),
    PUBLISHED_CANNOT_REGENERATE: ("本体版本已发布，不能重新生成草案: {name} 0.1.0。请派生新版本。",),
    DERIVE_REQUIRES_PUBLISHED: ("只能从已发布本体派生新版本。",),
    WORKFLOW_NOT_CONFIGURED: ("该业务对象未配置工作流",),
    INSTANCE_NOT_IN_WORKFLOW: ("实例不在工作流中",),
    INSTANCE_ALREADY_IN_WORKFLOW: ("实例 {instanceId} 已在工作流中",),
    TRANSITION_NOT_ALLOWED: ("当前状态 '{fromState}' 不允许执行动作 '{actionCode}'",),
    GUARD_REJECTED: ("流转守卫未通过，动作 '{actionCode}' 被阻止：{reason}",),
    MAPPINGS_STILL_PENDING: ("仍有 {count} 条语义映射待审核，不能发布本体。",),
    ONTOLOGY_NOT_PUBLISHABLE: ("当前本体状态不可发布: {status}",),
    ONTOLOGY_VERSION_EXISTS: ("本体版本已存在: {name} {version}",),
    ONTOLOGY_VERSION_INVALID: ("版本号须为 1 至 50 个字符，且不能包含控制字符。",),
    RELEASE_GATE_BLOCKED: ("发布门禁未通过，存在 {count} 项阻断项，不能发布本体。{detail}",),
    MAPPING_NOT_FOUND: ("语义映射不存在: {mappingId}",),
    MAPPING_REVIEW_SELECTION_INVALID: ("请选择 1 至 {limit} 条不重复的有效映射。",),
    MAPPING_REVIEW_SELECTION_MISSING: ("所选映射不存在或不属于当前本体，请刷新后重新选择。",),
    MAPPING_REVIEW_SELECTION_STALE: ("所选映射已被审核，请刷新后重新选择。",),
    CODEGEN_REQUIRES_PUBLISHED: (
        "本体 {ontologyId} 当前为 {status}，仅已发布本体可生成代码。"
        "草案的对象与属性会在映射审核期间变动，据此生成的类型描述的是没人同意过的模型。"
        "本地迭代可传 allow_draft=True。",
    ),
    CODEGEN_NO_OBJECTS: ("本体 {ontologyId} 没有业务对象，无可生成内容",),
    CODEGEN_IDENTIFIER_INVALID: ("业务对象编码 {objectCode} 不含可用于类型名的字符，请改为 ASCII 编码",),
    CODEGEN_TYPE_COLLISION: ("生成类型名冲突: {objectCode} -> {typeName}。请调整业务对象编码。",),
    CODEGEN_FIELD_COLLISION: ("生成字段名冲突: {objectCode}。属性与关系编码必须互不重复。",),
    BUNDLE_INVALID: ("模型包格式无效: {reason}",),
    BUNDLE_REQUIRES_PUBLISHED: ("本体 {ontologyId} 当前为 {status}，仅已发布本体可导出模型包。",),
    BUNDLE_SOURCE_BINDING_INCOMPLETE: ("模型包来源绑定不完整。{detail}",),
    BUNDLE_SOURCE_TABLE_MISSING: ("目标数据源中找不到表 {table}（来源 {sourceKey}），模型包未导入。",),
    BUNDLE_SOURCE_COLUMN_MISSING: ("目标表 {table} 中找不到字段 {column}，模型包未导入。",),
    BUNDLE_LIMIT_EXCEEDED: ("模型包超过导入上限：{section} 最多 {limit} 项。",),
    RULE_SCOPE_OBJECT_NOT_FOUND: ("规则适用业务对象不存在: {objectCode}",),
    RULE_TYPE_UNSUPPORTED: ("不支持的规则类型: {ruleType}",),
    RULE_SEVERITY_UNSUPPORTED: ("不支持的规则严重级别: {severity}",),
    RULE_EXPRESSION_NOT_EXECUTABLE: ("规则表达式不可执行: {expression}",),
    RULE_OVERRIDE_SELF: ("规则不能覆盖自身: {ruleCode}",),
    RULE_OVERRIDDEN_MISSING: ("被覆盖的规则不存在: {ruleCode}",),
    RULE_OVERRIDE_NOT_SUPERIOR: (
        "只能覆盖上级类型的规则。{ruleCode} 属于 {objectCode}，不在 {scopeObjectCode} 的上级链 {ancestors} 中。",
    ),
    # Eleven artefacts, one refusal each, all the same sentence shape. Registered once with the
    # noun as a fact rather than eleven times: the console has one sentence to translate and the
    # noun arrives already translated by whichever dictionary names that artefact.
    SOURCE_DIRECTORY_REQUIRED: ("文件数据源需要一个目录路径",),
    SOURCE_DIRECTORY_MISSING: ("目录不存在: {path}",),
    SOURCE_FILE_MISSING: ("文件不存在: {filename}（在 {directory}）",),
    MYSQL_URI_FORMAT: ("MySQL 连接串应使用 mysql://user:password@host:port/database",),
    OPENAPI_PATHS_MISSING: ("OpenAPI 文档缺少 paths 对象",),
    OPENAPI_URL_INVALID: ("OpenAPI URL 必须是 HTTP/HTTPS 地址",),
    OPENAPI_URL_NOT_JSON: ("OpenAPI URL 返回内容不是有效 JSON",),
    TEST_CONNECTION_INPUT_REQUIRED: ("测试未登记数据源时必须提供 sourceType 和 connectionUri",),
    UPLOAD_FORMAT_UNSUPPORTED: ("仅支持 .docx 或 UTF-8 文本文件。",),
    DOCUMENT_TITLE_REQUIRED: ("文档标题不能为空",),
    DOCUMENT_ALREADY_IMPORTED: ("该文档内容已导入（文档 #{documentId}），请勿重复上传。",),
    WORD_NO_RULES_FOUND: (
        "未从 Word 文档中识别到规则。建议使用表头：规则编码、规则名称、适用对象、规则类型、规则表达式、严重程度、自然语言说明。",
    ),
    WORD_NOT_A_DOCX: (
        "这个文件不是有效的 Word 文档（.docx）。"
        "常见情况是把别的格式改名成 .docx，或文件在上传过程中被截断；请用 Word／WPS 另存为 .docx 后重试。",
    ),
    WORD_SUPPORT_MISSING: ("缺少 python-docx 依赖，无法解析 Word 规则文档。请安装 requirements.txt。",),
    SCOPE_OBJECT_REQUIRED: ("确认知识条目前必须指定锚定的业务对象或规则。",),
    NO_ONTOLOGY_TO_EXPLAIN: ("尚未生成本体，请先接入数据源并生成本体草案",),
    DATA_SOURCE_NOT_READY: ("请选择已初始化的数据源",),
    INSTANCE_HINT_REQUIRED: ("请在问题中说明要解释的实例，例如：{example}",),
    MODEL_KEY_MISSING: ("未配置模型 API Key，无法调用远程模型",),
    MODEL_AUTH_STYLE_UNSUPPORTED: ("不支持的鉴权方式: {authStyle}。可选: {supported}",),
    MODEL_AUTH_HEADER_REQUIRED: ("鉴权方式为 custom 时必须填写鉴权请求头名称",),
    MODEL_RESPONSE_NOT_JSON: ("模型未返回 JSON 对象",),
    TENANT_ID_REQUIRED: ("租户标识不能为空",),
    TENANT_ID_INVALID: ("租户标识不合法: {tenant}。只允许小写字母开头，字母、数字与下划线，最长 39 字符。",),
    QUOTA_RESOURCE_UNKNOWN: ("未知配额资源 {resource}，支持: {supported}",),
    QUOTA_LIMIT_NEGATIVE: ("配额上限不能为负数: {limit}",),
    CROSS_TENANT_ACCESS: ("检测到跨租户数据访问：期望 {expected}，实际 {actual}。已阻止该操作。",),
    SSO_GROUP_REQUIRED: ("提供方组名不能为空",),
    SSO_ROLE_UNKNOWN: ("未知平台角色 {roleCode}，可选: {supported}",),
    SSO_MAPPING_MISSING: ("组映射不存在: {providerGroup}",),
    SSO_IDENTITY_UNMAPPED: (
        "身份 {subject} 的组未映射到任何平台角色，已拒绝。"
        "请由平台管理员声明组到角色的映射——未映射即无权限，不会给默认角色。",
    ),
    SSO_NOT_ENABLED: ("SSO 未启用，缺少配置: {missing}",),
    SSO_ALGORITHM_UNSUPPORTED: ("不支持的签名算法 {algorithm}，可选: {supported}",),
    SSO_ASSERTION_EXPIRED: ("断言已过期",),
    SSO_ASSERTION_NO_EXPIRY: ("断言缺少 exp，不接受永不过期的凭据",),
    SSO_ASSERTION_MALFORMED: ("断言格式无效：应为三段 JWT",),
    SSO_SIGNATURE_INVALID: ("断言签名校验失败",),
    SSO_ISSUER_MISMATCH: ("签发方不匹配: {issuer}",),
    SSO_AUDIENCE_MISMATCH: ("受众不匹配: {audience}",),
    UNSUPPORTED_STATUS: ("不支持的状态: {status}",),
    RULE_FUNCTION_NOT_ALLOWED: ("只允许 {allowed} 函数",),
    MIGRATION_FAILED: ("迁移 {version}（{description}）失败，后续迁移未执行: {reason}",),
    SCAFFOLD_PROJECT_NAME_INVALID: (
        "项目名 {name} 不合法：需为小写字母开头、2-40 位的小写字母／数字／下划线（它会成为 Python 包名）",
    ),
    SCAFFOLD_FILES_EXIST: ("以下文件已存在，未做任何修改: {files}。生成到新目录再对比合并——脚手架不覆盖既有代码。",),
    SCAFFOLD_EXTENSION_UNKNOWN: ("未知扩展点 {extension}，可选: {supported}",),
    ROLE_CODE_REQUIRED: ("角色编码不能为空。",),
    ROLE_NAME_REQUIRED: ("角色名称不能为空。",),
    ROLE_EXISTS: ("角色已存在: {roleCode}",),
    ROLE_CAPABILITY_UNKNOWN: ("角色权限包含未知能力: {capability}",),
    ROLE_CAPABILITY_REQUIRED: ("角色至少需要一个权限能力。",),
    ROLE_NOT_FOUND: ("角色不存在: {roleId}",),
    ROLE_SYSTEM_IMMUTABLE: ("内置或系统角色的权限不能修改: {roleCode}",),
    ROLE_SELF_ADMIN_LOCKOUT: ("不能移除当前登录账号角色中的平台管理能力。",),
    ROLE_IN_USE: ("角色仍被使用: 用户 {users}、有效 API Key {apiKeys}、SSO 映射 {ssoMappings}",),
    GLOSSARY_TERM_REQUIRED: ("术语不能为空。",),
    GLOSSARY_TERM_INVALID: ("术语须为 1 至 64 个字符，且不能包含控制字符。",),
    GLOSSARY_KIND_UNSUPPORTED: ("术语类型不受支持: {kind}",),
    GLOSSARY_STATUS_INVALID: ("术语状态必须是 active 或 disabled: {status}",),
    GLOSSARY_WEIGHT_INVALID: ("术语权重须为 0 至 1000 的整数。",),
    GLOSSARY_OBJECT_UNBOUND: ("对象未绑定来源表，无法登记术语。",),
    GLOSSARY_NAME_CONFLICT: ("术语与另一个业务对象的编码或名称冲突: {term}",),
    GLOSSARY_TERM_EXISTS: ("该对象已登记术语: {term}",),
    GLOSSARY_TERM_NOT_FOUND: ("术语不存在: {termId}",),
    GLOSSARY_QUERY_REQUIRED: ("请输入要检查的说法。",),
    VALUE_TYPE_IDENTIFIER_INVALID: ("值类型编码需为字母或下划线开头的标识符，最长 64 字符。",),
    VALUE_TYPE_NAME_REQUIRED: ("值类型名称不能为空。",),
    VALUE_TYPE_BASE_UNSUPPORTED: ("值类型基类型不受支持: {baseType}",),
    VALUE_TYPE_STATUS_INVALID: ("值类型状态必须是 active 或 archived。",),
    VALUE_TYPE_ENUM_LIST_INVALID: ("枚举取值必须是 JSON 数组。",),
    VALUE_TYPE_ENUM_LIMIT: ("枚举取值最多 {limit} 个。",),
    VALUE_TYPE_ENUM_VALUE_INVALID: ("枚举取值必须是字符串。",),
    VALUE_TYPE_ENUM_VALUE_EMPTY: ("枚举取值不能为空。",),
    VALUE_TYPE_ENUM_VALUE_LENGTH: ("枚举取值最长 200 字符，且不能包含控制字符。",),
    VALUE_TYPE_ENUM_DUPLICATE: ("枚举取值重复: {value}",),
    VALUE_TYPE_ENUM_BASE_INVALID: ("只有文本类型可以声明枚举取值。",),
    VALUE_TYPE_PATTERN_BASE_INVALID: ("只有文本类型可以声明正则约束。",),
    VALUE_TYPE_PATTERN_TOO_LONG: ("正则表达式最长 {limit} 字符。",),
    VALUE_TYPE_PATTERN_INVALID: ("正则表达式不合法: {reason}",),
    VALUE_TYPE_RANGE_BASE_INVALID: ("只有整数或数值类型可以声明取值范围。",),
    VALUE_TYPE_LENGTH_BASE_INVALID: ("只有文本类型可以声明长度范围。",),
    VALUE_TYPE_BOUND_INVALID: (
        "最小取值必须是数字。",
        "最大取值必须是数字。",
    ),
    VALUE_TYPE_BOUND_ORDER: ("最小取值不能大于最大取值。",),
    VALUE_TYPE_LENGTH_INTEGER: ("长度范围必须是整数。",),
    VALUE_TYPE_LENGTH_BOUNDS: ("长度范围须在 0 至 100000 之间。",),
    VALUE_TYPE_LENGTH_ORDER: ("最小长度不能大于最大长度。",),
    VALUE_TYPE_EXAMPLE_INVALID: ("示例值最长 200 字符，且不能包含控制字符。",),
    VALUE_TYPE_EXISTS: ("值类型已存在: {typeCode}",),
    VALUE_TYPE_NOT_FOUND: ("值类型不存在: {valueTypeId}",),
    VALUE_TYPE_IN_USE: (
        "值类型仍被 {count} 个属性使用，不能停用。",
        "值类型仍被 {count} 个属性使用，不能删除。",
    ),
    VALUE_TYPE_ARCHIVED: ("值类型已停用，不能绑定: {typeCode}",),
    VALUE_TYPE_INCOMPATIBLE: ("值类型 {typeCode} 的基类型 {baseType} 与属性类型 {dataType} 不兼容。",),
    METRIC_CODE_INVALID: ("指标编码需为字母或下划线开头的标识符，最长 64 字符。",),
    METRIC_NAME_INVALID: (
        "指标名称不能为空。",
        "指标名称最长 255 字符，且不能包含控制字符。",
    ),
    METRIC_DESCRIPTION_INVALID: ("指标说明最长 4000 字符，且不能包含控制字符。",),
    METRIC_OBJECT_NOT_FOUND: ("指标所属业务对象不存在: {objectCode}",),
    METRIC_AGGREGATION_UNSUPPORTED: ("指标聚合方式不受支持: {aggregation}",),
    METRIC_MEASURE_FORBIDDEN: ("count 指标不指定度量属性。",),
    METRIC_MEASURE_REQUIRED: ("{aggregation} 指标必须指定度量属性。",),
    METRIC_MEASURE_NOT_FOUND: ("指标度量属性不存在: {objectCode}.{attributeCode}",),
    METRIC_MEASURE_TYPE_INVALID: (
        "指标度量属性必须是数值类型: {objectCode}.{attributeCode}",
        "指标度量属性必须是数值或日期类型: {objectCode}.{attributeCode}",
    ),
    METRIC_DIMENSION_INVALID: (
        "指标维度不能为空。",
        "指标维度必须是属性编码数组。",
    ),
    METRIC_DIMENSION_DUPLICATE: ("指标维度重复: {attributeCode}",),
    METRIC_DIMENSION_LIMIT: ("指标维度最多 {limit} 个。",),
    METRIC_DIMENSION_NOT_FOUND: ("指标维度必须是当前对象的属性: {objectCode}.{attributeCode}",),
    METRIC_FILTER_INVALID: ("指标过滤表达式最长 4000 字符，且不能包含控制字符。",),
    METRIC_FILTER_NOT_EXECUTABLE: ("指标过滤表达式不可执行: {reason}",),
    METRIC_FILTER_UNKNOWN: ("指标过滤表达式引用了不存在的属性: {attributes}",),
    METRIC_STATUS_INVALID: ("指标状态必须为 draft、certified 或 deprecated。",),
    METRIC_EXISTS: ("指标已存在: {metricCode}",),
    METRIC_NOT_FOUND: ("指标不存在: {metricId}",),
    METRIC_NOTE_INVALID: ("指标认证备注最长 4000 字符，且不能包含控制字符。",),
    METRIC_WRITE_BLOCKED: (
        "已弃用的指标不能直接编辑，请先恢复为草案。",
        "只有草案指标可以删除；已认证指标请先弃用。",
    ),
    METRIC_TRANSITION_INVALID: (
        "已废弃的本体不能变更指标认证状态。",
        "已弃用的指标不能直接认证，请先恢复为草案。",
        "指标已经处于弃用状态。",
        "只有已弃用的指标可以恢复。",
    ),
    ANALYTICS_EXPRESSION_UNSUPPORTED: (
        "过滤表达式包含不支持的算术运算。",
        "过滤表达式中的 is/is not 仅支持与 null 比较。",
        "过滤表达式包含不支持的比较运算。",
        "过滤表达式包含不支持的字面量。",
    ),
    ANALYTICS_BOOKMARK_INVALID: (
        "看板名称须为 1 至 255 个字符，且不能包含控制字符。",
        "只有创建者或管理员可以删除该看板。",
    ),
    ANALYTICS_ADAPTER_UNSUPPORTED: ("该数据源适配器不支持分析查询。",),
    ANALYTICS_OBJECT_REQUIRED: ("请提供业务对象或可匹配的指标。",),
    ANALYTICS_QUESTION_INVALID: ("问题最长 2000 字符，且不能包含控制字符。",),
    OPERATION_CODE_INVALID: ("操作编码需为字母或下划线开头的标识符，最长 64 字符。",),
    OPERATION_NAME_INVALID: (
        "操作名称不能为空。",
        "操作名称最长 255 字符，且不能包含控制字符。",
    ),
    OPERATION_DESCRIPTION_INVALID: ("操作说明最长 4000 字符，且不能包含控制字符。",),
    OPERATION_OBJECT_NOT_FOUND: ("操作所属业务对象不存在: {objectCode}",),
    OPERATION_TYPE_UNSUPPORTED: ("操作类型不受支持: {kind}",),
    OPERATION_ATTRIBUTE_INVALID: (
        "操作输入属性必须是属性编码数组。",
        "操作输出属性必须是属性编码数组。",
        "操作输入属性不能包含空值。",
        "操作输出属性不能包含空值。",
        "操作输入属性最多 100 个。",
        "操作输出属性最多 100 个。",
    ),
    OPERATION_ATTRIBUTE_DUPLICATE: (
        "操作输入属性重复: {attributeCode}",
        "操作输出属性重复: {attributeCode}",
    ),
    OPERATION_ATTRIBUTE_NOT_FOUND: ("操作属性不存在: {objectCode}.{attributeCode}",),
    OPERATION_PRECONDITION_INVALID: ("操作前置条件最长 4000 字符，且不能包含控制字符。",),
    OPERATION_PRECONDITION_NOT_EXECUTABLE: ("操作前置条件不可执行: {reason}",),
    OPERATION_PRECONDITION_UNKNOWN: ("操作前置条件引用了不存在的属性: {attributes}",),
    OPERATION_REVIEW_ROLE_INVALID: ("复核角色最长 100 字符，且不能包含控制字符。",),
    OPERATION_EXISTS: ("操作已存在: {operation}",),
    OPERATION_NOT_FOUND: ("操作不存在: {operation}",),
    QUESTION_REQUIRED: ("问题不能为空",),
    FILE_NAME_REQUIRED: ("文件名不能为空",),
    FILE_CONTENT_EMPTY: ("文件内容为空",),
}


# -- Refusals an extension author meets --
#
# A framework's extension authors are users too: the person writing an adapter, a resolver, a
# writeback executor or a dialect profile is the reader of these sentences, and they meet them
# through `aletheia verify`, through the console's modelling screens, and through their own
# first run. Transcribed from 16 modules: aggregation.py, axioms.py, db_executors.py, derived_attributes.py, entity_resolution.py, events.py, generic_sql_adapter.py, instance_resolver.py, knowledge_documents.py, registry.py, rest_adapter.py, rule_sandbox.py, sql_dialects.py, temporal.py, type_hierarchy.py, value_mapping.py.
AGGREGATE_FUNCTION_UNSUPPORTED = "aggregate_function_unsupported"
AGGREGATE_NAME_INVALID = "aggregate_name_invalid"
AGGREGATE_NAME_UNDERSCORE = "aggregate_name_underscore"
AGGREGATE_SELF_COLUMN_REQUIRED = "aggregate_self_column_required"
AGGREGATE_VALUE_COLUMN_REQUIRED = "aggregate_value_column_required"
AXIOM_ATTRIBUTE_NOT_FOUND = "axiom_attribute_not_found"
AXIOM_CODE_REQUIRED = "axiom_code_required"
AXIOM_EXCLUSIVE_SAME_OBJECT = "axiom_exclusive_same_object"
AXIOM_KIND_UNKNOWN = "axiom_kind_unknown"
AXIOM_NOT_FOUND = "axiom_not_found"
AXIOM_OPERAND_REQUIRED = "axiom_operand_required"
AXIOM_OPERANDS_IDENTICAL = "axiom_operands_identical"
AXIOM_REFERENCE_FORMAT = "axiom_reference_format"
AXIOM_REFERENCE_INCOMPLETE = "axiom_reference_incomplete"
AXIOM_RELATION_NOT_FOUND = "axiom_relation_not_found"
AXIOM_SUBJECT_REQUIRED = "axiom_subject_required"
CROSS_SOURCE_CONFLICT_UNSUPPORTED = "cross_source_conflict_unsupported"
CROSS_SOURCE_MATCH_REQUIRED = "cross_source_match_required"
CROSS_SOURCE_NAME_INVALID = "cross_source_name_invalid"
CROSS_SOURCE_OBJECT_NOT_FOUND = "cross_source_object_not_found"
CROSS_SOURCE_OBJECT_REQUIRED = "cross_source_object_required"
CROSS_SOURCE_SOURCE_NOT_FOUND = "cross_source_source_not_found"
CROSS_SOURCE_SOURCE_REQUIRED = "cross_source_source_required"
CROSS_SOURCE_VALUE_CONFLICT = "cross_source_value_conflict"
DERIVED_ATTRIBUTE_NOT_FOUND = "derived_attribute_not_found"
DERIVED_CODE_INVALID = "derived_code_invalid"
DERIVED_CODE_UNDERSCORE = "derived_code_underscore"
DERIVED_COLUMN_CONFLICT = "derived_column_conflict"
DERIVED_EXPRESSION_INVALID = "derived_expression_invalid"
DIALECT_EXISTS = "dialect_exists"
DIALECT_NAME_INVALID = "dialect_name_invalid"
DIALECT_PAGING_UNSUPPORTED = "dialect_paging_unsupported"
DIALECT_PARAMSTYLE_UNSUPPORTED = "dialect_paramstyle_unsupported"
DIALECT_QUOTE_REQUIRED = "dialect_quote_required"
DIALECT_UNKNOWN = "dialect_unknown"
EVENT_CATEGORY_UNSUPPORTED = "event_category_unsupported"
EVENT_CODE_INVALID = "event_code_invalid"
EVENT_NAME_REQUIRED = "event_name_required"
EVENT_PAYLOAD_FIELD_INVALID = "event_payload_field_invalid"
EVENT_TYPE_UNDECLARED = "event_type_undeclared"
HIERARCHY_SELF_PARENT = "hierarchy_self_parent"
HIERARCHY_TOO_DEEP = "hierarchy_too_deep"
MOMENT_REQUIRED = "moment_required"
MOMENT_UNPARSEABLE = "moment_unparseable"
REGISTRY_KIND_UNSUPPORTED = "registry_kind_unsupported"
REGISTRY_NAME_REQUIRED = "registry_name_required"
REGISTRY_NAME_TAKEN = "registry_name_taken"
RESOLVER_CUSTOM_UNSUPPORTED = "resolver_custom_unsupported"
RESOLVER_DISCRIMINATOR_REQUIRED = "resolver_discriminator_required"
RESOLVER_IDENTIFIER_INVALID = "resolver_identifier_invalid"
RESOLVER_JOINS_REQUIRED = "resolver_joins_required"
RESOLVER_QUERY_KIND = "resolver_query_kind"
RESOLVER_QUERY_REQUIRED = "resolver_query_required"
RESOLVER_QUERY_SEMICOLON = "resolver_query_semicolon"
REST_FIELDS_REQUIRED = "rest_fields_required"
REST_ITEMS_PATH_MISSING = "rest_items_path_missing"
REST_KEY_NOT_DECLARED = "rest_key_not_declared"
REST_LIST_PATH_INVALID = "rest_list_path_invalid"
REST_NO_COLLECTION_ENDPOINT = "rest_no_collection_endpoint"
REST_REQUEST_FAILED = "rest_request_failed"
REST_REQUEST_FAILED_STATUS = "rest_request_failed_status"
REST_RESOURCE_DUPLICATE = "rest_resource_duplicate"
REST_RESOURCE_NAME_INVALID = "rest_resource_name_invalid"
REST_RESOURCE_UNDECLARED = "rest_resource_undeclared"
REST_RESOURCES_REQUIRED = "rest_resources_required"
REST_RESPONSE_NOT_JSON = "rest_response_not_json"
REST_RESPONSE_NOT_LIST = "rest_response_not_list"
RULE_EXPRESSION_ATTRIBUTE_FORBIDDEN = "rule_expression_attribute_forbidden"
RULE_EXPRESSION_NODE_FORBIDDEN = "rule_expression_node_forbidden"
RULE_FUNCTION_NAME_INVALID = "rule_function_name_invalid"
RULE_FUNCTION_NAME_UNDERSCORE = "rule_function_name_underscore"
RULE_FUNCTION_NO_KWARGS = "rule_function_no_kwargs"
RULE_FUNCTION_NOT_CALLABLE = "rule_function_not_callable"
SQL_DRIVER_NO_CONNECT = "sql_driver_no_connect"
SQL_DRIVER_NOT_DECLARED = "sql_driver_not_declared"
SQL_SOURCE_TYPE_INVALID = "sql_source_type_invalid"
TEMPORAL_SCHEMA_MISSING = "temporal_schema_missing"
UNIT_CODE_INVALID = "unit_code_invalid"
UNIT_DIMENSION_MISMATCH = "unit_dimension_mismatch"
UNIT_EXISTS = "unit_exists"
UNIT_FACTOR_INVALID = "unit_factor_invalid"
UNIT_UNKNOWN = "unit_unknown"
VALUE_MAPPING_RAW_REQUIRED = "value_mapping_raw_required"
VALUE_MAPPING_STATE_REQUIRED = "value_mapping_state_required"
WORD_SUPPORT_MISSING_BARE = "word_support_missing_bare"
WRITEBACK_CHANNEL_EXISTS = "writeback_channel_exists"
WRITEBACK_COLUMNS_REQUIRED = "writeback_columns_required"
WRITEBACK_DELETE_NOT_ALLOWED = "writeback_delete_not_allowed"
WRITEBACK_DRIVER_MISSING = "writeback_driver_missing"
WRITEBACK_DRIVER_REQUIRED = "writeback_driver_required"
WRITEBACK_FAILED = "writeback_failed"
WRITEBACK_KEY_COLUMNS_REQUIRED = "writeback_key_columns_required"
WRITEBACK_KIND_UNSUPPORTED = "writeback_kind_unsupported"
WRITEBACK_NAME_INVALID = "writeback_name_invalid"
WRITEBACK_NO_ROWS = "writeback_no_rows"
WRITEBACK_PARAM_MISSING = "writeback_param_missing"
WRITEBACK_PARAM_MISSING_BARE = "writeback_param_missing_bare"
WRITEBACK_PARAM_NAME_INVALID = "writeback_param_name_invalid"
WRITEBACK_PROCEDURE_REQUIRED = "writeback_procedure_required"
WRITEBACK_SCHEME_INVALID = "writeback_scheme_invalid"
WRITEBACK_SEMICOLON_FORBIDDEN = "writeback_semicolon_forbidden"
WRITEBACK_STATEMENT_FORBIDDEN = "writeback_statement_forbidden"
WRITEBACK_TABLE_REQUIRED = "writeback_table_required"
WRITEBACK_UNDECLARED = "writeback_undeclared"
WRITEBACK_URI_REQUIRED = "writeback_uri_required"
WRITEBACK_WHERE_REQUIRED = "writeback_where_required"

# -- Refusals an operator, not a developer, meets ---------------------------------------------
#
# The gap on `docs/framework-readiness.md` used to say the unregistered remainder "fires only
# when the platform itself is misassembled". Reading all 28 of them showed that was false for
# most: a user who uploads a .doc on a host without LibreOffice, restores a malformed backup,
# presents a broken SSO assertion, or exports an unknown format meets one of these sentences
# directly. They are registered here; what is left really is the misassembly set.
BACKUP_CONFIG_MISSING = "backup_config_missing"
BACKUP_DATABASE_INVALID = "backup_database_invalid"
BACKUP_DATABASE_MISSING = "backup_database_missing"
BACKUP_NAME_INVALID = "backup_name_invalid"
BACKUP_PATH_ESCAPE = "backup_path_escape"
BACKUP_SQLITE_ONLY = "backup_sqlite_only"
DECISION_VALUE_INVALID = "decision_value_invalid"
DOCUMENT_CONVERSION_TIMEOUT = "document_conversion_timeout"
DOCUMENT_CONVERTER_MISSING = "document_converter_missing"
EXPORT_FORMAT_UNSUPPORTED = "export_format_unsupported"
OPERATION_OBJECT_UNRESOLVED = "operation_object_unresolved"
PREFLIGHT_DATA_SOURCE_REQUIRED = "preflight_data_source_required"
PREFLIGHT_OPERATIONS_MISSING = "preflight_operations_missing"
SSO_ASSERTION_PAYLOAD_NOT_OBJECT = "sso_assertion_payload_not_object"
SSO_ASSERTION_PAYLOAD_UNPARSEABLE = "sso_assertion_payload_unparseable"
SSO_ASSERTION_SIGNATURE_UNDECODABLE = "sso_assertion_signature_undecodable"
WRITEBACK_API_BASE_URL_REQUIRED = "writeback_api_base_url_required"
AUDIT_PERIOD_REQUIRED = "audit_period_required"

_OPERATOR_TEMPLATES = {
    "backup_config_missing": ("缺少 config.json",),
    "backup_database_invalid": ("备份中的数据库不是有效的 SQLite 文件",),
    "backup_database_missing": ("备份中找不到数据库文件",),
    "backup_name_invalid": (
        "备份名不合法：需为 1-120 位字母／数字／下划线／连字符／点，且以字母或数字开头（不能包含路径分隔符）。",
    ),
    "backup_path_escape": ("备份路径不在备份目录内",),
    "backup_sqlite_only": ("内置备份仅支持 SQLite 平台库；服务端数据库请使用其原生备份工具。",),
    "decision_value_invalid": ("decision 必须是 approved 或 rejected",),
    "document_conversion_timeout": ("LibreOffice 转换超时（30秒），请手动将 .doc 转换为 .docx 格式后重试。",),
    "document_converter_missing": (
        "未检测到 LibreOffice，无法自动转换 .doc 文件。请手动将 .doc 另存为 .docx 格式，或安装 LibreOffice 后重试。",
    ),
    "export_format_unsupported": ("仅支持 jsonld 或 turtle 导出格式",),
    "operation_object_unresolved": ("无法从业务操作推断业务对象，请显式传入 objectCode",),
    "preflight_data_source_required": ("无法定位数据源，不能进行操作预检",),
    "preflight_operations_missing": ("该数据源尚未登记任何业务操作，无法进行操作预检",),
    "sso_assertion_payload_not_object": ("断言载荷不是对象",),
    "sso_assertion_payload_unparseable": ("断言载荷无法解析",),
    "sso_assertion_signature_undecodable": ("断言签名无法解码",),
    "writeback_api_base_url_required": (
        "真实执行需要配置业务 API 基址 apiBaseUrl；数据库连接地址仅用于元数据和实例读取。",
    ),
    "audit_period_required": ("审计报表必须给出起止时间：覆盖范围不明的报表无法作为审计依据。",),
}

_EXTENSION_TEMPLATES = {
    "aggregate_name_invalid": ("聚合名必须是合法标识符: {name}（规则表达式要按此名引用它）",),
    "aggregate_name_underscore": ("聚合名不能以下划线开头，避免与沙箱内部名冲突",),
    "aggregate_function_unsupported": ("不支持的聚合函数: {name}。可选: {supported}",),
    "aggregate_value_column_required": ("{name} 聚合必须指定 valueColumn",),
    "aggregate_self_column_required": ("excludeSelf 为真时必须指定 selfColumn",),
    "axiom_code_required": ("公理编码不能为空",),
    "axiom_kind_unknown": ("未知公理类型 {kind}，支持: {supported}",),
    "axiom_subject_required": ("公理主体不能为空",),
    "axiom_operand_required": ("{kind} 需要两个操作数，object 不能为空",),
    "axiom_operands_identical": ("{kind} 的两个操作数不能相同: {operand}",),
    "axiom_not_found": ("公理不存在: {axiomCode}",),
    "axiom_reference_format": ("属性引用需为 对象编码.属性编码 形式: {reference}",),
    "axiom_reference_incomplete": ("属性引用不完整: {reference}",),
    "axiom_relation_not_found": ("业务关系不存在: {relationCode}",),
    "axiom_attribute_not_found": ("业务属性不存在: {reference}",),
    "axiom_exclusive_same_object": ("互斥属性必须属于同一对象: {first} / {second}",),
    "writeback_semicolon_forbidden": ("{name}不允许包含分号（多语句会绕过单语句审计）",),
    "writeback_statement_forbidden": ("{name}不允许使用 {statement}：自动化用于推进业务状态，不用于变更结构或权限",),
    "writeback_name_invalid": ("写回名称必须是字母数字、下划线或连字符: {name}",),
    "writeback_kind_unsupported": ("不支持的写回类型: {kind}。可选: {supported}",),
    "writeback_delete_not_allowed": (
        "{name}: 删除类写回必须显式设置 allowDelete=True。自动化用于推进业务状态，销毁数据需要单独的授权决定。",
    ),
    "writeback_procedure_required": ("{name}: call 类写回必须指定 procedure",),
    "writeback_param_name_invalid": ("{name}: 参数名必须是合法标识符: {parameter}",),
    "writeback_table_required": ("{name}: 结构化写回必须指定 table",),
    "writeback_columns_required": ("{name}: {kind} 写回必须指定 columns",),
    "writeback_key_columns_required": (
        "{name}: {kind} 写回必须指定 keyColumns。缺少 WHERE 条件的更新会改写整张表，且事后无法从判定记录看出这一点。",
    ),
    "writeback_where_required": ("{name}: UPDATE／DELETE 语句必须包含 WHERE 条件，否则会作用于整张表。",),
    "writeback_param_missing": ("{name}: 缺少参数 {parameter}。写回不会用 NULL 代替缺失值。",),
    "writeback_param_missing_bare": ("缺少参数 {parameter}。写回不会用 NULL 代替缺失值。",),
    "writeback_scheme_invalid": ("写回 scheme 必须是字母数字或下划线: {scheme}",),
    "writeback_uri_required": ("{scheme}: 必须提供连接串",),
    "writeback_driver_required": ("{scheme}: 必须指定驱动模块",),
    "writeback_undeclared": (
        "{name}: 未声明的写回 {operation}。已声明: {declared}。写回语句必须预先声明，不能由请求构造。",
    ),
    "writeback_driver_missing": ("{scheme}: 写回需要安装驱动 {module}",),
    "writeback_failed": ("{objectCode}/{instanceId}: 写回失败: {detail}",),
    "writeback_no_rows": ("{objectCode}/{instanceId}: 语句执行成功但影响 0 行，目标实例可能不存在或条件不匹配。",),
    "writeback_channel_exists": ("写回通道已存在: {scheme}。要覆盖请显式传 replace=True。",),
    "unit_code_invalid": ("单位编码必须是合法标识符: {unitCode}",),
    "unit_factor_invalid": ("单位换算系数必须为正数: {factor}",),
    "unit_exists": ("单位已存在: {unitCode}。要覆盖请显式传 replace=True。",),
    "unit_unknown": ("未知单位: {unitCode}。已登记: {known}",),
    "unit_dimension_mismatch": (
        "无法在不同量纲间换算: {from}（{fromDimension}）→ {to}（{toDimension}）。这通常意味着建模有误，而不是需要换算。",
    ),
    "derived_code_invalid": ("派生属性编码必须是合法标识符: {name}（规则要按此名引用它）",),
    "derived_code_underscore": ("派生属性编码不能以下划线开头，避免与沙箱内部名冲突",),
    "derived_expression_invalid": ("派生表达式不可执行: {expression}",),
    "derived_column_conflict": ("属性 {attributeCode} 已绑定来源列，不能改为派生属性。请换一个编码，或先解除映射。",),
    "derived_attribute_not_found": ("属性不存在: {objectCode}.{attributeCode}",),
    "cross_source_name_invalid": ("跨源对应名称必须是合法标识符: {name}",),
    "cross_source_object_required": ("{name}: 必须指定主源业务对象",),
    "cross_source_source_required": ("{name}: 必须指定副源数据源 id",),
    "cross_source_match_required": (
        "{name}: 必须声明至少一个匹配列对。跨源判定会把「这两行是同一实例」写进判定链，因此它必须是声明的，不能是推断的。",
    ),
    "cross_source_conflict_unsupported": ("{name}: 不支持的冲突策略 {strategy}。可选: {supported}",),
    "cross_source_object_not_found": ("主源业务对象不存在: {objectCode}",),
    "cross_source_source_not_found": ("副源数据源不存在: {dataSourceId}",),
    "cross_source_value_conflict": (
        "字段 {field} 在两个数据源中取值不同（主源={primary}，副源={secondary}），无法参与比较。请在跨源对应中声明冲突策略，或修正源数据。",
    ),
    "event_code_invalid": ("事件编码必须是合法标识符: {eventCode}",),
    "event_name_required": ("事件名称不能为空",),
    "event_category_unsupported": ("不支持的事件类别: {category}。可选: {supported}",),
    "event_payload_field_invalid": ("载荷字段名必须是合法标识符: {field}",),
    "event_type_undeclared": (
        "未声明的事件类型: {objectCode}.{eventCode}。请先声明事件类型，否则历史将无法按类型检索。",
    ),
    "sql_source_type_invalid": ("数据源类型必须是字母数字或下划线: {sourceType}",),
    "sql_driver_not_declared": ("{sourceType} 未声明驱动模块",),
    "sql_driver_no_connect": ("驱动 {module} 没有 {attribute}()，无法建立连接。",),
    "resolver_identifier_invalid": (
        "{kind}不合法: {value}。只允许字母或下划线开头的字母、数字、下划线，最长 64 字符。",
    ),
    "resolver_joins_required": ("joined_tables 解析器至少需要一个 joins 配置",),
    "resolver_discriminator_required": ("discriminated 解析器必须指定判别值",),
    "resolver_query_required": ("custom_sql 解析器必须提供 query",),
    "resolver_query_kind": ("custom_sql 只允许 select 或 with 查询",),
    "resolver_query_semicolon": ("custom_sql 不允许包含分号",),
    "resolver_custom_unsupported": ("运行时不支持自定义查询",),
    "word_support_missing_bare": ("解析 Word 文档需要安装 python-docx。",),
    "registry_name_required": ("{kind}的名称不能为空",),
    "registry_name_taken": ("{kind} '{name}' 已被占用。如确实要覆盖，请显式传入 replace=True。",),
    "registry_kind_unsupported": ("不支持的{kind}: {name}。当前已注册: {registered}",),
    "rest_resource_name_invalid": ("资源名必须是字母数字或下划线: {name}",),
    "rest_list_path_invalid": ("{name} 的 listPath 必须以 / 开头: {path}",),
    "rest_fields_required": ("{name} 必须声明字段列表：REST 响应没有可供发现的模式",),
    "rest_key_not_declared": ("{name} 的主键 {key} 不在已声明字段中",),
    "rest_resources_required": ("{name} 未声明任何资源",),
    "rest_resource_duplicate": ("{name} 存在重名资源: {duplicates}",),
    "rest_resource_undeclared": ("未声明的资源: {name}。已声明: {declared}",),
    "rest_items_path_missing": ("响应中找不到 itemsPath 片段 {path}",),
    "rest_response_not_list": ("响应不是对象列表: {detail}",),
    "rest_request_failed_status": ("请求 {operation} 返回 {status}: {detail}",),
    "rest_request_failed": ("请求 {operation} 失败: {detail}",),
    "rest_response_not_json": ("{name} 返回的不是 JSON",),
    "rest_no_collection_endpoint": (
        "OpenAPI 文档中没有可用于声明的集合端点（需要返回对象数组的 GET 端点）。请手工声明 RestResource。",
    ),
    "rule_function_name_invalid": ("规则函数名必须是合法标识符: {name}",),
    "rule_function_name_underscore": ("规则函数名不能以下划线开头，避免与沙箱内部名冲突: {name}",),
    "rule_function_not_callable": ("规则函数 {name} 必须可调用",),
    "rule_expression_node_forbidden": ("不允许的规则表达式节点: {node}",),
    "rule_function_no_kwargs": ("规则函数不支持关键字参数",),
    "rule_expression_attribute_forbidden": ("不允许访问内部属性: {attribute}",),
    "dialect_name_invalid": ("方言名必须是字母数字或下划线: {name}",),
    "dialect_paramstyle_unsupported": ("不支持的参数风格: {style}。可选: format、qmark、numeric",),
    "dialect_paging_unsupported": ("不支持的分页风格: {style}。可选: limit_offset、fetch_first",),
    "dialect_quote_required": ("标识符引号不能为空",),
    "dialect_exists": ("方言已存在: {name}。要覆盖请显式传 replace=True。",),
    "dialect_unknown": ("未知 SQL 方言: {name}。已登记: {registered}",),
    "moment_required": ("{what}不能为空",),
    "moment_unparseable": ("无法解析{what}: {value}。请使用 YYYY-MM-DD 或 YYYY-MM-DD HH:MM:SS。",),
    "temporal_schema_missing": ("时态表尚未创建，请先运行 init_temporal_schema()。",),
    "hierarchy_self_parent": ("对象不能是自身的子类型: {objectCode}",),
    "hierarchy_too_deep": ("类型层级超过 {depth} 层，请检查是否存在环。",),
    "value_mapping_raw_required": ("原始值不能为空",),
    "value_mapping_state_required": ("语义状态名不能为空",),
}
TEMPLATES.update(_EXTENSION_TEMPLATES)
TEMPLATES.update(_OPERATOR_TEMPLATES)


# **One sentence, one code.** Two codes naming the identical sentence cannot both be returned by
# `identify` -- it returns the first match -- so the second is a translation the console would
# never show and, worse, an entry that reads as coverage. Where two modules raise the same
# refusal, they share the code; `tests/test_error_codes.py` fails on any sentence claimed twice.
def _compile(template: str) -> tuple[re.Pattern[str], tuple[str, ...]]:
    """A template as a regex plus the fact names in the order they appear.

    Built by escaping the literal parts and inserting a capturing group for each `{name}`,
    anchored at both ends. Anchoring matters more than it looks: an unanchored pattern for
    `本体不存在` would also match `本体不存在: 1`, and whichever was tried first would
    decide the facts -- so `identify` tries the exact templates before the parameterised
    ones and relies on this to keep them apart.
    """
    names = tuple(re.findall(r"\{(\w+)\}", template))
    parts = re.split(r"\{\w+\}", template)
    pattern = "^" + "(.*?)".join(re.escape(part) for part in parts) + "$"
    return re.compile(pattern, re.DOTALL), names


_EXACT: dict[str, str] = {}
_PATTERNS: list[tuple[str, re.Pattern[str], tuple[str, ...]]] = []

for _code, _templates in TEMPLATES.items():
    for _template in _templates:
        if "{" in _template:
            _pattern, _names = _compile(_template)
            _PATTERNS.append((_code, _pattern, _names))
        else:
            _EXACT[_template] = _code

# Longest literal first, so a template that begins with another template's text is tried
# before the shorter one it would otherwise be mistaken for.
_PATTERNS.sort(key=lambda entry: max(len(part) for part in entry[1].pattern.split("(.*?)")), reverse=True)


def identify(sentence: str) -> tuple[str, dict[str, str]]:
    """The code and facts for one of this platform's own refusals, or `("", {})`.

    An unidentified sentence keeps the empty code on purpose. The console then shows the
    sentence the server wrote, which is still true and still readable -- the failure mode of
    guessing here would be a wrong translation attached to a right message.
    """
    if not sentence:
        return "", {}
    exact = _EXACT.get(sentence)
    if exact:
        return exact, {}
    for code, pattern, names in _PATTERNS:
        match = pattern.match(sentence)
        if match:
            return code, dict(zip(names, match.groups(), strict=True))
    return "", {}


def sentence_for(code: str, **facts: Any) -> str:
    """The platform's own sentence for a code, with its facts filled in.

    **No template may name a fact `code`.** `sentence_for(code, **facts)` would raise
    `TypeError: got multiple values for argument 'code'`, and the first version of the
    extension-author batch did exactly that: `公理不存在: {code}` is a natural way to write that
    sentence, and the collision surfaces as a TypeError from a function three layers away from
    the template. Renamed to `axiomCode` and friends.
    """
    """The platform's own sentence for a code, with its facts filled in.

    For tests and for callers that need the sentence a console would have been given. Raises
    on a code that is not registered: a misspelled code here is a typo in a registry entry,
    not a runtime condition, and `tests/test_error_codes.py` exercises every code through
    this function so a template with a fact nobody supplies cannot ship.
    """
    templates = TEMPLATES.get(code)
    if not templates:
        raise KeyError(f"未注册的错误码: {code}")
    return templates[0].format(**facts)


def decorate(detail: Any) -> dict[str, Any]:
    """The response body for a refused request, with a code when the sentence has one.

    `detail` is passed through untouched whatever happens to it: FastAPI allows a structured
    detail, the console reads it, and a refusal nobody has named yet must not start rendering
    differently just because it has no code.
    """
    body: dict[str, Any] = {"detail": detail}
    if not isinstance(detail, str):
        return body
    code, facts = identify(detail)
    if code:
        body["code"] = code
        if facts:
            body["facts"] = facts
    return body


# Defined last, after every constant it names. It sat in the middle of the file while every
# constant was declared above it; the extension-author batch is appended at the end, and a tuple
# that references names defined below it is a NameError at import.
CODES: tuple[str, ...] = (
    "model_draft_required",
    "model_identifier_invalid",
    "model_name_required",
    "model_identity_immutable",
    "model_attribute_collision",
    "model_element_missing",
    "model_element_exists",
    "model_dependencies",
    "model_binding_invalid",
    "model_type_invalid",
    AUTH_LOGIN_FAILED,
    AUTH_ACCOUNT_DISABLED,
    AUTH_CURRENT_PASSWORD_WRONG,
    AUTH_PASSWORD_TOO_SHORT,
    AUTH_USERNAME_REQUIRED,
    AUTH_TOKEN_MISSING,
    AUTH_FORBIDDEN,
    AUTH_TOKEN_INVALID,
    AUTH_TOKEN_EXPIRED,
    AUTH_TOKEN_REVOKED,
    AUTH_USER_NOT_FOUND,
    AUTH_USER_STATUS_INVALID,
    USER_SELF_DISABLE,
    USER_ROLE_SELF_ADMIN_LOCKOUT,
    USER_SELF_DELETE,
    API_KEY_NAME_INVALID,
    API_KEY_ROLE_UNSUPPORTED,
    API_KEY_EXPIRY_INVALID,
    API_KEY_NAME_EXISTS,
    API_KEY_NOT_FOUND,
    API_KEY_SESSION_ONLY,
    TOOL_EXECUTION_NOT_FOUND,
    ONTOLOGY_NOT_FOUND,
    DATA_SOURCE_NOT_FOUND,
    OBJECT_NOT_FOUND,
    INSTANCE_NOT_FOUND,
    RULE_NOT_FOUND,
    CONVERSATION_NOT_FOUND,
    WORKFLOW_NOT_FOUND,
    BACKUP_NOT_FOUND,
    KNOWLEDGE_ENTRY_NOT_FOUND,
    OBJECT_NOT_BOUND_TO_SOURCE,
    OBJECT_NOT_BOUND_TO_TABLE,
    SOURCE_TABLE_NOT_SCANNED,
    NO_OBJECTS_MODELLED,
    PUBLISH_NEEDS_CONFIRMED_MAPPINGS,
    PUBLISHED_MAPPINGS_IMMUTABLE,
    PUBLISHED_RULES_IMMUTABLE,
    PUBLISHED_RULES_UNDELETABLE,
    PUBLISHED_KNOWLEDGE_IMMUTABLE,
    MODEL_VERSION_IMMUTABLE,
    PUBLISHED_CANNOT_REGENERATE,
    DERIVE_REQUIRES_PUBLISHED,
    MAPPINGS_STILL_PENDING,
    ONTOLOGY_NOT_PUBLISHABLE,
    ONTOLOGY_VERSION_EXISTS,
    ONTOLOGY_VERSION_INVALID,
    RELEASE_GATE_BLOCKED,
    MAPPING_NOT_FOUND,
    MAPPING_REVIEW_SELECTION_INVALID,
    MAPPING_REVIEW_SELECTION_MISSING,
    MAPPING_REVIEW_SELECTION_STALE,
    CODEGEN_REQUIRES_PUBLISHED,
    CODEGEN_NO_OBJECTS,
    CODEGEN_IDENTIFIER_INVALID,
    CODEGEN_TYPE_COLLISION,
    CODEGEN_FIELD_COLLISION,
    BUNDLE_INVALID,
    BUNDLE_REQUIRES_PUBLISHED,
    BUNDLE_SOURCE_BINDING_INCOMPLETE,
    BUNDLE_SOURCE_TABLE_MISSING,
    BUNDLE_SOURCE_COLUMN_MISSING,
    BUNDLE_LIMIT_EXCEEDED,
    RULE_SCOPE_OBJECT_NOT_FOUND,
    RULE_TYPE_UNSUPPORTED,
    RULE_SEVERITY_UNSUPPORTED,
    RULE_EXPRESSION_NOT_EXECUTABLE,
    RULE_OVERRIDE_NOT_SUPERIOR,
    RULE_OVERRIDE_SELF,
    RULE_OVERRIDDEN_MISSING,
    PUBLISHED_AGGREGATION_IMMUTABLE,
    PUBLISHED_DERIVED_ATTRIBUTE_IMMUTABLE,
    PUBLISHED_UNIT_IMMUTABLE,
    PUBLISHED_CROSS_SOURCE_IMMUTABLE,
    PUBLISHED_EVENT_TYPE_IMMUTABLE,
    PUBLISHED_INSTANCE_RESOLVER_IMMUTABLE,
    PUBLISHED_TYPE_HIERARCHY_IMMUTABLE,
    PUBLISHED_VALUE_MAPPING_IMMUTABLE,
    SOURCE_DIRECTORY_REQUIRED,
    SOURCE_DIRECTORY_MISSING,
    SOURCE_FILE_MISSING,
    MYSQL_URI_FORMAT,
    OPENAPI_PATHS_MISSING,
    OPENAPI_URL_INVALID,
    OPENAPI_URL_NOT_JSON,
    TEST_CONNECTION_INPUT_REQUIRED,
    UPLOAD_FORMAT_UNSUPPORTED,
    DOCUMENT_TITLE_REQUIRED,
    DOCUMENT_ALREADY_IMPORTED,
    WORD_NO_RULES_FOUND,
    WORD_NOT_A_DOCX,
    WORD_SUPPORT_MISSING,
    SCOPE_OBJECT_REQUIRED,
    NO_ONTOLOGY_TO_EXPLAIN,
    DATA_SOURCE_NOT_READY,
    INSTANCE_HINT_REQUIRED,
    MODEL_KEY_MISSING,
    MODEL_AUTH_STYLE_UNSUPPORTED,
    MODEL_AUTH_HEADER_REQUIRED,
    MODEL_RESPONSE_NOT_JSON,
    TENANT_ID_REQUIRED,
    TENANT_ID_INVALID,
    QUOTA_RESOURCE_UNKNOWN,
    QUOTA_LIMIT_NEGATIVE,
    CROSS_TENANT_ACCESS,
    SSO_GROUP_REQUIRED,
    SSO_ROLE_UNKNOWN,
    SSO_MAPPING_MISSING,
    SSO_IDENTITY_UNMAPPED,
    SSO_NOT_ENABLED,
    SSO_ALGORITHM_UNSUPPORTED,
    SSO_ASSERTION_EXPIRED,
    SSO_ASSERTION_NO_EXPIRY,
    SSO_ASSERTION_MALFORMED,
    SSO_SIGNATURE_INVALID,
    SSO_ISSUER_MISMATCH,
    SSO_AUDIENCE_MISMATCH,
    WORKFLOW_NOT_CONFIGURED,
    INSTANCE_NOT_IN_WORKFLOW,
    INSTANCE_ALREADY_IN_WORKFLOW,
    TRANSITION_NOT_ALLOWED,
    GUARD_REJECTED,
    QUESTION_REQUIRED,
    FILE_NAME_REQUIRED,
    FILE_CONTENT_EMPTY,
    UNSUPPORTED_STATUS,
    RULE_FUNCTION_NOT_ALLOWED,
    MIGRATION_FAILED,
    SCAFFOLD_PROJECT_NAME_INVALID,
    SCAFFOLD_FILES_EXIST,
    SCAFFOLD_EXTENSION_UNKNOWN,
    ROLE_CODE_REQUIRED,
    ROLE_NAME_REQUIRED,
    ROLE_EXISTS,
    ROLE_CAPABILITY_UNKNOWN,
    ROLE_CAPABILITY_REQUIRED,
    ROLE_NOT_FOUND,
    ROLE_SYSTEM_IMMUTABLE,
    ROLE_SELF_ADMIN_LOCKOUT,
    ROLE_IN_USE,
    GLOSSARY_TERM_REQUIRED,
    GLOSSARY_TERM_INVALID,
    GLOSSARY_KIND_UNSUPPORTED,
    GLOSSARY_STATUS_INVALID,
    GLOSSARY_WEIGHT_INVALID,
    GLOSSARY_OBJECT_UNBOUND,
    GLOSSARY_NAME_CONFLICT,
    GLOSSARY_TERM_EXISTS,
    GLOSSARY_TERM_NOT_FOUND,
    GLOSSARY_QUERY_REQUIRED,
    VALUE_TYPE_IDENTIFIER_INVALID,
    VALUE_TYPE_NAME_REQUIRED,
    VALUE_TYPE_BASE_UNSUPPORTED,
    VALUE_TYPE_STATUS_INVALID,
    VALUE_TYPE_ENUM_LIST_INVALID,
    VALUE_TYPE_ENUM_LIMIT,
    VALUE_TYPE_ENUM_VALUE_INVALID,
    VALUE_TYPE_ENUM_VALUE_EMPTY,
    VALUE_TYPE_ENUM_VALUE_LENGTH,
    VALUE_TYPE_ENUM_DUPLICATE,
    VALUE_TYPE_ENUM_BASE_INVALID,
    VALUE_TYPE_PATTERN_BASE_INVALID,
    VALUE_TYPE_PATTERN_TOO_LONG,
    VALUE_TYPE_PATTERN_INVALID,
    VALUE_TYPE_RANGE_BASE_INVALID,
    VALUE_TYPE_LENGTH_BASE_INVALID,
    VALUE_TYPE_BOUND_INVALID,
    VALUE_TYPE_BOUND_ORDER,
    VALUE_TYPE_LENGTH_INTEGER,
    VALUE_TYPE_LENGTH_BOUNDS,
    VALUE_TYPE_LENGTH_ORDER,
    VALUE_TYPE_EXAMPLE_INVALID,
    VALUE_TYPE_EXISTS,
    VALUE_TYPE_NOT_FOUND,
    VALUE_TYPE_IN_USE,
    VALUE_TYPE_ARCHIVED,
    VALUE_TYPE_INCOMPATIBLE,
    METRIC_CODE_INVALID,
    METRIC_NAME_INVALID,
    METRIC_DESCRIPTION_INVALID,
    METRIC_OBJECT_NOT_FOUND,
    METRIC_AGGREGATION_UNSUPPORTED,
    METRIC_MEASURE_FORBIDDEN,
    METRIC_MEASURE_REQUIRED,
    METRIC_MEASURE_NOT_FOUND,
    METRIC_MEASURE_TYPE_INVALID,
    METRIC_DIMENSION_INVALID,
    METRIC_DIMENSION_DUPLICATE,
    METRIC_DIMENSION_LIMIT,
    METRIC_DIMENSION_NOT_FOUND,
    METRIC_FILTER_INVALID,
    METRIC_FILTER_NOT_EXECUTABLE,
    METRIC_FILTER_UNKNOWN,
    METRIC_STATUS_INVALID,
    METRIC_EXISTS,
    METRIC_NOT_FOUND,
    METRIC_NOTE_INVALID,
    METRIC_WRITE_BLOCKED,
    METRIC_TRANSITION_INVALID,
    ANALYTICS_EXPRESSION_UNSUPPORTED,
    ANALYTICS_BOOKMARK_INVALID,
    ANALYTICS_ADAPTER_UNSUPPORTED,
    ANALYTICS_OBJECT_REQUIRED,
    ANALYTICS_QUESTION_INVALID,
    OPERATION_CODE_INVALID,
    OPERATION_NAME_INVALID,
    OPERATION_DESCRIPTION_INVALID,
    OPERATION_OBJECT_NOT_FOUND,
    OPERATION_TYPE_UNSUPPORTED,
    OPERATION_ATTRIBUTE_INVALID,
    OPERATION_ATTRIBUTE_DUPLICATE,
    OPERATION_ATTRIBUTE_NOT_FOUND,
    OPERATION_PRECONDITION_INVALID,
    OPERATION_PRECONDITION_NOT_EXECUTABLE,
    OPERATION_PRECONDITION_UNKNOWN,
    OPERATION_REVIEW_ROLE_INVALID,
    OPERATION_EXISTS,
    OPERATION_NOT_FOUND,
    AGGREGATE_FUNCTION_UNSUPPORTED,
    AGGREGATE_NAME_INVALID,
    AGGREGATE_NAME_UNDERSCORE,
    AGGREGATE_SELF_COLUMN_REQUIRED,
    AGGREGATE_VALUE_COLUMN_REQUIRED,
    AXIOM_ATTRIBUTE_NOT_FOUND,
    AXIOM_CODE_REQUIRED,
    AXIOM_EXCLUSIVE_SAME_OBJECT,
    AXIOM_KIND_UNKNOWN,
    AXIOM_NOT_FOUND,
    AXIOM_OPERAND_REQUIRED,
    AXIOM_OPERANDS_IDENTICAL,
    AXIOM_REFERENCE_FORMAT,
    AXIOM_REFERENCE_INCOMPLETE,
    AXIOM_RELATION_NOT_FOUND,
    AXIOM_SUBJECT_REQUIRED,
    CROSS_SOURCE_CONFLICT_UNSUPPORTED,
    CROSS_SOURCE_MATCH_REQUIRED,
    CROSS_SOURCE_NAME_INVALID,
    CROSS_SOURCE_OBJECT_NOT_FOUND,
    CROSS_SOURCE_OBJECT_REQUIRED,
    CROSS_SOURCE_SOURCE_NOT_FOUND,
    CROSS_SOURCE_SOURCE_REQUIRED,
    CROSS_SOURCE_VALUE_CONFLICT,
    DERIVED_ATTRIBUTE_NOT_FOUND,
    DERIVED_CODE_INVALID,
    DERIVED_CODE_UNDERSCORE,
    DERIVED_COLUMN_CONFLICT,
    DERIVED_EXPRESSION_INVALID,
    DIALECT_EXISTS,
    DIALECT_NAME_INVALID,
    DIALECT_PAGING_UNSUPPORTED,
    DIALECT_PARAMSTYLE_UNSUPPORTED,
    DIALECT_QUOTE_REQUIRED,
    DIALECT_UNKNOWN,
    EVENT_CATEGORY_UNSUPPORTED,
    EVENT_CODE_INVALID,
    EVENT_NAME_REQUIRED,
    EVENT_PAYLOAD_FIELD_INVALID,
    EVENT_TYPE_UNDECLARED,
    HIERARCHY_SELF_PARENT,
    HIERARCHY_TOO_DEEP,
    MOMENT_REQUIRED,
    MOMENT_UNPARSEABLE,
    REGISTRY_KIND_UNSUPPORTED,
    REGISTRY_NAME_REQUIRED,
    REGISTRY_NAME_TAKEN,
    RESOLVER_CUSTOM_UNSUPPORTED,
    RESOLVER_DISCRIMINATOR_REQUIRED,
    RESOLVER_IDENTIFIER_INVALID,
    RESOLVER_JOINS_REQUIRED,
    RESOLVER_QUERY_KIND,
    RESOLVER_QUERY_REQUIRED,
    RESOLVER_QUERY_SEMICOLON,
    REST_FIELDS_REQUIRED,
    REST_ITEMS_PATH_MISSING,
    REST_KEY_NOT_DECLARED,
    REST_LIST_PATH_INVALID,
    REST_NO_COLLECTION_ENDPOINT,
    REST_REQUEST_FAILED,
    REST_REQUEST_FAILED_STATUS,
    REST_RESOURCE_DUPLICATE,
    REST_RESOURCE_NAME_INVALID,
    REST_RESOURCE_UNDECLARED,
    REST_RESOURCES_REQUIRED,
    REST_RESPONSE_NOT_JSON,
    REST_RESPONSE_NOT_LIST,
    RULE_EXPRESSION_ATTRIBUTE_FORBIDDEN,
    RULE_EXPRESSION_NODE_FORBIDDEN,
    RULE_FUNCTION_NAME_INVALID,
    RULE_FUNCTION_NAME_UNDERSCORE,
    RULE_FUNCTION_NO_KWARGS,
    RULE_FUNCTION_NOT_CALLABLE,
    SQL_DRIVER_NO_CONNECT,
    SQL_DRIVER_NOT_DECLARED,
    SQL_SOURCE_TYPE_INVALID,
    TEMPORAL_SCHEMA_MISSING,
    UNIT_CODE_INVALID,
    UNIT_DIMENSION_MISMATCH,
    UNIT_EXISTS,
    UNIT_FACTOR_INVALID,
    UNIT_UNKNOWN,
    VALUE_MAPPING_RAW_REQUIRED,
    VALUE_MAPPING_STATE_REQUIRED,
    WORD_SUPPORT_MISSING_BARE,
    WRITEBACK_CHANNEL_EXISTS,
    WRITEBACK_COLUMNS_REQUIRED,
    WRITEBACK_DELETE_NOT_ALLOWED,
    WRITEBACK_DRIVER_MISSING,
    WRITEBACK_DRIVER_REQUIRED,
    WRITEBACK_FAILED,
    WRITEBACK_KEY_COLUMNS_REQUIRED,
    WRITEBACK_KIND_UNSUPPORTED,
    WRITEBACK_NAME_INVALID,
    WRITEBACK_NO_ROWS,
    WRITEBACK_PARAM_MISSING,
    WRITEBACK_PARAM_MISSING_BARE,
    WRITEBACK_PARAM_NAME_INVALID,
    WRITEBACK_PROCEDURE_REQUIRED,
    WRITEBACK_SCHEME_INVALID,
    WRITEBACK_SEMICOLON_FORBIDDEN,
    WRITEBACK_STATEMENT_FORBIDDEN,
    WRITEBACK_TABLE_REQUIRED,
    WRITEBACK_UNDECLARED,
    WRITEBACK_URI_REQUIRED,
    WRITEBACK_WHERE_REQUIRED,
    AUDIT_PERIOD_REQUIRED,
    BACKUP_CONFIG_MISSING,
    BACKUP_DATABASE_INVALID,
    BACKUP_DATABASE_MISSING,
    BACKUP_NAME_INVALID,
    BACKUP_PATH_ESCAPE,
    BACKUP_SQLITE_ONLY,
    DECISION_VALUE_INVALID,
    DOCUMENT_CONVERSION_TIMEOUT,
    DOCUMENT_CONVERTER_MISSING,
    EXPORT_FORMAT_UNSUPPORTED,
    OPERATION_OBJECT_UNRESOLVED,
    PREFLIGHT_DATA_SOURCE_REQUIRED,
    PREFLIGHT_OPERATIONS_MISSING,
    SSO_ASSERTION_PAYLOAD_NOT_OBJECT,
    SSO_ASSERTION_PAYLOAD_UNPARSEABLE,
    SSO_ASSERTION_SIGNATURE_UNDECODABLE,
    WRITEBACK_API_BASE_URL_REQUIRED,
)
