# 通过 MCP 进行本体建模

> 让智能体扫描数据库、生成与调整本体、定义指标、审核映射并请求发布——调用的是控制台同一套受治理服务。

返回 [中文 README](../README.zh-CN.md) · [English](mcp.md)

## 启动服务

服务使用 stdio 传输：JSON-RPC 2.0，每行一条消息，协议版本 `2024-11-05`。诊断信息只写
stderr，stdout 只输出协议帧。

```bash
aletheia --platform-db /absolute/path/platform.sqlite3 mcp --actor claude-code
```

也可以不经过 CLI：

```bash
python -m ontology_platform.mcp_server \
  --platform-db /absolute/path/platform.sqlite3 --actor claude-code
```

在 MCP 客户端里使用绝对路径注册：

```json
{
  "mcpServers": {
    "aletheia": {
      "command": "/absolute/path/.venv/bin/aletheia",
      "args": [
        "--platform-db", "/absolute/path/platform.sqlite3",
        "mcp", "--actor", "claude-code", "--role", "analyst"
      ]
    }
  }
}
```

## 建模闭环

| 步骤 | 工具 | 作用 |
|---|---|---|
| 1 | `list_data_sources` | 列出已登记数据源，凭据已脱敏 |
| 2 | `scan_data_source` | 刷新表、字段、主键、外键与字段画像 |
| 3 | `generate_ontology_draft` | 从扫描元数据生成本体草案 |
| 4 | `get_ontology` / `model_catalog` | 读取生成的模型与可绑定的来源字段 |
| 5 | `save_model_element` / `delete_model_element` | 调整对象、属性与关系，带依赖检查与审计 |
| 6 | `create_value_type` / `create_metric` | 声明可复用值类型与受治理的指标公式 |
| 7 | `list_semantic_mappings` / `review_semantic_mapping` | 读取证据并记录审核结论 |
| 8 | `publish_ontology` | 仅在 `confirm: true` 且发布门禁通过时发布 |

其余工具覆盖同一交付面：`certify_metric`、`deprecate_metric`、`restore_metric`、
`validate_rule_expression`、`export_ontology_bundle`、`import_ontology_bundle`、
`generate_typescript`，以及问数工具 `plan_analytics_query`、`run_analytics_query`、
`list_analytics_bookmarks`、`save_analytics_bookmark` 与 `run_analytics_bookmark`。
问数工具使用 `--role` 指定的平台角色判断对象与行级数据权限。

MCP 还提供 `auto_match_object_mappings`，对单个对象只按同名或已绑定字段创建待审映射。
此外提供 `list_operation_types`、`create_operation_type`、`update_operation_type`、
`delete_operation_type` 与 `list_constraints`；新增 `list_operation_bindings` 查看操作是否精确
绑定到 `object.operation` 来源 API，以及 `preflight_operation` 在规则沙箱中求值输入与前置
条件、返回绑定缺口和工作流复核要求，不发送 HTTP 请求或写回数据库。工具目录共 36 项，
以 `tools/list` 为准。

## 工具目录

**发现与建模**

| 工具 | 作用 |
|---|---|
| `list_data_sources` | 列出已登记数据源，凭据脱敏 |
| `scan_data_source` | 刷新表、字段、主外键与字段画像 |
| `generate_ontology_draft` | 从已扫描数据源生成本体草案 |
| `list_ontologies` | 列出版本、对象数与状态 |
| `get_ontology` | 读取对象、属性、关系、映射、规则、值类型与指标 |
| `model_catalog` | 列出声明可绑定的来源表与字段 |
| `save_model_element` | 新增或修改草案对象、属性、关系 |
| `delete_model_element` | 删除草案中未被引用的声明 |
| `auto_match_object_mappings` | 对同名或已绑定字段创建待审映射 |

**类型、指标与操作**

| 工具 | 作用 |
|---|---|
| `list_value_types` | 列出可复用语义值类型 |
| `create_value_type` | 声明枚举、正则、范围或长度值类型 |
| `list_metrics` | 列出受治理指标口径 |
| `create_metric` | 声明带沙箱过滤的指标公式 |
| `certify_metric` | 认证指标并可附审核意见 |
| `deprecate_metric` | 弃用指标但保留历史 |
| `restore_metric` | 把已弃用指标恢复为草案 |
| `list_operation_types` | 列出业务操作声明 |
| `create_operation_type` | 声明输入输出属性、前置条件与复核策略 |
| `update_operation_type` | 修改草案操作 |
| `delete_operation_type` | 删除草案操作 |
| `list_operation_bindings` | 区分 `object.operation` 精确绑定与仅编码同名候选 |
| `preflight_operation` | 求值输入与沙箱前置条件，不执行 API |
| `list_constraints` | 汇总规则、公理与工作流守卫 |

**审核与交付**

| 工具 | 作用 |
|---|---|
| `list_semantic_mappings` | 读取表／字段／值映射审核队列 |
| `review_semantic_mapping` | 查看证据后审核单条映射 |
| `review_semantic_mappings` | 审核显式 ID；只有 `confirmAll: true` 才审核全部待审 |
| `validate_rule_expression` | 校验表达式语法与引用名，不保存 |
| `export_ontology_bundle` | 导出已发布本体的完整模型包 |
| `import_ontology_bundle` | 导入为新草案并按 key 重绑来源 |
| `generate_typescript` | 生成 TypeScript 模型与 SDK |
| `publish_ontology` | 仅在 `confirm: true` 且门禁通过时发布 |

**有依据的智能问数**

| 工具 | 作用 |
|---|---|
| `plan_analytics_query` | 问题转成可见的权限感知计划与 SQL |
| `run_analytics_query` | 执行只读计划，返回行与图表规格 |
| `list_analytics_bookmarks` | 列出收藏看板与查询计划 |
| `save_analytics_bookmark` | 收藏问题、计划与图表 |
| `run_analytics_bookmark` | 按当前角色权限重新计划并执行 |

## 智能体可以怎样使用

```text
列出我的数据源，扫描合同数据库，然后生成本体草案。
检查推断出的业务对象。只有当来源表确实代表合同时，才把对象 t_contract 改名为 Contract。
为合同金额声明一个数值型指标 ActiveContractAmount，只统计生效中的合同。
在审核任何内容之前，先给我看待审映射及其证据。
```

每一次写入都用启动时的 actor 记录审计。批量审核工具要求显式 `mappingIds`；只有传
`confirmAll: true` 才会审核整个待审队列。发布工具必须传 `confirm: true`。

## 信任边界

这是本机操作员工具，不是远程多用户端点。它直接打开平台库，因此权限等同于启动它的操作员。
它不接受智能体提供的凭据，不暴露连接串密码，也不实现第二套权限模型。若智能体应只有更小
权限，请指向已经收窄范围的平台库，或通过具有独立认证的 HTTP 集成暴露能力。

## 诊断

`tools/list` 是权威的工具目录，客户端不应硬编码。工具失败返回 `isError: true` 和平台自己的
可操作句子，智能体可据此修正请求。非法 JSON 返回 JSON-RPC `-32700`；未知方法返回
`-32601`；未知工具与参数错误返回 `-32602`。
