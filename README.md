<div align="center">

# AI知识库

**企业级 AI-Native Web 知识问答、协同沉淀与数据分析平台**

商业协议安全 · Dev/Prod 同构 · 引用溯源防幻觉 · 细粒度权限隔离（RLS + OpenFGA）

<p>
  <a href="https://github.com/guyue55/ai-knowledge-platform/actions/workflows/ci.yml"><img src="https://github.com/guyue55/ai-knowledge-platform/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://github.com/guyue55/ai-knowledge-platform/releases"><img src="https://img.shields.io/github/v/release/guyue55/ai-knowledge-platform" alt="Release"></a>
  <a href="https://guyue55.github.io/ai-knowledge-platform/"><img src="https://img.shields.io/badge/Docs-GitHub%20Pages-6366f1" alt="Docs"></a>
  <a href="./LICENSE"><img src="https://img.shields.io/badge/License-Apache%202.0-blue.svg" alt="License: Apache-2.0"></a>
  <a href="https://m8ven.ai/mcp/guyue55/ai-knowledge-platform?s=readme"><img src="https://m8ven.ai/badge/mcp/guyue55/ai-knowledge-platform" alt="M8ven Score"></a>
</p>

<p>
  <img src="https://img.shields.io/badge/Python-3.12+-3776AB?logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/FastAPI-API%20%26%20MCP-009688?logo=fastapi&logoColor=white" alt="FastAPI">
  <img src="https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black" alt="React 19">
  <img src="https://img.shields.io/badge/PostgreSQL-17%20%2B%20pgvector-4169E1?logo=postgresql&logoColor=white" alt="PostgreSQL 17">
  <img src="https://img.shields.io/badge/Keycloak-26-4D4D4D?logo=keycloak&logoColor=white" alt="Keycloak 26">
  <img src="https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white" alt="Docker Compose">
</p>

<p>
  <a href="#界面预览">界面预览</a> ·
  <a href="#核心能力">核心能力</a> ·
  <a href="#系统架构">系统架构</a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="#目录结构">目录结构</a> ·
  <a href="#质量与评测">质量与评测</a> ·
  <a href="./docs/releasing.md">发布指南</a>
</p>

</div>

---

## 界面预览

> 以下截图均来自本地演示环境（纯脱敏统计与演示审计数据，`1024×640`）。问答台与知识库截图已移除，待使用纯虚构演示库重新生成后补齐。

| 统计看板（只读范围校验 + 可视化分布） | 安全治理（不可篡改操作审计日志） |
| :---: | :---: |
| ![统计看板](./docs/assets/analytics-dashboard.png) | ![操作审计日志](./docs/assets/audit-governance.png) |

---

## 核心能力

| 维度 | 当前实现 |
| :--- | :--- |
| **高精防幻觉问答** | `pgvector` + `pg_bigm` 混合召回、Contextual Retrieval、流式 SSE 状态与引用溯源侧栏、证据不足安全拒答、历史会话读回按当前权限二次校验（撤权即遮蔽） |
| **知识协同与审核闭环** | 分栏式知识库工作台、目录管理、在线编辑（含 `expected_version` 乐观锁防覆盖）与历史版本恢复、候选版本审核（`pending` / `rejected` 双重召回门禁）、反馈沉淀飞轮 |
| **多格式文档解析与入库** | 轻量统一解析（`markitdown[docx]` / `pdfplumber` / `markdownify`）+ 可选外部 MinerU OCR Web 热配置；Taskiq + Valkey Streams 异步队列与 M2M 哈希凭据接入 |
| **结构化统计与看板** | Cube 语义层 Fail-Closed 多租户配置 + DuckDB + SQLGlot AST 校验 + ECharts 可视化与 CSV 导出 |
| **平台治理与安全隔离** | PostgreSQL **17 处** `FORCE ROW LEVEL SECURITY`、OpenFGA 细粒度两段式权限过滤、Keycloak 26 中文品牌登录主题（`ai-kb`）与平台成员停用拦截、只追加审计日志 |
| **开放生态与客户端接入** | React 19 + Vite 组装式前端工作台、交互式 OpenAPI 门户、Agentgateway + FastMCP v4（支持外部桌面 AI 客户端直连 `/mcp`） |

---

## 系统架构

```mermaid
flowchart TB
    User["Web 浏览器 / 外部 MCP 客户端"] --> Caddy["Caddy 统一入口"]
    Caddy --> Web["React 19 + Vite SPA"]
    Caddy --> KC["Keycloak 26 (OIDC / 中文主题 ai-kb)"]
    Caddy --> API["FastAPI 主服务 + FastMCP v4"]
    Caddy -. "profile: gateway" .-> GW["Agentgateway (/mcp)"]

    API --> FGA["OpenFGA 细粒度授权"]
    API --> PG["PostgreSQL 17 (pgvector + pg_bigm + 17 处 FORCE RLS)"]
    API --> Valkey["Valkey (队列 / 缓存)"]
    API --> RustFS["RustFS 对象存储"]
    API -. "profile: analytics" .-> Cube["Cube 语义层 + DuckDB"]

    Valkey --> Worker["Taskiq 异步入库 Worker"]
    Worker --> PG
    Worker --> RustFS
    API -. "profile: observability" .-> LF["Langfuse + ClickHouse"]
```

- **基础设施同构底座**：`infra/docker-compose.yml` 定义共 **20 个服务**，默认仅启动 **9 个核心服务**即可跑通完整权限问答闭环；观测（`observability`）、分析（`analytics`）、MCP 网关（`gateway`）、治理（`governance`）与本地模型（`local-models`）均按 Profile 按需启用。
- **核心协议安全**：核心组件采用 MIT / Apache-2.0 / BSD / PostgreSQL License。

---

## 快速开始

> **安全提醒**：`infra/.env.example` 与 `scripts/init-keycloak-realm.py` 中的示例密码、密钥仅用于**本地开发**，任何非本地部署前必须全部替换。

### 1. 启动基础设施底座

```bash
# 生产部署推荐：一键生成强随机密钥并设 chmod 600（拒绝覆盖已有 infra/.env）
./scripts/gen-prod-env.sh

cd infra
# 本地开发也可直接复制模板：cp .env.example .env
# 按需修改 .env 中的密钥、PUBLIC_DOMAIN 与各独立服务数据库密码

# 默认启动 9 个核心服务（Caddy / PG17 / PgBouncer / Valkey / RustFS / Keycloak / OpenFGA）
docker compose up -d

# 按需启用扩展能力
docker compose --profile observability --profile analytics --profile gateway --profile governance up -d
```

- 统一对外入口：`http://localhost`（非网关调试端口全部仅绑定 `127.0.0.1`）
- 已发布的 GHCR 镜像（生产部署参考 [docs/releasing.md](./docs/releasing.md) 与 `infra/docker-compose.prod.yml`）：
  ```bash
  docker pull ghcr.io/guyue55/ai-knowledge-platform/api:0.1.8
  docker pull ghcr.io/guyue55/ai-knowledge-platform/web:0.1.8
  ```
- **AI Agent 一键接入（Agent Skills / `SKILL.md`）**：
  ```bash
  # 安装到支持 agentskills.io 的 AI 工具（Claude Code / Cursor / Codex CLI / Gemini CLI 等）
  npx skills add guyue55/ai-knowledge-platform
  ```
  也可直接将 [skills/ai-knowledge-platform/SKILL.md](./skills/ai-knowledge-platform/SKILL.md) 链接发给 AI 按步骤部署、校验 `/api/v1/ready`、接入 `/mcp` 或调用推送 API。
- 详细端口映射与配置说明见 [全栈版本锁定与 Docker 部署指南](./docs/architecture/全栈版本锁定与Docker部署指南.md)。

### 2. 启动本地应用服务

```bash
# 1. 启动独立 Taskiq 异步入库 Worker（连接 Valkey Streams）
./scripts/run-taskiq-worker.sh

# 2. 启动主业务 FastAPI（连接本地/外部 OpenAI 兼容 LLM）
cd services/api && uv run uvicorn api.main:app --host 0.0.0.0 --port 8000

# 3. 启动 React 19 + Vite 前端工作台（通过 Caddy http://localhost 统一访问）
cd apps/web && pnpm dev
```

---

## 质量与评测

```bash
# 全量一键回归（静态检查 + Cube 自检 + Alembic 17 处 RLS + 全量单测 + 前端 test/typecheck/build）
./scripts/verify-all.sh

# 版本声明、uv.lock 本地包、site/index.html、双 SKILL.md、server.json 与 CHANGELOG 一致性校验（17 处目标）
python3 scripts/check-version-sync.py --tag v0.1.14

# 校验 GHCR 镜像来源证明（SLSA Provenance + SPDX SBOM，v0.1.10+）
gh attestation verify oci://ghcr.io/guyue55/ai-knowledge-platform/api:0.1.14 --owner guyue55
gh attestation verify oci://ghcr.io/guyue55/ai-knowledge-platform/web:0.1.14 --owner guyue55

# 极简只读 CLI（--json 输出，适合终端 Agent 零 MCP 调用）
python3 scripts/aikb_cli.py ready --base-url http://localhost --json

# 生产首个租户与管理员幂等引导预校验（零硬编码密码、默认 tenant_id=default、关闭 Direct Access Grants）
python3 scripts/bootstrap-prod-admin.py --dry-run

# RustFS 对象存储备份 + 独立临时库回档对账演练（零污染主库）
./scripts/backup-and-restore-drill.sh

# 100 题四桶在线安全与召回评测
cd services/api && EVAL_BASE_URL=http://localhost uv run python ../../evals/runners/run_seed_evals.py
```

---

## 目录结构

| 目录 | 说明 |
| :--- | :--- |
| `apps/web/` | React 19 + Vite SPA 组装式前端（`pnpm` 管理） |
| `packages/shared-py/` | 轻量 Python 共享包（RLS `set_config`、领域 Schema、Chunk 指纹） |
| `services/api/` | 主业务 API、LangGraph 编排与 FastMCP v4 服务（独立 `uv.lock`） |
| `services/ingestion/` | 独立文档解析、脱敏与增量入库 Worker（独立 `uv.lock`） |
| `semantic/cube/` | Cube 语义层模型与 Fail-Closed 多租户配置（挂载至 `cube` 容器 `/cube/conf`） |
| `evals/` | 黄金问答集与多轮轨迹仿真评测门禁 |
| `infra/` | 20 个服务定义的 Docker Compose 底座、PG 定制镜像、OpenFGA 模型与 Keycloak 中文主题 |
| `site/` | GitHub Pages 文档门户、LLM 索引（`llms.txt`）与交互式 OpenAPI 契约（`api.html`） |
| `skills/` | 对外分发的双 Agent Skill（`ai-knowledge-platform`、`ai-kb-query`，支持 `npx skills add`） |
| `.devcontainer/` | 固定 digest 的开发/测试容器沙箱配置（`devcontainer.json`） |
| `server.json` | MCP Registry 官方 `2025-12-11` schema 描述文件（纳入 17 处版本门禁） |
| `specs/` | Spec-Driven Development 功能规格、计划与验收标准 |
| `docs/` | 架构基准（`architecture/`）、ADR（`adr/`）、实施计划（`plans/`）、展示素材（`assets/`）与发版指南（`releasing.md`） |

---

## 文档导航

- **开发与发版契约**：[AGENTS.md](./AGENTS.md) · [发布指南](./docs/releasing.md) · [CHANGELOG.md](./CHANGELOG.md)
- **架构与实施蓝图**：[唯一拍板实施蓝图](./docs/architecture/唯一拍板实施蓝图.md) · [架构文档索引](./docs/architecture/README.md) · [目录结构与模块边界](./docs/architecture/项目目录结构与模块边界规范.md)
- **计划与演进**：[MVP 实施计划](./docs/plans/2026-12-17-mvp-implementation-plan.md) · [生产部署双路线手册](./docs/deployment-routes-gcp.md) · [暂缓的重型依赖评估](./docs/plans/deferred-heavy-items.md) · [Agent Skill (`SKILL.md`)](./skills/ai-knowledge-platform/SKILL.md) · [只读查询 Skill (`ai-kb-query`)](./skills/ai-kb-query/SKILL.md) · [知识胶囊导出规格](./specs/skill-export/spec.md) · [AI 原生 3 阶段蓝图](./docs/plans/ai-native-3-phase-blueprint.md) · [AI 原生 GitHub 项目规范](./docs/standards/ai-native-github-repo-standard.md)
- **协作与安全**：[CONTRIBUTING.md](./CONTRIBUTING.md) · [CODE_OF_CONDUCT.md](./CODE_OF_CONDUCT.md) · [SUPPORT.md](./SUPPORT.md) · [SECURITY.md](./SECURITY.md) · [LICENSE](./LICENSE) · [NOTICE](./NOTICE)

---

## 开源协议

本项目基于 [Apache-2.0 License](./LICENSE) 开源（历史版本 `v0.1.0`–`v0.1.12` 发布时采用 MIT License）。
