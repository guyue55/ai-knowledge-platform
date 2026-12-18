# ADR-0001：核心技术栈选型与 100% Dev/Prod 同构原则

- **状态**：已批准（2026-12-17）
- **背景**：从零构建全面接入 AI 与 Agent 的企业级 Web 知识与分析平台，需同时满足高精检索、确定性多年统计分析、沟通知识自进化、严格多租户权限隔离以及闭源商业合规。

## 决策
1. **严格商业安全开源栈（全 MIT / Apache-2.0 / BSD / PG License）**：
   - 核心服务端与闭源分发链路不引入 `AGPL-3.0` / `GPL-3.0` / `ELv2` / `BSL 1.1` 组件。
   - 明确剔除已归档停更的 `MinIO CE`（改用 `RustFS >= 1.0.0 GA`）与已废弃的 `HumanLayer` 旧 Python SDK（改用 `LangGraph interrupt()`）；PostgreSQL 备份统一选用 `WAL-G`（Apache-2.0，ZSTD/LZ4 流式直推 RustFS；注：`pgBackRest` 仍在维护但本项目统一采用 `WAL-G`），ClickHouse 备份采用其原生 `BACKUP` / `RESTORE` 机制。
   - 安全基线锁定：`Keycloak >= 26.7.2`（推荐 `26.8`）、`Better Auth >= 1.6.5`；`Agentgateway` 统一承担 LLM + MCP 路由，去除独立 `LiteLLM Proxy`。
2. **100% Dev/Prod 同构原则（Dev/Prod Parity）**：
   - 严禁本地开发与生产环境使用不同引擎（例如禁止本地用 `Better Auth / Taskiq / pgvector` 而生产切 `Keycloak / Temporal / Qdrant`）。
   - 立项即拍板单一引擎，开发机通过共享远程 Dev 底座或低内存配额配置（如 ClickHouse `low-memory.xml`）保持组件完全一致。
3. **两段式权限过滤铁律**：
   - `OpenFGA (v1.23.0)` 采用“容器层级前置粗过滤 + Top-K `BatchCheck` 二次精确裁决”，规避海量文档下 `ListObjects` 的性能墙。

## 后果与约束
- 所有后续工程实现与新成员接入必须遵守上述边界；若需更改任何核心组件或引入新协议依赖，须新增 ADR 评审后方可执行。
