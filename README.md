# AI知识库 — 企业级 AI-Native Web 知识与数据分析平台

[![CI](https://github.com/guyue55/ai-knowledge-platform/actions/workflows/ci.yml/badge.svg)](https://github.com/guyue55/ai-knowledge-platform/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/guyue55/ai-knowledge-platform)](https://github.com/guyue55/ai-knowledge-platform/releases)
[![Docs](https://img.shields.io/badge/Docs-GitHub%20Pages-6366f1)](https://guyue55.github.io/ai-knowledge-platform/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)

本项目旨在构建一套**商业协议安全（核心 MIT / Apache-2.0 / BSD / PG License）、100% Dev/Prod 同构、高精防幻觉、知识可持续自进化**的企业级 AI-Native Web 平台，同时覆盖：
- **非结构化知识高精问答与协同沉淀**（轻量统一文档解析 `markitdown[docx]` / `pdfplumber` / `markdownify` + 可选外部 MinerU OCR 热配置 + Contextual Retrieval + `pgvector/pg_bigm` + OpenFGA 两段式权限过滤 + 分栏式知识库工作台 + 审核台与反馈降权飞轮）
- **结构化多年统计与趋势分析**（Cube 语义层 + DuckDB + SQLGlot AST 校验 + ECharts 可视化）
- **平台治理与安全隔离**（PostgreSQL 16 处 `FORCE ROW LEVEL SECURITY`、Keycloak 平台成员管理与停用即拦截、M2M 哈希凭据接入、操作审计与全空间反馈看板）
- **统一 Web 与外部 AI 客户端接入**（React 19 组装式 UI + Agentgateway + FastMCP v4）

---

## 快速入口

- **开发前必读契约**：[AGENTS.md](./AGENTS.md)
- **唯一拍板技术栈与拓扑**：[docs/architecture/唯一拍板实施蓝图.md](./docs/architecture/唯一拍板实施蓝图.md)
- **分阶段开发实施计划**：[docs/plans/2026-12-17-mvp-implementation-plan.md](./docs/plans/2026-12-17-mvp-implementation-plan.md)
- **暂缓的重型依赖与资源评估**：[docs/plans/deferred-heavy-items.md](./docs/plans/deferred-heavy-items.md)
- **完整目录与模块边界**：[docs/architecture/项目目录结构与模块边界规范.md](./docs/architecture/项目目录结构与模块边界规范.md)
- **架构全套文档索引**：[docs/architecture/README.md](./docs/architecture/README.md)
- **贡献与安全**：[CONTRIBUTING.md](./CONTRIBUTING.md) · [SECURITY.md](./SECURITY.md) · [LICENSE](./LICENSE)
- **版本与发布**：[CHANGELOG.md](./CHANGELOG.md) · [发布指南](./docs/releasing.md)

---

## 基础设施一键启动（100% Dev/Prod 同构底座，按 Profile 分阶段启用）

> **安全提醒**：`infra/.env.example` 与 `scripts/init-keycloak-realm.py` 中的示例密码、密钥仅用于**本地开发**，任何非本地部署前必须全部替换。

```bash
cd infra
cp .env.example .env
# 按需修改 .env 中的密钥与各独立服务数据库密码

# 1. 首期默认启动核心 9 服务（跑通完整权限问答闭环）
docker compose up -d

# 2. 按阶段启用观测、分析、MCP 网关与治理服务
docker compose --profile observability --profile analytics --profile gateway --profile governance up -d
```

- 统一对外入口：`http://localhost`（非网关调试端口全部仅绑定 `127.0.0.1`）
- 详细端口映射与配置说明见 [docs/architecture/全栈版本锁定与Docker部署指南.md](./docs/architecture/全栈版本锁定与Docker部署指南.md)

---

## 本地应用运行与全量验收

```bash
# 1. 启动独立 Taskiq 异步入库 Worker（连接 Valkey Streams）
./scripts/run-taskiq-worker.sh

# 2. 启动主业务 FastAPI（启用本地/外部 OpenAI 兼容 LLM 与 Valkey 异步队列）
cd services/api && uv run uvicorn api.main:app --host 0.0.0.0 --port 8000

# 3. 启动 React 19 + Vite 前端工作台（通过 Caddy http://localhost 统一访问）
cd apps/web && pnpm dev

# 4. 全量一键回归（静态检查 + Cube 自检 + Alembic 16 处 RLS + 全量单测 + 前端构建 + 评测集门禁）
./scripts/verify-all.sh

# 5. RustFS 对象存储备份 + 独立临时库回档对账演练（零污染主库）
./scripts/backup-and-restore-drill.sh

# 6. 100 题四桶在线安全与召回评测
cd services/api && EVAL_BASE_URL=http://localhost uv run python ../../evals/runners/run_seed_evals.py
```

---

## 核心目录结构

| 目录 | 说明 |
| :--- | :--- |
| `apps/web/` | React 19 + Vite SPA 组装式前端（`pnpm` 管理） |
| `packages/shared-py/` | 轻量 Python 共享包（RLS `set_config`、领域 Schema、Chunk 指纹） |
| `services/api/` | 主业务 API、LangGraph 编排与 FastMCP v4 服务（独立 `uv.lock`） |
| `services/ingestion/` | 独立文档解析、脱敏与增量入库 Worker（独立 `uv.lock`） |
| `semantic/cube/` | Cube 语义层模型与 Fail-Closed 多租户配置（挂载至 `cube` 容器 `/cube/conf`） |
| `evals/` | 黄金问答集与多轮轨迹仿真评测门禁 |
| `infra/` | 20 个服务定义（默认 9 个核心服务）的 Docker Compose 底座、PG 定制镜像与 OpenFGA 权限模型 DSL |
| `specs/` | Spec-Driven Development 功能规格、计划与验收标准 |
| `docs/` | 架构基准文档（`architecture/`）、架构决策记录（`adr/`）与实施计划（`plans/`） |

---

## 开源协议

本项目基于 [MIT License](./LICENSE) 开源。
