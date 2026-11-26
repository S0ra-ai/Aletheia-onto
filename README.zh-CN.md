<div align="center">

# Aletheia

**为传统业务系统安装可核验的业务语义内核。**

把埋在表结构里的业务语义变成可治理的领域本体，
并让每个判定都能回答**「凭什么」**。

[![CI](https://github.com/S0ra-ai/Aletheia-onto/actions/workflows/ci.yml/badge.svg)](https://github.com/S0ra-ai/Aletheia-onto/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)
[![Tests](https://img.shields.io/badge/tests-2389%20passing-brightgreen.svg)](docs/testing.zh-CN.md)
[![Docs](https://img.shields.io/badge/docs-%E4%B8%AD%E6%96%87-0f766e.svg)](docs/README.md)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](CONTRIBUTING.md)
[![Code of Conduct](https://img.shields.io/badge/community-code%20of%20conduct-8b5cf6.svg)](CODE_OF_CONDUCT.md)
[![Security](https://img.shields.io/badge/security-policy-ef4444.svg)](SECURITY.md)

[English](README.md) · 简体中文

</div>

**快速跳转：** [为什么](#为什么需要它) · [快速开始](#快速开始) · [架构](#架构一图看懂) · [能力](#你会得到什么) · [界面](#界面一览) · [MCP](#mcp-30-秒上手) · [智能问数](#智能问数-30-秒上手) · [社区](#社区)

---

## 快速开始

```bash
git clone https://github.com/S0ra-ai/Aletheia-onto.git
pip install ./Aletheia-onto   # 内核零第三方依赖
aletheia demo                 # 接入 → 建模 → 判定，一条命令跑通
```

> **目前还没有发布到 PyPI。** `pip install aletheia-onto` 装不到任何东西——这个名字在 PyPI
> 上不存在，而 PyPI 上的 `aletheia` 是另一个不相关的项目。现阶段从仓库安装是受支持的路径，
> 见[框架成熟度](docs/framework-readiness.zh-CN.md)。

```json
{ "ontologyId": 1, "objectCode": "contract", "decision": "approved" }
```

接你自己的系统：

```bash
aletheia init
aletheia connect postgresql://user:pass@host/db --domain 合同管理
aletheia model 1                  # 扫描元数据，生成本体草案
aletheia assess 1 contract 1      # 对一个实例产出可核验的判定
```

用脚手架起一个依赖平台的项目——**不是 fork**，升级即 `pip install -U aletheia-onto`：

```bash
aletheia new --list-extensions
aletheia new mycorp --extension rule-function --domain 合同管理
cd mycorp && pip install -e . && python -m mycorp init
```

→ **[完整快速开始](docs/quickstart.zh-CN.md)** · [配置](docs/configuration.zh-CN.md)

## 为什么需要它

通用 RAG 框架优化的是「检索到的内容**像不像**答案」。
Aletheia 优化的是**「答案能不能被追问」**。

对权益、金额、合规、审批这类判定场景，一个「看起来对」的回答没有价值——
因为没有人能为它签字。所以每个判定必须同时给出四样东西：

| | 来源 |
|---|---|
| **结论** —— 订单 A123 不满足退款条件 | 规则引擎 |
| **依据规则** —— `refund_window_check` | 业务规则定义 |
| **证据链** —— 签收日期 2026-07-28，距今 24 天，超过 15 天窗口 | 结构化查询 |
| **决策记录** —— 落库的 `decision_record`，可审计、可复核、可追责 | 决策留痕 |

```
「订单 A123 不满足退款条件，因签收已超 15 天（规则 refund_window_check），
 依据《售后政策》第 3.2 条。」
```

「超 15 天」来自结构化查询，「不满足」来自规则引擎，「第 3.2 条」来自文档检索——
且那一条必须先锚定到具体规则、经审核确认，才可被引用。

**与 Dify／FastGPT／LangChain 的差别不在检索精度，而在结论的可追问性。**
检索精度是明确的 Non-Goal。

<div align="center">

![语义问答与判定依据](docs/images/01-semantic-qa-with-evidence.png)

*一次判定：结论、识别意图、置信度、建议动作与语义证据。*

</div>

## 架构一图看懂

![Aletheia 架构](docs/images/architecture-zh.svg)

四条边界让结论保持可核验：

1. **元数据靠扫描，业务含义靠声明。** 表、字段、主外键和字段画像生成草案；
   对象、属性、关系和规则是可审核的声明，不由样本数据猜出来。
2. **模型受治理。** 对象、属性、关系、操作、公理、规则、指标、术语和值类型随版本冻结，
   派生要复审，完整模型包可迁移。
3. **每条路径都显式。** 物理映射要审核；操作执行必须精确绑定 `object.operation`；
   智能问数必须先给出可见的查询计划与 SQL。
4. **判定带证据。** fail-closed 规则沙箱与落库的 `decision_record`，把结论连到规则、取值与操作者。

→ [架构细节](docs/architecture.zh-CN.md) · [设计决策](docs/design-decisions.zh-CN.md)

## 界面一览

<div align="center">
  <a href="docs/screenshots.zh-CN.md"><img src="docs/images/16-ontology-graph-workbench.png" width="49%" alt="图谱建模工作台" /></a>
  <a href="docs/images/17-object-type-detail.png"><img src="docs/images/17-object-type-detail.png" width="49%" alt="对象类型详情" /></a>
</div>

<div align="center">
  <a href="docs/images/20-grounded-analytics.png"><img src="docs/images/20-grounded-analytics.png" width="78%" alt="有依据的智能问数" /></a>
</div>

图谱是同一份模型的可编辑视图；对象类型页把属性、关系、操作、约束、词表和映射放在一个对象旁边；
智能问数展示答案背后的对象、指标、行级权限、SQL、结果与图表。

→ **[完整界面与产出](docs/screenshots.zh-CN.md)**（20 张，中英双语）

## 你会得到什么

| | |
|---|---|
| 🔍 **元数据接入** | 扫描任意 SQL 库、CSV 目录或 REST／OpenAPI 服务。Oracle、SQL Server、达梦、人大金仓、openGauss 已内置声明——接一个未内置的 SQL 库只需 4 行声明，不必写适配器。 |
| 🧩 **闭合的元模型** | 实体类型、数据属性、对象属性、**公理**、规则——GB/T 48000.3—2026 的五大组件。另有子类型层级、跨对象聚合、带单位的派生属性、业务事件、属性级时态生效期。 |
| ⚖️ **fail-closed 规则引擎** | AST 白名单沙箱。表达式无法求值时判为**未通过**，绝不跳过——字段改名不该静默让阻断级规则失效。 |
| 📋 **治理门禁** | 存在待审映射时拒绝发布，且 `--force` **也不能**跳过。违反公理会阻断发布：一个自相矛盾的模型产出的每个判定都可疑。 |
| 🔗 **标准词汇** | 导出 OWL/RDFS 与 SHACL，外部工具能**解释**而非仅能解析——外部 SPARQL 查询可回答「哪个类能关联到哪个类」。 |
| 🧑‍💻 **带类型的应用 SDK** | 从控制台、接口或命令行把已发布本体投影为 TypeScript。关系被类型化为目标对象，生成的客户端带 Bearer 令牌，可直接调用研判、解释和时间线接口。 |
| 📦 **可移植完整模型包** | 从控制台、接口或命令行在不同安装间迁移声明、扩展、工作流、锚定知识和本体权限。来源按名称重新绑定；导入原子化、不含数据行，且映射始终重新待审。 |
| 🔐 **多租户与 SSO** | 独立 schema + `tenant_id` 双保险、租户改不了的配额、JWT SSO——未映射的身份得到**零权限**而非默认角色。 |
| 🔑 **服务账号 API Key** | 从控制台、接口或 CLI 为 CI、SDK 和后台任务签发可吊销、可过期的凭据。继承一个平台角色，数据库只存摘要，完整密钥仅显示一次。 |
| 👥 **用户与凭据管理** | 创建、删除、编辑或禁用用户，改派角色并重置口令。角色变更对已有会话的下一次请求生效；禁用/重置会撤销会话，删除会移除账号与会话但保留审计历史，管理员不能把自己锁在平台外。 |
| 🧱 **自定义权限角色** | 从六项路由能力组合角色，分配给用户、API Key 与 SSO 组；可改名称与授权，未使用时才允许删除。已有会话在下一次请求立即生效。 |
| 🗣️ **术语词表** | 为每个业务对象登记口语、缩写、旧称和常见错拼；用真实提问预览命中对象，问数链路使用同一套说法匹配。 |
| 🎯 **语义值类型** | 把枚举、正则、范围与长度声明一次，绑定类型兼容的属性；随版本冻结、派生和模型包迁移，枚举可生成 TypeScript 字面量联合类型。 |
| 📐 **受治理的指标口径** | 为每个业务数字固定一条公式：对象、聚合、度量、维度与沙箱行过滤。发布后仍可认证、弃用或恢复，定义随派生与模型包迁移，并生成带类型的指标契约。 |
| 🕸️ **图谱建模工作台** | 业务对象与关系以可编辑图谱呈现；选中节点后在右侧修改对象、属性和关系，搜索与建模缺口过滤让孤立对象、缺失来源一眼可见。图谱是模型的另一视图，不是第二份存储。 |
| 🔗 **物理表映射连线** | 除审核表外，还可从物理表／字段直接连到业务对象／属性；按来源表、对象和审核状态筛选，连线颜色表示待审、已确认或已拒绝。对象详情页提供映射体检、覆盖率、未使用字段与同名自动匹配，自动创建的映射仍需审核。 |
| 🤖 **MCP 智能体建模** | MCP 客户端可扫描数据库、生成并调整本体、声明值类型与指标、查看映射证据并审核、检查操作绑定并运行预检，只在显式确认后发布——调用的是控制台同一套带审计的服务。 |
| 🧭 **业务操作类型** | 以创建／修改／删除／流转／查询／动作声明业务操作，包含输入输出属性、沙箱前置条件与复核策略；`object.operation` 精确连接执行 API，预检不发送请求即可暴露输入缺失、条件未通过与绑定缺口；随模型冻结、派生、打包并生成类型。 |
| 📊 **有依据的智能问数与收藏看板** | 提出业务问题，直接看到落到的对象／指标、参数化 SQL、调用者行级过滤、结果与图表。整条取数逻辑可收藏为看板，运行时按当前权限重新计划。 |
| 🛡️ **部署前自检** | `aletheia preflight` 拦的是静默误配：残留的认证开关、CORS 通配、SQLite 配多工作进程。`serve` 拒绝在不安全配置下对外暴露。 |
| 🌐 **中英双语控制台** | 中文优先，英文完整——每一屏、每一枚状态标签，以及服务端拼出来的那些句子。开关在页眉，`?lang=en` 可给一条链接或一台看板钉住语言。CLI 与接口自身的错误文本仍是中文。 |
| 🧾 **审计报表** | 本期**从未触发**的已发布规则、覆盖了门禁的发布、以及本期究竟有多少规则求值是带解释链、可复核的。 |

→ **[完整能力矩阵](docs/capabilities.zh-CN.md)** · [当前限制](docs/limitations.zh-CN.md)

## MCP 30 秒上手

```bash
aletheia --platform-db /absolute/path/platform.sqlite3 \
  mcp --actor claude-code --role analyst
```

把这条命令注册到任意 MCP 客户端，然后对智能体说：

```text
扫描合同数据库，生成本体草案。展示待审映射及其证据。
为生效合同金额声明指标。预检提交操作，发布前先问我确认。
```

服务通过 stdio JSON-RPC 暴露 **36 个工具**：发现与扫描、草案编辑、值类型、指标口径、
操作类型、映射审核与同名自动匹配、模型包导入导出、有依据的问数、操作预检，以及必须显式确认的发布。
所有写入都以启动时的 actor 记录审计；`tools/list` 是权威目录。

→ **[MCP 指南](docs/mcp.zh-CN.md)**

## 智能问数 30 秒上手

问「当前生效合同有多少？」控制台或 MCP 会给出生效的对象与指标、调用者行级过滤、
参数化只读 SQL、结果，以及 KPI／柱状／折线／表格图表。无法可靠落到对象或指标时，
它要求澄清，而不是猜一个数字。收藏的是问题与取数逻辑，不是冻结的 SQL 字符串；
运行时按当前调用者的权限重新计划。

→ **[智能问数指南](docs/analytics.zh-CN.md)**

## 我想做什么

| 我想…… | 去这里 |
|---|---|
| 先看它能产出什么 | [界面与产出](docs/screenshots.zh-CN.md) |
| 装上并跑通一遍 | [快速开始](docs/quickstart.zh-CN.md) |
| 知道它到底做到了哪一步 | [能力矩阵](docs/capabilities.zh-CN.md) · [当前限制](docs/limitations.zh-CN.md) |
| 判断能不能在它上面做东西 | [框架成熟度](docs/framework-readiness.zh-CN.md) |
| 理解这个模型 | [核心概念](docs/concepts.zh-CN.md) · [架构](docs/architecture.zh-CN.md) |
| 接一个平台不支持的库／规则函数／检索后端 | [扩展指南](docs/extending.md) |
| 接 Azure OpenAI、vLLM 或中转网关 | [接入自定义模型服务](docs/model-endpoints.zh-CN.md) |
| 上生产 | [私有化部署](docs/deployment.zh-CN.md) · [生产环境检查清单](docs/production-checklist.zh-CN.md) |
| 理解某个设计为什么是这样 | [设计决策](docs/design-decisions.zh-CN.md) · [ADR 全集](docs/adr/) |
| 核对 GB/T 48000.3—2026 对标情况 | [ADR-0019](docs/adr/0019-axioms-and-standard-vocabulary.md) |
| 参与贡献 | [CONTRIBUTING](CONTRIBUTING.md) · [ROADMAP](ROADMAP.md) |

## 社区

- **问题与想法：** 开 GitHub Discussion 或 issue。
- **缺陷报告：** 附命令、期望结果、实际结果和最小复现数据。
- **Pull Request：** 先跑 [CONTRIBUTING](CONTRIBUTING.md) 里的检查；不允许通过删改测试让改动通过。
- **安全：** 按 [SECURITY](SECURITY.md) 私下报告。
- **行为准则：** 参与即受 [CODE_OF_CONDUCT](CODE_OF_CONDUCT.md) 约束。

如果 Aletheia 对研究或产品有帮助，可通过 [CITATION.cff](CITATION.cff) 引用。

## 明确不做

写清楚这些比列功能更能建立信任。

| 不做 | 理由 |
|---|---|
| 完整 OWL/DL 推理、开放世界假设 | 与可核验性对立——由包含推理得出的结论无法回溯到某个人做过的声明（[ADR-0005](docs/adr/0005-semantic-generality-ceiling.md)） |
| 通用图数据库／任意三元组存储 | 无法保证每个结论都有可解释来源 |
| 自动改写传统系统代码 | 风险不可控，且不是语义内核的职责 |
| 通用 ETL／数据集成平台 | 我们读元数据，不做数据搬运 |
| 通用拖拽式工作流引擎 | 工作流只服务于本体实例的状态流转 |
| 追求检索精度 SOTA | 差异化在可追问，不在召回率 |

## 项目状态

2389 个测试，在 Python 3.11／3.12／3.13 上全绿。内核**零第三方依赖**——
由 CI 在裸装环境校验，因此本体、规则引擎与决策留痕可以嵌入别人的应用。

本文档里每一个可数的声明都由测试守着：测试总数、分布表、端点数、支持的 Python 版本，
以及「这里没有失效链接」这件事本身。**一个无法核验的数字比没有数字更糟。**

**稳定性：** 1.0 之前扩展点为实验性；一致性契约要求的**行为**是稳定的，
它的 Python 签名不是（[ADR-0007](docs/adr/0007-extension-registry-without-api-stability.md)）。

## 关于这个名字

Aletheia（ἀλήθεια）是古希腊语的「真理」，亦为真理女神之名。它的字面义是
**「去蔽」——使被隐藏之物显现**。业务语义被掩埋在表名、字段与外键中，
Aletheia 把它揭示为可治理的领域本体。

神话中它的对立面是 Pseudologoi（谎言之灵）——看似合理却无法核验的言说。
这正是本项目要解决的问题。

## 许可证

[Apache-2.0](LICENSE)
