# 有依据的智能问数与收藏看板

> 问题先落到本体与指标，再生成 SQL；查询计划、调用者的行级过滤、结果和图表是一条可见的链。

返回 [中文 README](../README.zh-CN.md) · [English](analytics.md)

## 查询链路

控制台与 MCP 的 `run_analytics_query` 共用同一实现：

```text
问题
  -> 业务对象 + 已治理指标（否则明确标记为推断）
  -> 业务名称映射到已扫描的来源字段
  -> 参数化只读 SQL
  + 角色能力与行级过滤
  -> 结果行
  -> 图表规格
  -> 可选的看板与取数逻辑
```

系统不接受调用方直接提供 SQL。标识符来自已扫描元数据并由来源方言引用；字面量变成绑定参数。
过滤表达式若调用函数、引用没有存储字段的派生属性，或使用白名单之外的节点，就会被拒绝——
静默放宽行级过滤等于数据泄露。

## 接口

| 操作 | 路径 |
|---|---|
| 只生成计划，不读取数据 | `POST /ontologies/{id}/analytics/plan` |
| 生成计划并执行 | `POST /ontologies/{id}/analytics/query` |
| 列出收藏看板 | `GET /ontologies/{id}/analytics/bookmarks` |
| 保存看板 | `POST /ontologies/{id}/analytics/bookmarks` |
| 按当前权限重新计划并运行 | `POST /ontologies/{id}/analytics/bookmarks/{viewId}/run` |
| 删除看板 | `DELETE /ontologies/{id}/analytics/bookmarks/{viewId}` |

```bash
curl -fsS -X POST http://127.0.0.1:8000/ontologies/1/analytics/query \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"question":"有效合同金额是多少？","metricCode":"ActiveContractAmount","chartType":"bar"}'
```

响应包含 `plan.sql`、`plan.parameters`、`plan.permissionFilterExpression`、
`plan.explanation`、`rows`、`rowCount`、`truncated` 与 `chart`。如果问题无法被本体和指标
可靠解释，返回 `requiresClarification: true`、原因和建议，而不是猜一个数字。

## 支持的过滤表达式

编译器刻意只接受 SQL 的一个小集合：

- 比较：`==`、`!=`、`<`、`<=`、`>`、`>=`
- 布尔组合：`and`、`or`、`not`
- 算术：`+`、`-`、`*`、`/`、`%`
- 字符串、数字、布尔值与 `null`
- 业务属性名，映射到已扫描的来源字段

不支持连接、子查询、函数调用或原始标识符。需要连接的数字应声明为持有度量属性的对象上的
指标，或通过受控聚合物化。

## 收藏看板

看板保存问题、指标编码、生成的查询计划（含 SQL 与参数）和图表规格。运行时按当前角色权限
重新生成计划，而不是重放一份过期 SQL——权限策略变化不能被旧看板绕过。

只有创建者或管理员可以删除看板；保存与删除均写入审计。

## MCP

智能体可使用 `plan_analytics_query`、`run_analytics_query`、
`list_analytics_bookmarks`、`save_analytics_bookmark` 与 `run_analytics_bookmark`。
启动时指定的角色决定对象能力与行级数据权限：

```bash
aletheia --platform-db /absolute/path/platform.sqlite3 mcp \
  --actor claude-code --role analyst
```

## 当前边界

只有实现 `query_rows` 的 SQL 适配器能执行计划。REST 与文件来源仍可通过对象接口建模和浏览，
但这条分析链路不为它们发明一套查询语言。规划器也不会从自然语言里臆测连接或任意过滤条件；
这些必须在指标或其过滤表达式中声明。
