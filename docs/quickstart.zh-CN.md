# 快速开始

> 从安装到接入自己的系统，含标准词汇导出与回溯判定。

返回 [中文 README](../README.zh-CN.md) · [English README](../README.md)

需要 Python 3.11+（前端另需 Node.js 18+）。以下命令均在干净环境中实测通过。
CI 在 3.11／3.12／3.13 上各跑一遍完整测试——声明支持而不执行的版本，
会先在用户环境里出问题。

## 作为包安装

内核**零第三方依赖**，不装 web 服务器也能跑通完整闭环。

```bash
# 还没有发布到 PyPI：从仓库安装
git clone https://github.com/S0ra-ai/Aletheia-onto.git
pip install ./Aletheia-onto          # 内核：本体、规则、判定、留痕
pip install './Aletheia-onto[all]'   # 加上 HTTP 层、PostgreSQL／MySQL、文档解析
```

> **为什么要克隆。** `pip install aletheia-onto` 装不到任何东西——这个名字不在 PyPI 上，
> 而 PyPI 上的 `aletheia` 是另一个不相关的项目。「发布」正是「一个你克隆下来的仓库」与
> 「一个你采用的框架」之间差的那一步，它写在[还没有的部分](framework-readiness.zh-CN.md#还没有的部分)。

```bash
aletheia demo      # 用内置样例系统跑通：接入 → 建模 → 判定
aletheia doctor    # 报告当前配置、已安装 extra 与已注册扩展点
```

`aletheia demo` 的输出（内核裸装，无任何 extra）：

```json
{
  "platformDb": "~/.aletheia/platform.sqlite3",
  "ontologyId": 1,
  "objectCode": "contract",
  "decision": "approved",
  "next": "aletheia serve  # 打开 http://127.0.0.1:8000/docs"
}
```

**从脚手架起步。** `new` 生成一个依赖平台的项目骨架，**不是 fork**——
升级即 `pip install -U aletheia-onto`，生成的代码无需改动：

```bash
aletheia new --list-extensions          # 先看有哪些扩展点、各自适用什么场景
aletheia new mycorp --extension rule-function --domain 合同管理
cd mycorp && pip install -e . && python -m mycorp init
```

生成物包含配置模块、按需生成的扩展点骨架、一致性契约脚本，
以及不含任何可用默认值的 `.env.example`。用 `python -m mycorp` 而非 `aletheia`：
后者不会加载你注册的扩展。

接自己的系统：

```bash
aletheia init
aletheia connect postgresql://user:pass@host/db --domain 合同管理
aletheia model 1
aletheia assess 1 contract 1
```

### 你在自己库上拿到的第一份判定长什么样

`model` 从元数据起草本体并推断行业蓝图，`assess` 随后即可运行——**中间没有挡路的发布步骤**，
草案就能用于判定。关于这份产出有两件事值得先知道，它们看起来都像故障，但都不是：

**会有规则报「无法求值」。** 蓝图带来的是按它自己领域写的规则，而你的库里可能没有它引用的关联：

```
规则 payment_plan_amount_match -> 表达式引用了此处不可用的名称「payment_plan」。
     常见原因是该规则来自行业蓝图而本对象没有这个关联，或该字段尚未映射到本对象
```

这是 fail-closed 在按设计工作（[ADR-0002](adr/0002-rule-engine-fail-closed.md)）：
**前置条件无法检查的规则不得计为通过**，否则一次字段改名就会静默关掉一条阻断级管控。
处理方式见扩展指南[第 13 节](extending.zh-CN.md#13-csvrest-源上的一个必然后果)，
最短路径是复核草案、删掉或改掉不适用于你的规则。

**草案里的映射状态是 `pending`。** 用它们判定没问题，但 `aletheia publish` 在有人复核之前是
门禁状态，且**待审核映射无法用 `--force` 跳过**——这正是重点：
**由没人看过的映射得出的判定，没人能为之负责。**

**接入不限于数据库。** 拿不到生产库凭据时，导出文件与 API 同样能跑通全链路：

```bash
aletheia connect /path/to/extract --type csv --domain 合同管理   # 一个 CSV 目录
aletheia doctor        # 列出可用数据源，以及未激活的需要哪个驱动
```

Oracle／SQL Server／达梦／人大金仓／openGauss 已内置声明与方言，
装上对应驱动即出现在数据源列表里。接一个未内置的 SQL 库不需要写适配器——
声明 4 行即可，见[扩展指南](extending.zh-CN.md#10-接一个新的-sql-数据库)。

**由本体生成前端类型。** 手写镜像做不到的那部分：关系被类型化为它指向的**对象**，
而不是 `number`——手写版把每个外键都写成数字，于是没有任何东西阻止把合同 id
传给需要客户的地方。

```bash
aletheia codegen 1 --output src/types/ontology.ts
```

只接受**已发布**本体：草案的对象与属性会在映射审核期间变动，据此生成的类型
描述的是没人同意过的模型。已发布版本详情页也提供「下载 TypeScript」，
同样的文件可通过认证 HTTP 接口取得：

```bash
curl -H "Authorization: Bearer $TOKEN" \
  'http://127.0.0.1:8000/ontologies/1/codegen/typescript' \
  --output src/types/ontology.ts
```

文件包含业务对象接口，以及研判、解释和实例时间线客户端。`FetchTransport` 在每次请求时
读取 Bearer 令牌；文件不嵌入凭据或来源实例行。草案与停用版本会被拒绝；
即使所有来源库离线，该接口也只读取声明。生成类型名与字段集会检查冲突，不会静默合并。
产物经真实 `tsc --strict` 编译，编译后的客户端还会在测试中直接调用真实 ASGI 的研判、
解释和时间线响应。

## 在不同环境之间迁移核心模型

已发布版本可从详情页「导出模型包」下载，或通过认证接口取得：

```bash
curl -H "Authorization: Bearer $TOKEN" \
  'http://127.0.0.1:8000/ontologies/1/bundle' \
  --output contracts.model.json
```

部署流水线不需要启动服务，也可使用相同能力：

```bash
aletheia bundle-export 1 --output contracts.model.json
aletheia bundle-import contracts.model.json --version 2.0.0 \
  --bind source-1=3 --actor release-pipeline
```

`--bind` 把包内每个来源键绑定到已扫描数据源 ID，可重复传入。

版本 2 模型包包含完整声明模型——业务对象、属性、关系、规则、语义映射、公理、
事件类型、聚合、跨源对应、工作流、锚定知识和本体专属权限——来源以数据源类型、
表名和字段名表示，不包含连接串、凭据、来源数据行或实例历史。

在「本体建模」列表选择「导入模型包」，读取 JSON 文件，然后为文件中的每个来源
绑定本环境已经扫描过的数据源。控制台会对同名且无歧义的来源自动预选。
填写新版本号（名称和业务域也可修改）后导入。

导入始终创建**草案**，并且是原子的：缺少表、缺少字段、规则不可执行、编码重复
或目标来源有歧义时，不会留下半成品。所有映射恢复为 `pending`，须按目标数据源重新审核。
数据源类型变化只产生警告，因为表和字段按名称重新绑定，不沿用数据库 ID。

版本 1 的 `core-model` 包仍可导入。模型包会做结构校验但没有签名，因此应保护传输通道，
并在发布前复核导入的草案。工作流实例、事件、时态观测、判定、会话和来源数据行
无论哪个版本都不会进入模型包。

**导出为标准词汇。** 对标 GB/T 48000.3—2026 对 OWL/RDF 的采用要求，
本体可直接导出为外部 RDF 工具**能解释**（而非仅能读取）的形式：

```bash
aletheia export 1 --format owl    > ontology.ttl   # owl:Class／rdfs:domain／rdfs:range
aletheia export 1 --format shacl  > shapes.ttl     # SHACL 形状，可交给校验器
aletheia export 1 --format jsonld > asset.jsonld   # 平台词汇，字段更全
```

两套词汇并存而非替换：`owl`／`shacl` 用标准术语，换来互操作；
`jsonld`／`turtle` 用平台自有术语，保留标准词汇无对应词的字段
（来源表、规则表达式、映射置信度）。
SHACL 形状**由同一份声明生成而非手写**——手写的一份会与发布门禁漂移，
而漂移的那份会声明平台并不执行的约束。

**回溯判定。** 合规审计问的通常是过去某一刻：

```bash
aletheia assess 1 contract 1 --as-of 2026-01-31
```

按当时的属性值与**当时生效的规则**判定。拿今天的值重新判定回答的是另一个问题。

`aletheia assess` 只输出判定与未通过的规则；完整证据用 `--verbose`，
或从决策留痕里查。发布入口在控制台的「本体 → 发布门禁」标签页里（阻断项未清时按钮是禁用的，
页面上会列出每一项），也可以在命令行执行 `aletheia publish`——两者受同一套发布门禁约束，
**待审核的语义映射无法用 `--force` 跳过**——在没人看过的映射上发布，
会让由它得出的每个判定都无法追责。

## 从源码运行

```bash
git clone git@github.com:S0ra-ai/Aletheia-onto.git && cd Aletheia-onto
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
ONTOLOGY_ADMIN_PASSWORD=change-me-please .venv/bin/python -m uvicorn \
    ontology_platform.api:app --app-dir backend --host 127.0.0.1 --port 8000
```

服务起来后：

- 健康检查 `http://127.0.0.1:8000/health` → `{"status":"ok"}`
- API 文档 `http://127.0.0.1:8000/docs`
- 同源管理端 `http://127.0.0.1:8000/admin/`（生产镜像或已构建 `frontend/dist` 时）

每个端点同时以裸路径与 `/v1` 前缀提供（`/ontologies/1` 与 `/v1/ontologies/1`），
两条路径经过同一套鉴权中间件与同一份权限策略。新接入方请固定 `/v1`。

默认平台库是 SQLite，**无需任何外部数据库服务**。
未设置 `ONTOLOGY_ADMIN_PASSWORD` 时会生成随机管理员口令并打印在启动日志中。

## 登录并完成一次问答

```bash
# 1. 登录，取得令牌
TOKEN=$(curl -fsS -X POST http://127.0.0.1:8000/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"change-me-please"}' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["token"])')

# 2. 载入示例本体（合同管理样例，4 张表）
curl -fsS -X POST http://127.0.0.1:8000/demo/bootstrap \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d '{}'

# 3. 问一个问题
curl -fsS -X POST http://127.0.0.1:8000/semantic/natural-language/query \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"question":"整体合规情况如何？","ontologyId":1,"useModel":false}'
```

第 3 步的实际返回（未配置模型密钥，走本地启发式）：

```json
{
  "answer": "合同 的批量决策一致性为 mixed。已评估 3 条：通过 2、复核 1、阻断 0、错误 0。",
  "intent": "decision_consistency",
  "confidence": 0.82
}
```

不带令牌访问受保护端点会得到 `401`。CI 的 `quickstart` job 每次都会重跑上面这条链路。

## 签发服务账号 API Key

API Key 是独立的服务凭据，不是用户会话。它继承现有角色的能力，可设置固定有效期，
也可在不影响任何人员或其他密钥的情况下单独吊销。平台只保存 SHA-256 摘要，
完整密钥仅在创建时返回一次。

使用管理员会话创建：

```bash
curl -fsS -X POST http://127.0.0.1:8000/auth/api-keys \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"name":"ci-release","roleCode":"ontology_engineer","expiresDays":90}'
```

把返回的 `key` 存入密钥管理系统，并按普通会话令牌使用：

```bash
curl -H "Authorization: Bearer $API_KEY" \
  'http://127.0.0.1:8000/auth/me'
```

`GET /auth/api-keys` 只列出名称、前缀、角色、有效期和最近使用时间，不返回密钥；
`DELETE /auth/api-keys/{id}` 会立即吊销。权限控制台提供相同流程，并在一次性对话框中
显示完整密钥。API Key 不能修改口令，也不能执行会话退出。

不启动服务也可通过 CLI 管理：

```bash
aletheia api-key-create ci-release --role ontology_engineer --expires-days 90
aletheia api-key-list
aletheia api-key-revoke 1
```

创建命令会输出一次完整密钥，之后的列表命令无法找回。

## 创建自定义角色

自定义角色是六项路由能力的命名子集，可以像内置角色一样分配给用户、API Key 与 SSO 组。

```bash
curl -fsS -X POST http://127.0.0.1:8000/permissions/roles \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"code":"contract_reviewer","name":"合同复核员",
       "capabilities":["platform:read","governance:review"]}'
```

之后用返回的 `id` 整体替换授权：

```bash
curl -fsS -X PUT http://127.0.0.1:8000/permissions/roles/$ROLE_ID/capabilities \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"capabilities":["platform:read","platform:write","governance:review"]}'
```

变更会在已有会话和 API Key 的下一次请求立即生效，无需重发凭据。内置角色拒绝这项修改。
权限控制台的「角色管理」页签显示每个角色的能力，并可编辑自定义角色。

名称、描述与授权可以原子替换：

```bash
curl -fsS -X PUT http://127.0.0.1:8000/permissions/roles/$ROLE_ID \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"name":"合同审计员","description":"读取并审核合同",
       "capabilities":["platform:read","governance:review"]}'
```

仍有用户、有效 API Key 或 SSO 映射引用时拒绝删除：

```bash
curl -fsS -X DELETE http://127.0.0.1:8000/permissions/roles/$ROLE_ID \
  -H "Authorization: Bearer $TOKEN"
```

删除未使用角色会在同一事务中移除其对象权限策略和工具授权，响应会返回两者的数量。
内置角色不可删除。

## 管理用户账号

权限控制台的「用户账号」页签列出用户名、显示名称、角色、状态、创建时间和最近登录时间。
管理员可创建本地账号、启用/禁用账号并重置口令。禁用账号或重置口令会立即撤销该账号
已有的全部会话。

相同操作也可通过认证接口完成：

```bash
curl -fsS -X POST http://127.0.0.1:8000/auth/users \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"username":"contract-analyst","password":"Change-me-2026!","roleCode":"analyst","displayName":"合同分析员"}'

curl -fsS -X POST http://127.0.0.1:8000/auth/users/contract-analyst/reset-password \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"newPassword":"Different-pass-2026!"}'
```

服务端拒绝禁用当前正在发起请求的账号；这由 API 强制，而不只是控制台隐藏按钮。

可给已有账号改派角色，无需删除后重建：

```bash
curl -fsS -X PATCH http://127.0.0.1:8000/auth/users/contract-analyst/role \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"roleCode":"contract_reviewer"}'
```

该账号已持有的 Bearer 令牌会在下一次请求按新角色授权。若修改会移除当前登录账号的
`platform:admin`，服务端拒绝执行。

删除账号及其全部会话：

```bash
curl -fsS -X DELETE http://127.0.0.1:8000/auth/users/contract-analyst \
  -H "Authorization: Bearer $TOKEN"
```

响应会返回移除的会话数。审计与业务历史保留用户名作为证据，而不是外键引用已删除账号。
账号不能删除自己，服务账号 API Key 也不能执行这项仅限用户会话的操作。

## 让模型听懂同事平时怎么说

本体详情页的「术语词表」页签按业务对象登记真实说法：口语、缩写、旧部门叫法、英文名、
拼音和常见错拼。术语归属对象背后的来源与编码，派生新版本不会丢；已发布版本也无需重新
打开就能修正说法。

```bash
curl -fsS -X POST http://127.0.0.1:8000/ontologies/1/glossary \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"objectCode":"contract","term":"契约","kind":"synonym","weight":200}'
```

用一句同事真的会问的话预览解析结果：

```bash
curl -fsS -G http://127.0.0.1:8000/ontologies/1/glossary/preview \
  -H "Authorization: Bearer $TOKEN" --data-urlencode 'q=这份契约什么时候到期？'
```

返回会说明命中哪个对象，以及匹配来自对象编码、规范名、已登记术语还是来源表。完全没命中
时会明确返回未匹配——预览绝不会把默认对象伪装成命中。问数路由使用同一套解析，
也能识别「别名 + 实例编号」（如 `契约 #12`）。

术语刻意是运行期词汇而不是模型结构：它不影响判定、发布或模型包。词表增删改写入审计，
修改需要 `platform:write`。

## 声明可复用的值类型

值类型把字段背后的业务规则声明一次：允许的状态枚举、手机号正则、百分比数值范围。
属性引用它，而不是各写一段会漂移的注释。

```bash
curl -fsS -X POST http://127.0.0.1:8000/ontologies/1/value-types \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"code":"ContractStatus","name":"合同状态","baseType":"string",
       "enumValues":["draft","active","closed"],"description":"合同生命周期"}'
```

通过正常的模型编辑接口，把它绑定到基类型兼容的属性：

```bash
curl -fsS -X PUT http://127.0.0.1:8000/ontologies/1/attributes/12 \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"code":"status","name":"状态","objectId":3,"sourceColumnId":42,
       "dataType":"text","valueTypeCode":"ContractStatus"}'
```

值类型属于模型声明：只有草案／审核中版本可改，发布后冻结，派生新版本时复制，
完整模型包也会携带。仍被属性使用的值类型拒绝删除或停用。已发布本体的 TypeScript
生成会把枚举投影为字面量联合类型，并把正则／范围／长度写进字段注释。

## 声明指标口径

指标记录一个数唯一被同意的算法：对象、聚合方式、度量属性、维度与行过滤。过滤表达式与
业务规则共用同一沙箱，因此不能读另一张表，也不能调用未登记的函数。

```bash
curl -fsS -X POST http://127.0.0.1:8000/ontologies/1/metrics \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"code":"ActiveContractAmount","name":"有效合同金额",
       "objectCode":"contract","aggregation":"sum","measureAttributeCode":"amount",
       "dimensions":["status"],"filterExpression":"status == '\''active'\''"}'
```

公式随版本冻结，派生新版本与完整模型包都会携带。认证是独立的治理动作：审核人可以在
已发布版本上认证、弃用或恢复指标，而不改公式。修改已认证指标的公式会回到草案；派生版本
复制指标时同样从草案开始。已发布本体的 TypeScript 生成会导出 `MetricCode`、
`MetricDefinition` 与 `METRICS` 映射。

## 声明业务操作

操作是对「业务可以对对象做什么」的版本化声明：类型、输入输出属性、沙箱前置条件和复核策略。

```bash
curl -fsS -X POST http://127.0.0.1:8000/ontologies/1/operation-types   -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json'   -d '{"code":"SubmitContract","name":"提交合同审批","objectCode":"contract",
       "operationType":"action","inputAttributes":["amount"],
       "preconditionExpression":"amount > 0","requiresReview":true,
       "reviewRole":"business_expert"}'
```

操作随版本冻结、派生和模型包迁移，并出现在 TypeScript 的
`OperationCode`／`OperationDefinition` 中。「约束规则」页签汇总业务规则、公理与工作流守卫，
是这些存储的统一视图，不是第四套存储。

## 让智能体通过 MCP 建模

对同一个平台库启动 stdio MCP 服务：

```bash
aletheia --platform-db /absolute/path/platform.sqlite3 mcp --actor claude-code --role analyst
```

智能体随后可以列出并扫描数据源、生成本体草案、读取模型目录、增改对象／属性／关系、声明
值类型与指标、查看并审核映射证据。发布必须传 `confirm: true`；批量审核必须显式给出映射
ID 或 `confirmAll: true`。客户端配置与完整闭环见 [MCP 建模](mcp.zh-CN.md)。

## 提出一个有依据的问题

问数接口先把问题落到已声明指标（否则明确标记为推断），展示查询计划，再带着调用者的
行级过滤执行只读 SQL：

```bash
curl -fsS -X POST http://127.0.0.1:8000/ontologies/1/analytics/query \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"question":"有效合同金额是多少？","metricCode":"ActiveContractAmount","chartType":"bar"}'
```

响应包含 SQL、绑定参数、权限过滤、结果行和图表规格。整条取数逻辑可保存为看板，再次运行时
按当前角色权限重新计划。过滤白名单与边界见 [智能问数](analytics.zh-CN.md)。

## 前端（可选）

```bash
cd frontend && npm install && npm run dev
```

前端默认 `http://127.0.0.1:3000`，需通过 `ONTOLOGY_ALLOWED_ORIGINS` 允许其来源。

## 调整本体草案

进入「本体建模 → 本体详情」，在「业务对象」「业务属性」「业务关系」标签页新增、编辑或删除声明。
需要 `platform:write` 能力；只有草案显示编辑入口。对象必须选择已扫描的来源表，
属性必须选择其所属对象来源表中的字段。属性编码可以不同于列名，规则也能使用这个业务编码。

对象编码、属性编码和属性归属创建后固定；重命名应新建声明并显式处理引用。
对象有属性或自定义解析器时，不能直接改绑另一张表。派生属性继续通过
`/ontologies/{id}/objects/{code}/derived-attributes` 定义表达式。
修改对象或属性会清除相关映射的审核人和审核时间，将其置为待审核，发布前必须重新确认。
有关系、规则、工作流等依赖时，删除会返回 `409` 并列出引用；不会级联删除它们。
声明编辑不修改来源系统的数据。

HTTP 客户端使用同一组接口，均需携带 Bearer 令牌：

| 操作 | 路径 |
|---|---|
| 读取可用来源表、字段与类型 | `GET /ontologies/{id}/model-catalog` |
| 新建对象／属性／关系 | `POST /ontologies/{id}/{collection}` |
| 修改声明 | `PUT /ontologies/{id}/{collection}/{elementId}` |
| 删除声明 | `DELETE /ontologies/{id}/{collection}/{elementId}` |

其中 `{collection}` 分别为 `objects`、`attributes` 或 `relations`。

新建对象的请求体示例（`sourceTableId` 来自来源目录）：

```json
{"code": "enterprise_customer", "name": "企业客户", "sourceTableId": 1, "description": "企业客户档案"}
```

已发布版本先派生草案再编辑；接口同样拒绝对审核中或已停用的版本写入。

## 发布前审核映射

在可编辑版本的详情页点击「审核此版本的映射」，打开
`/mapping?ontology={id}&status=pending`（生产部署加 `/admin` 前缀），需要
`governance:review` 能力。展开行查看来源、目标、证据和历史审核意见。
可直接审核一条待审映射，或勾选当前页的待审行后点击「审核所选 N 条」；
选择确认或驳回，可填写意见后提交。

切换页码、本体或状态会清除选择。失败保留结论和意见；遇到冲突时刷新当前队列后重新选择。
已发布和停用版本可查看，拒绝审核写入。「确认全部待审」「拒绝全部待审」
会明确确认范围：覆盖所有页，且不受当前状态筛选限制。

HTTP 客户端可提交相同的所选审核：

```bash
curl -X POST -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"status":"confirmed","mappingIds":[1,2],"note":"Checked against source schema"}' \
  'http://127.0.0.1:8000/ontologies/1/mappings/review'
```

选择当前本体待审映射的 1 至 200 个不重复正整数 ID。任何一条不存在、跨本体或已审核，
整批返回 `409`，不会部分写入映射或审计。空选择无效；省略 `mappingIds` 仍执行原有的
全部待审操作。返回 `reviewedCount`；审计记录认证审核人、意见与范围。

## 从已发布版本继续建模

打开已发布版本的详情，点击「派生新版本」，填写新的版本号，再选择「创建草案并查看差异」。
此操作需要 `governance:publish`（管理员或本体工程师默认具备）。
版本号是 1 至 50 字符的标签，不要求语义化版本格式；首尾空格会去除，控制字符不允许，
同一本体名称下的版本号不能重复。服务端拒绝时表单保留输入，方便修改后重试。

新草案保留声明、规则、工作流、锚定知识和本体专属权限；映射恢复待审核。
实例工作流状态、事件、判定和会话仍归来源版本。数据源绑定继续使用实时数据。
创建后自动进入 `/ontology/{newId}?tab=compare&base={sourceId}`，可先检查声明，
再切到对象、属性或关系标签编辑；在「语义映射」完成重新审核后，经发布门禁发布。

应用客户端可调用相同接口：

```bash
curl -X POST -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"version":"0.2.0"}' 'http://127.0.0.1:8000/ontologies/1/derive'
```

返回新版本的 `id`、`sourceOntologyId`、`mappingCount` 和分类复制数量 `copiedCounts`。
派生操作的审计主体来自认证身份。

## 发布前审查版本变化

在本体详情进入「版本差异」，选择对比基准。变化方向为「基准版本 → 当前版本」，
展开一行即可查看字段的前后值。切换到「审核状态」可单独查看派生后映射恢复待审的变化，
不将其混为模型声明修改。基准版本保存在 URL 中，可直接共享：
`/ontology/2?tab=compare&base=1`（生产部署加 `/admin` 前缀）。

应用也可以使用同一只读接口，需要 Bearer 令牌：

```bash
curl -H "Authorization: Bearer $TOKEN" \
  'http://127.0.0.1:8000/ontologies/2/compare?baseOntologyId=1&limit=20&offset=0'
```

增加 `reviews=true` 比较审核状态。`items` 提供 `kind`、`identity`、`change`、
`fields`、`before` 和 `after`；`summary` 返回两个范围的完整数量，`pagination` 描述当前页。
声明记录的新 ID 和审核备注不计为差异。本体专属权限策略仅向管理员展示，
共用的全局策略与实例运行历史不在比较范围。比较只读取平台数据库，数据源离线也能使用；
它不比较来源系统的实例值。
