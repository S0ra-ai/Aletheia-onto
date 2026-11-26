# 能力矩阵

> 逐项列出已实现／部分实现／未实现，以及实现位置。

返回 [中文 README](../README.zh-CN.md) · [English README](../README.md)

✅ 已实现且有测试覆盖　⚠️ 部分实现（逻辑未生效）　📋 计划中（零实现）

## 数据接入

| 能力 | 状态 | 实现位置 |
|---|:--:|---|
| SQLite／MySQL／PostgreSQL 适配器 | ✅ | `adapters.py` |
| 元数据扫描、字段画像、枚举识别、外键关系 | ✅ | `metadata.py`、`adapters.py` |
| 结构漂移对比 | ✅ | `metadata.py` |
| OpenAPI 导入业务操作 | ✅ | `operation_bindings.py`、`onboarding.py` |
| 平台库三方言（作为平台自身存储） | ✅ | `database.py` |
| **数据源适配器可注册**（第三方无需 fork） | ✅ | `registry.py`、`adapters.py` |
| **可执行一致性契约随包发布**（5 个扩展点，第三方可自验） | ✅ | `conformance.py` |
| **部署前自检**（免鉴权暴露等静默误配置在流水线阶段被拦） | ✅ | `deployment.py`、`deploy/` |
| **问答回归测试集**（断言结构性属性，不锚定措辞） | ✅ | `tests/test_answer_regression.py` |
| **可安装的包与命令行**（`aletheia init／connect／model／assess／…`） | ✅ | `cli.py`、`pyproject.toml` |
| **已发布本体投影为 TypeScript**（关系目标类型、名称冲突检查、带令牌的研判／解释／时间线 SDK、命令行与认证下载） | ✅ | `codegen.py`、`metamodel_routes.py`、`CodegenDownload.tsx`、`test_codegen_delivery.py` |
| **可移植完整模型包**（完整声明、扩展、工作流、知识和本体权限；按名称重绑定来源、原子导入草案、映射恢复待审、兼容 v1） | ✅ | `ontology_bundle.py`、`cli.py`、`OntologyBundleImport.tsx`、`test_ontology_bundle.py` |
| **`/v1` 路径前缀**（与裸路径共用同一套中间件与策略） | ✅ | `api.py`、`access_policy.py` |
| **SQL 方言 profile**（6 个差异点声明为数据，非分支） | ✅ | `sql_dialects.py` |
| **通用 DB-API 适配器**：新 SQL 库靠声明接入，无需写适配器 | ✅ | `generic_sql_adapter.py` |
| Oracle／SQL Server／达梦／人大金仓／openGauss 内置声明 | ⚠️ | 已内置声明与方言，驱动装上即可用；**CI 无法安装驱动，故未实测** |
| **CSV／TSV 目录数据源**（类型与主键推断，外键不猜） | ✅ | `file_adapter.py` |
| **REST／OpenAPI 数据源**（字段声明式，非采样） | ✅ | `rest_adapter.py` |

## 本体与规则

| 能力 | 状态 | 实现位置 |
|---|:--:|---|
| 按行业蓝图生成对象／属性／关系／映射候选 | ✅ | `ontology.py`、`industry_blueprints.py` |
| 行业蓝图导入 | ✅ | `industry_blueprints.py` |
| 规则引擎 AST 白名单沙箱求值 | ✅ | `semantic_kernel.py` |
| **规则函数可注册**（不放宽沙箱） | ✅ | `semantic_kernel.py`、`registry.py` |
| 规则 fail-closed 语义 | ✅ | `semantic_kernel.py` |
| 写入时表达式校验（含未知字段提示） | ✅ | `governance.py`、`semantic_kernel.py` |
| 语义资产导出 JSON-LD／Turtle（平台词汇，字段更全） | ✅ | `ontology.py` |
| **OWL/RDFS 导出**（`owl:Class`／`rdfs:domain`／`rdfs:range`／`rdfs:subClassOf`） | ✅ | `standard_vocabulary.py` |
| **SHACL 形状导出**（由同一份声明生成，非手写） | ✅ | `standard_vocabulary.py` |
| 业务对象／属性／关系手工 CRUD | ✅ | `model_editor.py`；草案表单与 HTTP 接口、映射重审、依赖删除拦截、前后值审计 |
| 对象类型详情工作台（对象头、来源表/主键、属性、关系、操作、约束、词表、数据映射） | ✅ | `ObjectTypeDetail.tsx`、`ObjectMappingPanel.tsx`、`OntologyDetail.tsx` |
| 对象级映射体检与同名自动匹配（覆盖率、未映射属性、未使用字段、待审映射；只匹配同名或已绑定字段，创建后仍待审） | ✅ | `model_editor.py`、`ObjectMappingPanel.tsx`、`test_model_editor.py` |
| 规则依赖 `depends_on` | ⚠️ | 有读写，求值时不使用，仅按 `priority` 排序 |
| 本体导入（reasoner／命名空间管理） | 📋 | 只能导出 |
| 值域映射 `value_to_state`（走审核流程） | ✅ | `value_mapping.py` |
| 复合主键（实例键抽象） | ✅ | `instance_key.py` |
| **实例解析器**：主从表／判别列分区／自定义 SQL | ✅ | `instance_resolver.py` |
| 解析器可注册（第三方策略） | ✅ | `instance_resolver.py` |
| **关系基数与强弱**（一对一／多对一／多对多，组成／聚合／关联） | ✅ | `relations.py` |
| **中间表折叠为多对多**，且中间表对象保留其属性 | ✅ | `relations.py`、`semantic_kernel.py` |
| **跨对象聚合**（客户所有合同总额等组级取值） | ✅ | `aggregation.py` |
| **派生属性**（表达式计算，复用规则沙箱） | ✅ | `derived_attributes.py` |
| **单位与量纲**（同量纲换算，跨量纲拒绝） | ✅ | `derived_attributes.py` |
| **类型层级**（子类型继承规则／聚合／派生属性） | ✅ | `type_hierarchy.py` |
| **规则覆盖**（显式声明，校验必须在上级链内） | ✅ | `type_hierarchy.py`、`governance.py` |
| **跨源实体消解**（一个对象跨两个数据源，匹配是声明的） | ✅ | `entity_resolution.py` |
| **跨源聚合**（「这个客户在 ERP 里的订单总额」） | ✅ | `aggregation.py`：`targetDataSourceId` |
| **时态与生效期**（属性级版本 + as-of 回溯判定） | ✅ | `temporal.py` |
| **业务事件**（只追加事件流 + 状态流转统一时间线） | ✅ | `events.py` |
| **公理**（六类模型级约束，违反阻断发布） | ✅ | `axioms.py` |

## 治理与留痕

| 能力 | 状态 | 实现位置 |
|---|:--:|---|
| 语义映射审核（单条与批量） | ✅ | `governance.py` |
| 映射证据与意见、状态筛选、单条／所选待审、全部待审范围确认与过期选择原子拒绝；表格与物理表→业务对象连线两种视图，连线按筛选与审核状态着色 | ✅ | `MappingList.tsx`、`MappingCanvas.tsx`、`MappingsPanel.tsx`、`governance.py`、`test_mapping_review_selection.py` |
| 本体版本发布、已发布不可改、派生新版本 | ✅ | `governance.py` |
| 已发布／停用版本定义冻结：草案重建、规则开关、知识审核、公理及工作流服从版本状态，实例操作继续可用 | ✅ | `model_lifecycle.py`、`test_model_freeze.py` |
| 版本派生保留聚合、公理、事件类型、跨源关联、本体专属权限及已审核知识；实例历史留在原版本 | ✅ | `governance.py`、`test_derive_completeness.py` |
| 控制台从已发布版本派生草案并比较来源版本，要求发布能力；失败保留输入，映射需要重新审核 | ✅ | `DeriveVersion.tsx`、`test_derive_completeness.py` |
| 按业务身份比较版本，展示字段前后值、独立审核差异与分页；权限策略差异仅向管理员展示 | ✅ | `model_comparison.py`、`test_model_comparison.py` |
| 发布门禁 release-readiness（force 写审计） | ✅ | `release_readiness.py`、`governance.py` |
| 决策留痕四层记录 | ✅ | `decisions.py`、`semantic_kernel.py` |
| 语义覆盖度报告 | ✅ | `coverage.py` |
| 实例工作流状态与历史 | ✅ | `workflow_permission.py` |
| 工作流 `guard_expression` | ✅ | transition 时真实求值，fail-closed |
| **业务事件**（声明类型、只追加、带载荷与来源时间） | ✅ | `events.py` |
| **统一时间线**（状态流转自动镜像，实例只有一条时间线） | ✅ | `events.py`、`workflow_permission.py` |
| **事件计数**（「上个月被驳回多少次」无需读文本） | ✅ | `events.py` |
| **属性级时态**（版本化、有效时间与事务时间分离） | ✅ | `temporal.py` |
| **审计报表**（从未触发的规则、覆盖门禁的发布、留痕完整性） | ✅ | `audit_reports.py` |
| **租户配额**（存于基础库，租户无法自行调高） | ✅ | `quotas.py` |
| **as-of 判定**（按当时的值与当时生效的规则回溯判定） | ✅ | `temporal.py`、`semantic_kernel.py` |
| **历史覆盖区间上报**（区间外为「未知」，不是「无变化」） | ✅ | `temporal.py` |
| **直写库／存储过程写回**（语句声明、值绑定、无 WHERE 拒绝） | ✅ | `db_executors.py` |
| 工作流与本体版本联动 | ✅ | 派生复制定义、状态与守卫流转；实例当前状态与历史留在原版本 |
| 列表端点分页 | ⚠️ | 基本无分页（audit-log 等少数除外） |

## 认证与安全

| 能力 | 状态 | 实现位置 |
|---|:--:|---|
| 令牌认证（PBKDF2-SHA256 加盐，仅存摘要） | ✅ | `auth.py` |
| 会话可撤销与过期，改密失效旧会话 | ✅ | `auth.py` |
| 6 项路由能力，内置与自定义角色共用，集中式路由策略 | ✅ | `auth.py`、`workflow_permission.py` |
| **服务账号 API Key**（仅存摘要、明文一次、继承角色能力、可过期与吊销、接口／控制台／CLI 管理、不能执行用户会话操作） | ✅ | `auth.py`、`auth_routes.py`、`cli.py`、`PermissionManager.tsx`、`test_api_keys.py` |
| **用户账号管理**（列表／创建／删除、角色分配与改派、启用禁用、重置口令、立即撤销会话、删除保留审计、拒绝管理员自锁） | ✅ | `auth.py`、`auth_routes.py`、`PermissionManager.tsx`、`test_api_keys.py`、`test_custom_roles.py` |
| **自定义权限角色**（六项路由能力的子集，可分配给用户／API Key／SSO 组，可改名称与授权，未使用时才可删除并显示引用数，全程留审计） | ✅ | `workflow_permission.py`、`auth.py`、`sso.py`、`permission/` |
| **管理员自锁保护**（不能删除／禁用当前账号，也不能从当前账号角色移除平台管理能力） | ✅ | `auth.py`、`workflow_permission.py`、`test_api_keys.py`、`test_custom_roles.py` |
| **术语词表**（对象级同义词／缩写／旧称，启用停用、权重、审计 CRUD、真实提问预览、问数与实例号识别使用别名） | ✅ | `glossary.py`、`vocabulary.py`、`natural_language.py`、`GlossaryPanel.tsx`、`test_glossary.py` |
| **语义值类型**（枚举、正则、范围、长度约束；属性类型兼容；仅草案可改；派生与模型包支持；枚举生成 TypeScript 联合类型） | ✅ | `value_types.py`、`model_editor.py`、`codegen.py`、`ValueTypesPanel.tsx`、`test_value_types.py` |
| **业务操作类型**（创建／修改／删除／流转／查询／动作的一等声明；输入输出属性、沙箱前置条件、复核角色；随版本冻结、派生、模型包与生成契约） | ✅ | `operation_types.py`、`OperationTypesPanel.tsx`、`governance.py`、`ontology_bundle.py`、`codegen.py`、`test_operation_types.py` |
| **操作执行绑定与预检**（按 `object.operation` 精确连接 source API；仅编码同名只标为候选；沙箱求值输入与前置条件，实例不可读也作为预检缺口而非 500；每次预检写审计） | ✅ | `operation_execution.py`、`operation_routes.py`、`OperationTypesPanel.tsx`、`test_operation_execution.py` |
| **统一约束视图**（把业务规则、本体公理和工作流守卫投影到同一张带来源标记的列表；行内编辑入口跳到规则、公理或工作流各自的工作台；草案可直接声明与删除公理） | ✅ | `constraint_catalog.py`、`ConstraintsPanel.tsx`、`AxiomsPanel.tsx`、`test_operation_types.py` |
| **图谱建模工作台**（业务对象节点、关系连线、搜索与缺口过滤；选中节点后右侧编辑对象、属性与关系；图谱是模型视图而非第二份存储） | ✅ | `ModelGraphWorkbench.tsx`、`OntologyDetail.tsx`、`test_model_editor.py` |
| **指标口径**（对象／聚合／度量／维度／过滤；过滤表达式走规则沙箱；认证、弃用与恢复；公式随版本冻结但发布后仍可治理；派生与模型包支持；生成指标契约） | ✅ | `metric_definitions.py`、`MetricsPanel.tsx`、`governance.py`、`ontology_bundle.py`、`codegen.py`、`test_metric_definitions.py` |
| **MCP 建模服务**（stdio JSON-RPC；扫描 → 生成草案 → 调整模型 → 值类型／指标／操作 → 映射审核与操作预检 → 显式确认后发布；审计 actor；来源凭据脱敏） | ✅ | `mcp_server.py`、`cli.py`、`docs/mcp.zh-CN.md`、`test_mcp_server.py` |
| **有依据的智能问数**（问题 → 指标／对象 → 可见参数化 SQL → 结果 → 图表；无法解释时拒绝猜测；角色能力与行级过滤编译进查询；收藏看板按当前权限重新计划） | ✅ | `analytics.py`、`analytics_routes.py`、`Analytics.tsx`、`docs/analytics.zh-CN.md`、`test_analytics.py` |
| 集中式路由→能力策略表（未登记默认仅管理员） | ✅ | `access_policy.py` |
| **插件可注册路由权限策略** | ✅ | `access_policy.py` |
| 审计 actor 取自认证身份，不接受客户端自报 | ✅ | `api.py`、`auth.py` |
| 凭据脱敏（连接串密码段、API Key 首尾） | ✅ | `credentials.py` |
| **请求标识贯穿响应与日志**（`X-Request-Id`，调用方可传入但先校验字符集） | ✅ | `tracing.py`、`request_logger.py` |
| **访问日志**（记路径不记查询串；5xx 与 4xx 分级） | ✅ | `request_logger.py` |
| **结构化日志**（`ONTOLOGY_LOG_FORMAT=json`，每条记录都带请求 id） | ✅ | `logging_config.py` |
| **500 响应带 `requestId`**（异常文本只进日志，不进响应体） | ✅ | `request_logger.py` |
| **请求限流**（认证之前生效，默认关闭，登录另有更严限额） | ✅ | `rate_limiter.py` |
| CSRF 防护 | 📋 | **当前形态下不适用**：Bearer 头认证、无 cookie，见 [`SECURITY.md`](../SECURITY.md) |
| 凭据静态加密 | 📋 | 无：凭据明文存放于平台库，该库即凭据存储，见[已知限制](limitations.zh-CN.md) |
| 权限行级过滤 `filter_expression` | ✅ | `check_permission` 传入实例时真实求值 |
| **检索期权限过滤**（引用不得越过调用者可读的对象） | ✅ | `retrieval.py`：锚定后、排序前，判定失败按拒绝 |
| 权限策略本体维度 | ✅ | 按 `(role, ontology, object)` 索引，0 表示通配 |
| 多租户隔离（独立 schema + `tenant_id` 双保险） | ✅ | `tenancy.py` |
| 租户开通与枚举 | ✅ | `tenancy.py` |
| 跨租户访问检测（fail-closed） | ✅ | `tenancy.py` |
| **SSO 单点登录**（JWT 断言校验，组→角色映射） | ✅ | `sso.py` |
| **SSO 未映射即拒绝**（不给默认角色） | ✅ | `sso.py` |
| 数据字典、部门／岗位数据权限 | 📋 | — |

## 语义服务

| 能力 | 状态 | 实现位置 |
|---|:--:|---|
| 领域中立性（平台代码零内置行业词汇） | ✅ | `vocabulary.py`、`config.py` |
| 自然语言语义问答（意图路由、实例识别） | ✅ | `natural_language.py` |
| 智能体角色按已接入领域运行时派生 | ✅ | `agent_roles.py`、`agent.py` |
| 操作预检与写回执行（HTTP／HTTPS） | ✅ | `automation.py` |
| **写回执行器可注册**（按 scheme 分发） | ✅ | `automation.py`、`registry.py` |
| 模型层 OpenAI 兼容协议，自定义 Base URL 与订阅 | ✅ | `model_client.py` |
| 鉴权方式可选 / 扩展字段可关闭 / 附加请求头 | ✅ | `model_client.py` |
| 未配置密钥时回退本地启发式 | ✅ | `model_client.py` |
| **模型响应按字段归一化**：单个字段形状不对只损失该字段，并出现在 `unreadableModelFields` 中 | ✅ | `model_client.py` |
| 工作台聚合视图（待处理事项按阻断优先） | ✅ | `workbench.py` |
| 知识图谱预览（含建模缺口诊断） | ✅ | `graph_view.py` |
| 文档知识库（条款切分 + 可引用定位） | ✅ | `knowledge_documents.py` |
| 知识条目锚定本体对象／规则 | ✅ | `knowledge_documents.py` |
| 检索后端 SPI（默认 BM25，零外部依赖） | ✅ | `retrieval.py` |
| 嵌入模型 SPI（默认哈希 n-gram） | ✅ | `retrieval.py` |
| 带引用的判定答案（护城河第三段） | ✅ | `natural_language.py` |
| 向量数据库内置集成（pgvector／Milvus） | 📋 | 未内置，可通过 SPI 注册 |
| 多轮对话持久化 | ✅ | `conversations.py`，刷新不丢上下文 |
| 反馈闭环（满意度／纠正／转人工） | ✅ | `conversations.py` |
| 反馈锚定到决策记录 | ✅ | `conversations.py` |
| 渠道接入（企微／钉钉／飞书／网页挂件） | 📋 | — |
| 定时调度器 | 📋 | 无任何 scheduler／cron |

| MQ／RPC／直写库／存储过程内置执行器 | 📋 | 未内置，但可自行注册，见[扩展指南](extending.md) |
| **管理控制台**（React + antd，上面每项能力都有页面） | ✅ | `frontend/` |
| **中英双语控制台**（中文优先、英文完整；`?lang=en` 可以给链接钉住语言） | ✅ | `frontend/src/i18n/`、`test_ui_messages.py` |
| 服务端自身错误文本的语言 | ⚠️ | 209 个端点的 `detail` 是中文；界面按 code 翻译拿到的那些句子，其余照原样显示 |
| 拆分为多个 PyPI 发行包 | 📋 | 目前是单包 + extras |
