# AI知识库 MVP 分阶段开发实施计划

> **计划基准日期**：2026 年 12 月 17 日
> **架构依据**：[唯一拍板实施蓝图.md](../architecture/唯一拍板实施蓝图.md) · [项目目录结构与模块边界规范.md](../architecture/项目目录结构与模块边界规范.md)
> **硬性前提**：全流程遵守 [AGENTS.md](../../AGENTS.md) 全部 6 条红线（纯 MIT/Apache-2.0 商业安全栈、100% Dev/Prod 同构、PG RLS `SET LOCAL` + `NOBYPASSRLS`、OpenFGA 两段式过滤、确定性统计计算、知识入库脱敏与人工确认）。

---

## Phase 0：环境验收与依赖锁定（Day 1–2）

**目标**：验证 `infra/docker-compose.yml` 全栈 18 服务拉起健康，并锁死各独立包的依赖锁文件。

- **任务清单**：
  1. 在具备 Docker 环境的开发机执行 `cd infra && cp .env.example .env && docker compose up -d`，确认 PG17（含 `vector` + `pg_bigm`）、PgBouncer（`AUTH_QUERY`）、Valkey、RustFS（`rustfs-init` 建桶）、ClickHouse、Keycloak 26.8、OpenFGA 1.23、Agentgateway 1.8、Cube 1.8、Langfuse 4.72、Centrifugo 6、Flagsmith、Presidio 共 18 个核心服务全部健康就绪（`OpenSandbox`、`Novu`、`Speaches` 延后至 Phase 3 按需以 Compose Profile 加入）。
  2. 分别在 `services/api`、`services/ingestion`、`evals` 执行 `uv lock` 生成独立锁文件，核实零依赖冲突。
  3. 在 `apps/web` 初始化 React 19 + Vite + Tailwind CSS v4 (`@tailwindcss/vite`) + shadcn/ui + Refine v5 + TanStack Table v9 + Assistant-UI + Tiptap v3 + ECharts v6 + `oidc-client-ts` / `react-oidc-context` + `@hey-api/openapi-ts`，生成 `pnpm-lock.yaml`。
  4. 执行 `fga model validate` 验证 `infra/openfga/model.fga` 并推送到 OpenFGA Store。
- **验收 Checkpoint**：
  - `curl http://localhost/auth/health/ready` 与各基础设施健康检查全部返回 `200`；
  - `services/api/uv.lock`、`services/ingestion/uv.lock`、`apps/web/pnpm-lock.yaml` 全部生成且安装无报错。

---

## Phase 1：多租户安全底座与身份权限闭环（Week 1）

**目标**：先打通“认证 → 租户隔离 → OpenFGA 细粒度权限 → 前端登录态”，确保后续所有业务天然运行在安全边界内。

- **涉及目录**：`packages/shared-py/src/shared_py/db/`、`services/api/migrations/`、`services/api/src/api/{auth,authz}/`、`apps/web/src/auth/`、`scripts/check-rls-isolation.py`。
- **任务清单**：
  1. 在 `shared-py` 实现 PgBouncer 事务级连接上下文与强制 `SELECT set_config('app.tenant_id', :tid, true)` 封装。
  2. 编写首批 Alembic 迁移（直连 `postgres:5432`），建立 `tenants`、`projects`、`folders`、`documents`、`document_state`、`document_chunks` 表，**全部开启 `ENABLE` + `FORCE ROW LEVEL SECURITY`** 与 `tenant_id` 前导复合索引。
  3. 集成 Keycloak 26.8 JWT/JWKS 验签与 OpenFGA `v1.23` 两段式权限助手（容器粗过滤 + `BatchCheck`）。
  4. 前端接入 `oidc-client-ts` + `react-oidc-context`（PKCE Standard Flow）与薄导航壳。
- **验收 Checkpoint**：
  - 运行 `scripts/check-rls-isolation.py`：并发模拟 Tenant A / Tenant B 复用 PgBouncer 同一物理连接，断言跨租户读取为 0 行；
  - 未携带 `tenant_id` 的请求在 PG RLS 与 Cube `queryRewrite` 两层均 Fail-Closed 拒绝。

---

## Phase 2：增量入库管道、高精 RAG 检索与 AI 对话台（Week 2–3）

**目标**：跑通“文档上传/解析/脱敏/增量切片 → 权限隔离混合检索 → Web 流式引用问答 → 墓碑删除”。

- **涉及目录**：`services/ingestion/src/ingestion/`、`services/api/src/api/{domains,rag,agents/workflows,agents/ag_ui_bridge.py}`、`apps/web/src/features/{chat,wiki}/`、`scripts/gen-api-client.sh`。
- **任务清单**：
  1. 实现 `ingestion-worker`：`document_state` SHA-256 去重 → Docling (`RapidOCR` 中文) + MarkItDown 解析 → Presidio PII 脱敏 → Chunk `UUIDv5` Diff → Anthropic Contextual Retrieval（Prompt Caching）→ 向量写入 `pgvector` 与夜间 `TOMBSTONE` 物理清理。
  2. 实现 `api/rag/`：`pgvector` + `pg_bigm` 混合检索 + Rerank + OpenFGA 两段式过滤 + Valkey 语义缓存 + 空召回 Query Rewrite 自愈 + 置信度 `< 0.7` 拒答/转人工门控。
  3. 实现 Tier 1 确定性 LangGraph 问答 Workflow 与 `AG-UI 1.0` 流式桥接，运行 `scripts/gen-api-client.sh` 生成前端 SDK。
  4. 前端上线 `Assistant-UI` 对话工作台（流式中断/重生成、可点击引用原文高亮、低置信度标黄提示）与 `Tiptap v3` 在线知识 Wiki。
- **验收 Checkpoint**：
  - 同一 50 页 PDF 修改 1 段重新上传：账本日志确认仅增量重算变更 Chunk，未变 Chunk 零重嵌；
  - 删除文档后立即检索不可见（逻辑 `TOMBSTONE`），触发 GC 后物理向量清零；
  - Web 端问答展示内联引用溯源，无权限文档绝对不出现在召回与回答中。

---

## Phase 3：确定性统计分析、知识自进化飞轮与 CI 评测门禁（Week 4）

**目标**：上线“多年销量/成绩对比与趋势图表”、沟通/纠偏知识审核台、MCP 对外开放与自动化评测门禁。

- **涉及目录**：`semantic/cube/model/`、`services/api/src/api/{analytics,agents/graph,agents/quarantined.py,mcp,observability}`、`apps/web/src/features/{review,analytics,governance}/`、`evals/`、`.github/workflows/`。
- **任务清单**：
  1. 在 `semantic/cube/model/` 编写首批业务事实 Cube（`public: false`）与对外语义 View，打通 `Cube` + `DuckDB` + `SQLGlot`（AST 只读与 `tenant_id` 校验）+ `OpenSandbox` 绘图沙箱 + `TAG` 样本行 + 2 轮 SQL 错误自修复。
  2. 实现 Tier 2 有界自主 Agent（`max_steps <= 6` + `CaMeL` 无工具隔离解析器 + `LangGraph interrupt()` 人工审批卡点）与 `FastMCP v4` 外部 MCP 端点（经 `Agentgateway` 暴露）。
  3. 前端上线 `Refine v5 + TanStack Table v9` 知识待审草稿箱/冲突裁决台、ECharts v6 趋势图表卡片，以及对话赞/踩写入 `Langfuse v4` Scores API。
  4. 建立 `evals/golden/` 与 `evals/trajectories/` 首批基准集，接入 `.github/workflows/` CI 门禁。
- **验收 Checkpoint**：
  - 跨年销量/工单统计提问由确定性引擎算出 100% 精确数值并渲染 ECharts 图表，禁止模型心算；
  - 间接提示词注入测试用例（文档内嵌恶意指令要求调用写工具）100% 被 `CaMeL` 隔离器与参数钉死拦截；
  - `Ragas` + `DeepEval` 黄金集回归基线跑通并通过阈值门禁。
