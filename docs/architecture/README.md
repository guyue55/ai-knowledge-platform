# 架构设计总览与文档索引

> 本目录沉淀了 **AI知识库** 项目（企业级 AI-Native Web 知识与数据分析平台）经过多轮行业调研、开源协议核查、CVE 安全基线核验与生产韧性对比后的终审架构体系。

## 一、 文档阅读顺序与定位

| 序号 | 文档 | 解决什么问题 |
| :--- | :--- | :--- |
| **0（必读总纲）** | **[唯一拍板实施蓝图.md](./唯一拍板实施蓝图.md)** | **消除所有二选一与依赖冲突，锁定唯一默认栈、服务拆分与 4 周落地路径** |
| 1 | [企业级AI-Native-Web标准知识架构与开源选型指南.md](./企业级AI-Native-Web标准知识架构与开源选型指南.md) | 总体六层架构、AI 知识引擎、自进化记忆与数据分析核心开源选型 |
| 2 | [企业级AI-Native-Web基础设施开源选型指南.md](./企业级AI-Native-Web基础设施开源选型指南.md) | Auth、细粒度权限、网关、工作流、编辑器、对象存储、推送/图表/可观测 10 大基础设施选型 |
| 3 | [架构核查报告与自研边界再压缩指南.md](./架构核查报告与自研边界再压缩指南.md) | 反查并再砍 70% 伪自研、修复组件坑点、锁定 2026 CVE 安全版本基线 |
| 4 | [全栈版本锁定与Docker部署指南.md](./全栈版本锁定与Docker部署指南.md) | 官方 Docker 镜像、SDK 版本、100% Dev/Prod 同构原则及 6 大生产必备配套 |
| 5 | [知识沉淀使用与架构持续迭代规范.md](./知识沉淀使用与架构持续迭代规范.md) | 运行期业务知识飞轮（5 大度量指标）与研发期 `AGENTS.md / ADR / Spec / Eval` 体系 |
| 6 | [行业标杆对比与生产级韧性补强方案.md](./行业标杆对比与生产级韧性补强方案.md) | 对标 Anthropic/Databricks/Uber 的 Workflow 优先、语义缓存、TAG 与轨迹评测 |
| 7 | [多租户安全纵深防御与增量入库管道设计.md](./多租户安全纵深防御与增量入库管道设计.md) | PG RLS + PgBouncer `SET LOCAL` 防串租户、CaMeL 防间接注入、增量切片 Diff 与墓碑删除 |
| 8 | [Web前端选型与组装式UI架构指南.md](./Web前端选型与组装式UI架构指南.md) | 成品 Chat 二开 vs 组装式 UI 积木（shadcn/ui + Refine + Assistant-UI + Tiptap + ECharts）选型 |
| 9 | [项目目录结构与模块边界规范.md](./项目目录结构与模块边界规范.md) | Monorepo 完整目录树、独立 `uv.lock` 依赖隔离、Cube 语义模型挂载与单向边界规则 |

## 二、 终审唯一拍板技术栈（全 MIT / Apache-2.0 / BSD / PG License）

- **入口与网关**：`Caddy` / `Traefik` → `Agentgateway v1.8`（LLM + MCP + A2A 统一数据面，替代独立 LiteLLM Proxy）+ `FastMCP v4.2`
- **认证与细粒度权限**：`Keycloak >= v26.7.2`（或轻量场景 `Better Auth >= v1.6.5`）+ `OpenFGA v1.23`（容器粗过滤 + Top-K `BatchCheck`）+ `PostgreSQL RLS (NOBYPASSRLS + SET LOCAL)`
- **数据、检索与存储**：`PgBouncer` + `PostgreSQL (pgvector 0.8.7 + pg_bigm/zhparser)`（或千万级 `Qdrant v1.20.3`）+ `Valkey 8`（缓存/队列/语义缓存）+ `ClickHouse LTS` + `RustFS >= 1.0.0 GA`（替代 MinIO CE）+ `WAL-G`（替代 pgBackRest）
- **解析、ASR 与脱敏**：`Docling 2.140 (RapidOCR/PaddleOCR)` + `Speaches`（会议转写）+ `Presidio`（PII 脱敏）
- **分析与编排**：`LangGraph 1.2`（确定性 Workflow 优先 + `interrupt()` HITL）+ `Taskiq 1.2`（或分布式长事务 `Temporal 1.32`）+ `Cube 1.8` + `DuckDB 2.0` + `SQLGlot 30.39` + `OpenSandbox 1.3 / gVisor` + `Flagsmith 2.295`
- **私有化推理（按需）**：`Hugging Face TEI`（Embedding/Rerank）+ `vLLM`
- **前端与可观测评测**：`Refine` + `Assistant-UI 0.15` + `AG-UI 1.0` + `Tiptap 3.35` + `Apache ECharts 6.1` + `@hey-api/openapi-ts` + `Centrifugo v6` + `Novu` + `Langfuse 4.72` + `Ragas 0.4` / `DeepEval 4.3`
