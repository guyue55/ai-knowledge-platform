# 企业级 AI-Native Web 基础设施开源选型指南（非 AI 核心模块篇）

> **调研基准时间**：2026 年 12 月
> **配套文档**：AI 与知识引擎部分见 [企业级AI-Native-Web标准知识架构与开源选型指南.md](./企业级AI-Native-Web标准知识架构与开源选型指南.md)
> **核心目标**：清晰划定“不重复造轮子的基础设施边界”，把团队研发精力全部留给真正有壁垒的业务模型与知识治理逻辑。

---

## 一、 整体边界划分：哪些直接集成开源 vs 哪些值得自研

| 类别 | 模块 | 结论 | 原因 |
| :--- | :--- | :--- | :--- |
| **直接用开源** | 身份认证（OIDC / SSO / MFA / Passkey） | **严禁手写** | 安全与合规细节极多，用 Keycloak / Zitadel / Better Auth 等成熟方案 |
| **直接用开源** | 细粒度权限引擎（RBAC / ReBAC / 策略） | **直接集成** | 文档/项目/文件夹继承权限极其复杂，用 OpenFGA / SpiceDB / Casbin / OPA |
| **直接用开源** | API / LLM / MCP 统一网关 | **直接集成** | 限流、熔断、JWT 鉴权、MCP/A2A 路由已有成熟开源代理 |
| **直接用开源** | 异步任务与长时持久化工作流 | **直接集成** | 批量解析、夜间记忆整理、审批流断点续传用 Temporal / Taskiq / Trigger.dev |
| **直接用开源** | 前端 AI 对话交互与流式协议 | **直接集成** | AG-UI 1.0 协议、Vercel AI SDK、Assistant-UI / CopilotKit 已标准化 |
| **直接用开源** | 富文本 / Markdown / 协同 Wiki 编辑器 | **直接集成** | 光标协同、Slash 命令、表格嵌套极耗工时，直接集成 Tiptap / BlockNote |
| **直接用开源** | 对象存储（S3 兼容） | **直接集成** | ⚠️ **MinIO CE 已于 2026 年归档停更**，新项目改用 RustFS / SeaweedFS |
| **直接用开源** | 实时推送 / 多渠道通知 / 图表 / 可观测 | **直接集成** | Centrifugo / Novu / ECharts / Langfuse + ClickHouse 开箱即用 |
| **必须自研** | 领域数据模型、业务指标口径、审核审批业务流、知识治理闭环 | **核心壁垒** | 只有这些决定企业独有的业务效率、数据准确度与组织护城河 |

---

## 二、 10 大基础设施模块成熟开源工具清单（2026-12 核验版）

### 模块 1：统一身份认证与单点登录（Auth / OIDC / OAuth2 / MFA / Passkey）

| 工具 | 仓库地址 | 2026 最新版本 | 开源协议 | 选型建议 |
| :--- | :--- | :--- | :--- | :--- |
| **Keycloak** ⭐大企业首选 | [keycloak/keycloak](https://github.com/keycloak/keycloak) | `v26.8.x` | **Apache-2.0** | CNCF 孵化，支持标准 OIDC/SAML/LDAP/企业 IdP 联邦，最稳妥的企业级标准件 |
| **Zitadel** | [zitadel/zitadel](https://github.com/zitadel/zitadel) | `v4.x` | **Apache-2.0** | Go 编写，原生多租户与事件溯源，资源占用比 Keycloak 更轻 |
| **authentik** | [goauthentik/authentik](https://github.com/goauthentik/authentik) | `v2026.11.x` | **MIT**（核心）/ 专有（企业特性） | 后台 UI 与蓝图编排极友好，注意部分企业高级特性为专有协议 |
| **Logto** | [logto-io/logto](https://github.com/logto-io/logto) | `v1.47.x` | **MPL-2.0** | 对现代 SaaS 多租户组织模型非常友好，前端登录体验佳 |
| **Better Auth** ⭐TS全栈首选 | [better-auth/better-auth](https://github.com/better-auth/better-auth) | `v1.7.x` | **MIT** | TypeScript 生态最火的轻量认证框架，直接长在业务库上，免去独立认证集群运维 |

---

### 模块 2：细粒度授权与多租户权限引擎（RBAC / ABAC / ReBAC）
在 AI 知识库中，文档、目录、项目、群聊往往存在“层级继承 + 临时分享 + 外部访客”权限，手写 SQL 极易出错或性能雪崩。

| 工具 | 仓库地址 | 开源协议 | 适用场景与选型建议 |
| :--- | :--- | :--- | :--- |
| **OpenFGA** ⭐文档权限首选 | [openfga/openfga](https://github.com/openfga/openfga) | **Apache-2.0** | CNCF 项目，Google Zanzibar 模型，天然适合“租户 → 项目 → 文件夹 → 文档”继承权限与两段式过滤（容器粗过滤 + `BatchCheck`） |
| **SpiceDB** | [authzed/spicedb](https://github.com/authzed/spicedb) | **Apache-2.0**（核心）/ 商业（企业附加） | 同样基于 Zanzibar 模型，强一致性保障（ZedToken）极严谨 |
| **OPA (Open Policy Agent)** | [open-policy-agent/opa](https://github.com/open-policy-agent/opa) | **Apache-2.0** | CNCF 毕业项目，通用 Rego 策略引擎，适合 API 网关层与 AI 工具调用前的规则校验 |
| **Casbin** | [apache/casbin](https://github.com/apache/casbin) | **Apache-2.0** | 嵌入式库（Python/Go/Node），适合单体应用内实现标准 RBAC/ABAC，零外部服务依赖 |
| **Permify** | [Permify/permify](https://github.com/Permify/permify) | **⚠️ AGPL-3.0** | Zanzibar 授权服务，注意 AGPL-3.0 协议限制 |

---

### 模块 3：API / LLM / MCP 统一网关（路由、限流、安全边界）

| 工具 | 仓库地址 | 开源协议 | 选型建议 |
| :--- | :--- | :--- | :--- |
| **Agentgateway** ⭐MCP/A2A首选 | [agentgateway/agentgateway](https://github.com/agentgateway/agentgateway) | **Apache-2.0** | AI 原生网关，原生统一支持 **LLM + MCP + A2A** 路由、RBAC/CEL 鉴权与 OpenTelemetry |
| **Agent Router** (原 Envoy AI Gateway) | [envoyproxy/ai-gateway](https://github.com/envoyproxy/ai-gateway) | **Apache-2.0** | 已移交 Linux Foundation Agentic AI Foundation 并更名为 Agent Router，基于 Envoy，高并发云原生网关首选 |
| **Apache APISIX** | [apache/apisix](https://github.com/apache/apisix) | **Apache-2.0** | 成熟高性能 API 网关，内置 AI Gateway 插件与 JWT/OIDC 校验 |
| **Kong Gateway** | [Kong/kong](https://github.com/Kong/kong) | **Apache-2.0**（核心） | 传统 API 网关生态最广，企业治理插件多为商业版 |

---

### 模块 4：异步任务队列与持久化长工作流（Background Jobs & Workflows）
用于文档批量解析、夜间记忆反思重构、多步骤审批中断与恢复。

| 工具 | 仓库地址 | 2026 最新版本 | 开源协议 | 选型建议 |
| :--- | :--- | :--- | :--- | :--- |
| **Temporal** ⭐长流程首选 | [temporalio/temporal](https://github.com/temporalio/temporal) | `v1.32.x` | **MIT** | 持久化状态机，任务跑几天、机器重启、人工审批卡点都能精确断点续传，跨语言（Go/Python/TS） |
| **Taskiq** ⭐Python轻量首选 | [taskiq-python/taskiq](https://github.com/taskiq-python/taskiq) | `v1.2.x` | **MIT** | 原生 `async/await` 设计，FastAPI 项目用来替代老旧 Celery 的轻量首选 |
| **Celery** | [celery/celery](https://github.com/celery/celery) | `v5.7.x` | **BSD-3-Clause** | 历史最悠久、生态稳，适合已有 Redis/RabbitMQ 的传统 Python 栈 |
| **Trigger.dev** | [triggerdotdev/trigger.dev](https://github.com/triggerdotdev/trigger.dev) | `v4.8.x` | **Apache-2.0** | TypeScript/Next.js 全栈项目的持久化后台任务与长流程首选 |

---

### 模块 5：前端 AI 对话交互与流式协议（AI Chat UI & Protocol）

| 工具 | 仓库地址 | 2026 最新版本 | 开源协议 | 选型建议 |
| :--- | :--- | :--- | :--- | :--- |
| **AG-UI Protocol** ⭐协议标准 | [ag-ui-protocol/ag-ui](https://github.com/ag-ui-protocol/ag-ui) | **1.0 冻结规范** | **MIT** | 标准化 Agent-to-UI 事件流（流式文本、工具调用态、前端状态同步、人工确认卡点），解耦前后端 |
| **Vercel AI SDK** | [vercel/ai](https://github.com/vercel/ai) | `v7.x` | **Apache-2.0** | React/Next.js 对话流式钩子与 Generative UI 事实标准 |
| **Assistant-UI** | [assistant-ui/assistant-ui](https://github.com/assistant-ui/assistant-ui) | `v0.15.x` / `v0.3.x` | **MIT** | 可高度定制的 React AI 聊天组件库（带分支对话、工具卡片、Markdown/代码高亮） |
| **CopilotKit** | [CopilotKit/CopilotKit](https://github.com/CopilotKit/CopilotKit) | `v1.90.x` | **MIT** | 专注把应用内嵌“副驾驶（In-App Copilot）”与 LangGraph 深度绑定 |

---

### 模块 6：在线知识库 / Markdown 富文本协同编辑器

| 工具 | 仓库地址 | 2026 最新版本 | 开源协议 | 选型建议 |
| :--- | :--- | :--- | :--- | :--- |
| **Tiptap** ⭐自研集成首选 | [ueberdosis/tiptap](https://github.com/ueberdosis/tiptap) | `v3.35.2` | **MIT**（核心）/ 专有（Pro 扩展） | 基于 ProseMirror，扩展生态最全，适合自研 Web 内嵌知识编辑与多人协同（Yjs） |
| **BlockNote** | [TypeCellOS/BlockNote](https://github.com/TypeCellOS/BlockNote) | `v0.57.0` | **MPL-2.0**（核心）/ **⚠️ GPL-3.0 or 专有**（XL 扩展） | 类 Notion 块级编辑器，开箱即用颜值高，注意 `@blocknote/xl-*` 扩展包协议限制 |
| **Outline** | [outline/outline](https://github.com/outline/outline) | `v1.13.0` | **⚠️ BSL 1.1** | 成品开源团队 Wiki（非纯组件），仅限内部自部署，禁止用于商业托管服务 |
| **Docmost** | [docmost/docmost](https://github.com/docmost/docmost) | `v0.98.1` | **⚠️ AGPL-3.0**（核心）/ 专有（ee） | 成品开源协同知识库，注意 AGPL-3.0 网络传染约束 |

---

### 模块 7：对象存储（S3 兼容文件/文档/Parquet 底座）

> **⚠️ 重要避坑**：**MinIO 社区版已结束维护周期**（2025 年剥离管理特性并停止公开镜像，2026 年初官方仓库已正式只读归档），**新项目请勿再选用 MinIO CE**。

| 工具 | 仓库地址 | 2026 最新版本 | 开源协议 | 选型建议 |
| :--- | :--- | :--- | :--- | :--- |
| **RustFS** ⭐MinIO 替代首选 | [rustfs/rustfs](https://github.com/rustfs/rustfs) | `v1.0.1` (`1.0.x GA`) | **Apache-2.0** | Rust 编写，完全兼容 S3 协议与 MinIO 数据迁移，自带现代化 Web 控制台，内存安全且协议干净 |
| **SeaweedFS** | [seaweedfs/seaweedfs](https://github.com/seaweedfs/seaweedfs) | 持续迭代 | **Apache-2.0**（核心） | 极擅长海量小文件（<1MB）与 AI 数据湖（支持 Iceberg/Lance 桶），非常成熟 |
| **Garage** | [Deuxfleurs/garage](https://github.com/Deuxfleurs/garage) | `v2.3.x`–`v2.6.0` | **⚠️ AGPL-3.0** | 极轻量、多节点跨地域分布，适合低资源自托管，注意 AGPL-3.0 协议 |

---

### 模块 8：实时通信、多渠道通知中心、BI 图表与系统可观测

| 模块 | 工具 | 仓库地址 | 2026 最新版本 | 开源协议 | 选型建议 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **实时推送** | **Centrifugo** | [centrifugal/centrifugo](https://github.com/centrifugal/centrifugo) | `v6.x` | **Apache-2.0** | 独立高性能 WebSocket/SSE 分发服务，把长连接压力从业务后端完全剥离 |
| **通知中心** | **Novu** | [novuhq/novu](https://github.com/novuhq/novu) | `v3.21.0+` | **MIT**（核心）/ 企业目录专有 | 统一管理站内信、邮件、飞书/Slack、Webhook 模板与去重聚合，避免各模块重复写通知 |
| **图表渲染** | **Apache ECharts** | [apache/echarts](https://github.com/apache/echarts) | `v6.1.0+` | **Apache-2.0** | 覆盖折线/柱状/桑基/关系图谱，完美配合后端分析沙箱返回的数据规格做渲染 |
| **嵌入式 BI** | **Apache Superset** | [apache/superset](https://github.com/apache/superset) | 持续迭代 | **Apache-2.0** | 若需要给业务管理员提供自主拖拉拽看板与 SQL Lab，可直接内嵌 |
| **日志/审计库** | **ClickHouse** | [ClickHouse/ClickHouse](https://github.com/ClickHouse/ClickHouse) | 持续迭代 | **Apache-2.0** | 存放高吞吐审计流水、Agent 调用明细、用户反馈行为日志，毫秒级聚合分析 |
| **全栈可观测** | **SigNoz** | [signoz/signoz](https://github.com/signoz/signoz) | `v0.166.0+` | **MIT**（核心）/ 专有（ee/） | 基于 OpenTelemetry + ClickHouse 的开源 APM/链路追踪/指标平台 |

---

## 三、 新项目“全栈不重复造轮子”拍板底座（对齐《唯一拍板实施蓝图》）

结合上一份 AI 知识引擎文档与本文基础设施选型，以 **商业闭源安全（全 MIT / Apache-2.0）+ 全环境同构** 为原则，锁定如下底座：

- **认证与权限**：`Keycloak 26.8`（单租户轻 SaaS 可全环境选 `Better Auth`）+ `OpenFGA v1.23`（项目默认私密，租户 → 项目 → 文件夹 → 文档）
- **网关与协议**：`Agentgateway v1.8`（统一 LLM + MCP + A2A）+ `FastMCP v4.2`
- **异步工作流**：全环境统一 **`Taskiq 1.2`**（基于 Valkey；仅在出现跨数天分布式事务补偿时升级 `Temporal`）
- **前端体验层**：`Refine v5` + `Assistant-UI` + `AG-UI 1.0` + `Tiptap v3`（知识编辑）+ `Apache ECharts v6`（分析图表）
- **存储与观测**：`PostgreSQL 17 (pgvector + pg_bigm)` + `PgBouncer` + `Valkey 8` + `RustFS 1.0.1` + `ClickHouse` + `Langfuse (MIT 核心)` + `Centrifugo v6`（`Novu` 按需追加）

> 按此配置，团队只需专注开发：**业务领域表结构、语义指标口径字典、知识确认审核流（HITL）与业务前端界面**，其余基础设施全部使用 2026 年最新且协议干净的成熟开源标准件。
