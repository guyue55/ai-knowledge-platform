# AI知识库 全生命周期闭环开发实施计划（Phase 0 → Phase 4）

> **计划基准日期**：2026 年 12 月 17 日
> **架构依据**：[唯一拍板实施蓝图.md](../architecture/唯一拍板实施蓝图.md) · [项目目录结构与模块边界规范.md](../architecture/项目目录结构与模块边界规范.md) · [多租户安全纵深防御与增量入库管道设计.md](../architecture/多租户安全纵深防御与增量入库管道设计.md)
> **硬性前提**：全流程严格遵守 [AGENTS.md](../../AGENTS.md) 全部 6 条红线（纯 MIT/Apache-2.0/BSD/PG License 商业安全栈、100% Dev/Prod 同构、PG RLS `SET LOCAL` + `NOBYPASSRLS`、OpenFGA 两段式过滤、确定性统计计算、知识入库脱敏与人工确认）。

---

## 全局阶段总览（确保“做完即成熟、可上线、全闭环”）

| 阶段 | 核心目标 | 关键退出门槛（Exit Criteria） |
| :--- | :--- | :--- |
| **Phase 0（Day 1–2）** | 基础设施实机验收 + 独立依赖锁定 + SDD 规格就绪 | 18 服务全绿、`uv.lock`/`pnpm-lock.yaml` 锁定、`model.fga` 校验通过 |
| **Phase 1（Week 1）** | 多租户 RLS + OpenFGA + OIDC + 向量版本化 Schema + **EDD 种子集** | 并发跨租户 0 泄露、PKCE 与 Cube Fail-Closed 生效、30–50 题种子黄金集就绪 |
| **Phase 2（Week 2–3）** | **Walking Skeleton 垂直贯通** → 增量入库 + 高精 RAG + Web 对话/Wiki | 局部改稿零重嵌、墓碑即时不可见、**种子集 Faithfulness ≥ 0.90** 达标 |
| **Phase 3（Week 4–5）** | Cube/DuckDB 统计分析 + 沟通流捕获 + 知识自进化飞轮 + MCP | 跨年统计 100% 精确、IM/会议转写进审核台、高踩自动降权、MCP 外部直连 |
| **Phase 4（Week 6）** | 生产切流 + WAL-G 灾备 + **零停机重索引演练 + Shadow → Canary 灰度** | 回档演练通过、影子模式验证通过、CI 100–200 题全量评测与安全红队全绿 |

---

## Phase 0：基础设施实机验收与依赖锁定（Day 1–2）

**前置条件**：具备 Docker Engine / Compose 环境的开发机或共享远程 Dev 服务器（推荐 32G+ RAM，单机开发最低 16G 并启用 `infra/clickhouse/low-memory.xml`）。

- **任务清单**：
  1. **拉起 18 服务核心底座**：执行 `cd infra && cp .env.example .env`（修改强密码与密钥）后运行 `docker compose up -d`，确认 PG17（含 `vector` + `pg_bigm`）、PgBouncer（`AUTH_QUERY`）、Valkey、RustFS + `rustfs-init`（自动建 `langfuse` / `documents` 桶）、ClickHouse 25.12、Keycloak 26.8、OpenFGA 1.23 + `migrate`、Agentgateway 1.8.1、Cube 1.8.35、Langfuse 4.72 (Web + Worker)、Centrifugo v6、Flagsmith 2.295、Presidio (Analyzer + Anonymizer) 全部健康就绪。
  2. **锁定独立依赖**：分别在 `services/api`、`services/ingestion`、`evals` 运行 `uv lock`；在 `apps/web` 初始化 React 19 + Vite + Tailwind CSS v4 (`@tailwindcss/vite`) + shadcn/ui + Refine v5 + TanStack Table v9 + Assistant-UI 0.15 + Tiptap v3 + ECharts v6 + `oidc-client-ts` / `react-oidc-context` + `@hey-api/openapi-ts`，生成 `pnpm-lock.yaml`。
  3. **初始化权限模型与认证 Realm**：通过 `fga model validate` 验证并写入 `infra/openfga/model.fga`；在 Keycloak 26.8 创建初始 Realm 与前端 Public SPA Client（Standard Flow + PKCE，关闭 Client authentication，配置精确 Redirect URI 与 Web Origins）。
- **验收 Checkpoint**：
  - 所有 18 个容器状态均为 `Up (healthy)` 或 `Exited (0)`（迁移/建桶容器），`curl http://localhost/auth/health/ready` 返回 `200`；
  - `services/api/uv.lock`、`services/ingestion/uv.lock`、`evals/uv.lock`、`apps/web/pnpm-lock.yaml` 均已生成且零解析冲突。

---

## Phase 1：多租户安全底座、身份权限与网关治理（Week 1）

**涉及目录**：`packages/shared-py/`、`services/api/migrations/`、`services/api/src/api/{auth,authz}/`、`infra/agentgateway/config.yaml`、`apps/web/src/{auth,layouts,features/governance}/`、`scripts/check-rls-isolation.py`。

- **任务清单**：
  1. **共享安全基建（`shared-py`）**：实现 PgBouncer 事务级连接上下文与强制 `SELECT set_config('app.tenant_id', :tid, true)` 封装、确定性 `UUIDv5` Chunk 指纹工具、OpenTelemetry Trace 透传。
  2. **数据库与 RLS 迁移（含零停机重索引预设计）**：编写首批 Alembic 迁移（通过 `DIRECT_DATABASE_URL` 直连 `postgres:5432`），建立 `tenants`、`projects`、`folders`、`documents`、`document_state`、`document_chunks`（**强制包含 `embedding_model` 与 `embedding_version` 字段，禁止混用不同模型向量空间**）、`knowledge_reviews`、`audit_events` 表，**全部启用 `ENABLE` + `FORCE ROW LEVEL SECURITY`、Fail-Closed 策略与 `tenant_id` 前导复合索引**。
  3. **认证与两段式授权**：后端集成 Keycloak JWKS 验签与 Subject 构造；实现 `OpenFGA v1.23` 两段式权限助手（容器层级粗过滤 + Top-K `BatchCheck`）。
  4. **网关韧性与灰度接入**：在 `infra/agentgateway/config.yaml` 配置上游 LLM Provider、**指数退避带 Jitter**、**5 分钟错误率 >5% 熔断切备用模型** 与 **租户日 Token 硬预算**；接入 `Flagsmith` 客户端支持按租户灰度模型与检索策略。
  5. **前端登录与权限管理骨架**：接入 `oidc-client-ts` + `react-oidc-context`（PKCE）、薄导航壳（Sidebar / Topbar / Command K）与租户/项目成员权限管理界面。
  6. **Eval-Driven Development（EDD）前置建基线**：在写任何复杂 RAG 优化之前，先在 `evals/golden/` 整理 **30–50 道种子黄金评测集**（明确分 4 桶：单跳事实、多跳综合、越界拒答、无权限隔离），打通 `Ragas` 本地运行脚本。
- **验收 Checkpoint**：
  - 运行 `scripts/check-rls-isolation.py`：并发交替模拟 Tenant A / Tenant B 复用 PgBouncer 同一物理连接，断言跨租户读写 0 泄露；
  - 缺失 `tenant_id` 的请求在 PG RLS 与 Cube `queryRewrite` 两层均返回 403/空集（Fail-Closed）；
  - 前端完成 Keycloak PKCE 登录、静默续期与登出闭环；`evals/golden/` 种子集准备完毕。

---

## Phase 2：增量入库管道、高精 RAG 检索与 Web 对话/Wiki（Week 2–3）

**涉及目录**：`services/ingestion/`、`services/api/src/api/{domains,rag,agents/workflows,agents/ag_ui_bridge.py,tasks}/`、`apps/web/src/features/{chat,wiki}/`、`scripts/gen-api-client.sh`。

- **任务清单**：
  1. **Walking Skeleton 垂直贯通（Week 2 前 2 天优先落地）**：先打通最薄端到端链路（前端上传 1 篇 Markdown → 基础切块入库 → 混合检索 → `AG-UI 1.0` 流式返回引用），立刻用 Phase 1 种子集跑出 **Day-1 检索精度与忠实度基线**，再逐项叠加后续增强特性并对比指标变化。
  2. **增量入库与冷启动导入（`ingestion-worker`）**：
     - 实现 `document_state` SHA-256 去重 → `Docling` (`RapidOCR` 中文) / `MarkItDown` 解析 → `Presidio` 入库前 PII 脱敏 → Chunk `UUIDv5` Diff → **Anthropic Contextual Retrieval**（异步 + Prompt Caching，短文本跳过）→ 写入 `pgvector`；
     - 实现 **历史存量文档批量导入脚本** 与 **两段式墓碑删除**（删除/归档立即置 `TOMBSTONE` 屏蔽检索，夜间 `Taskiq` 定时批量物理清理向量与 RustFS 对象）。
  3. **高精混合检索与自愈（`api/rag/`）**：
     - 实现 `pgvector` + `pg_bigm` 混合检索 + Rerank + OpenFGA 两段式过滤；
     - 接入 `Valkey` 语义缓存、**空召回自动 Query Rewrite 二次检索**、以及 **置信度 `< 0.7` 显式拒答 + 转人工工单入口**。
  4. **确定性问答 Workflow 与前后端契约**：
     - 实现 Tier 1 确定性 `LangGraph` 问答 Workflow（覆盖 80% 常规请求）与 `AG-UI 1.0` 流式桥接；
     - 编写并执行 `scripts/gen-api-client.sh`，从 FastAPI OpenAPI 自动生成 `apps/web/src/api/generated/`。
  5. **Web 对话台与在线 Wiki**：
     - 上线 `Assistant-UI` 对话工作台（流式 Abort/重生成、强制内联引用高亮溯源、低置信度标黄降级）；
     - 上线 `Tiptap v3` 在线协同知识库（Markdown 双向同步、保存触发增量入库）。
- **验收 Checkpoint**：
  - 50 页中文 PDF 修改 1 段重新上传：仅重算变更 Chunk，未变片段零重复调用 LLM/Embedding；
  - 删除文档后毫秒级从检索消失，执行夜间 GC 后物理记录清零；
  - 无权限文档在混合检索与问答中 0 泄露，有权限回答均带可点击原文溯源；
  - **EDD 对比验收**：相比 Walking Skeleton 基线，Contextual Retrieval + Rerank 上线后种子集 `Faithfulness >= 0.90` 且 `Context Precision` 显著提升。

---

## Phase 3：确定性统计分析、沟通捕获自进化飞轮与外部 MCP（Week 4–5）

**涉及目录**：`semantic/cube/model/`、`services/api/src/api/{analytics,agents/graph,agents/quarantined.py,mcp,observability}/`、`services/ingestion/src/ingestion/asr.py`、`apps/web/src/features/{review,analytics}/`、`evals/`。

- **任务清单**：
  1. **扩展服务按需挂载**：在 `infra/docker-compose.yml` 通过 Compose Profile 按需引入 `OpenSandbox 1.3.1`（隔离代码/绘图沙箱）、`Speaches`（会议音视频 ASR 转写）与 `Novu`（多渠道过期/审批通知）。
  2. **确定性统计与多年趋势分析**：
     - 在 `semantic/cube/model/` 编写业务事实 Cube（`public: false`）与权威语义 View；
     - 实现 `Cube` + `DuckDB` + **`SQLGlot` AST 强校验（只读 + 强制 `tenant_id`）** + **Meta-RAG 选表** + **TAG（脱敏样本行/枚举值）** + **执行错误自动回传修复（上限 2 轮）** + `OpenSandbox` 绘图；
     - 前端接入 `Apache ECharts v6` 在对话与看板中动态渲染多年对比与趋势图。
  3. **沟通流捕获与可控自进化飞轮**：
     - 接入 IM 群聊 Webhook/定时摘要、`Speaches` 会议录音转写、以及 Web 对话纠偏“一键沉淀”，经 `Presidio` 脱敏与**来源权威层级/双时间轴（`valid_from / valid_to / superseded_by`）冲突检测**生成候选知识卡片；
     - 前端上线 `Refine v5 + TanStack Table v9` **知识待审草稿箱与冲突裁决台**（基于 `LangGraph interrupt()` HITL 确认）；
     - 实现反馈闭环：前端赞/踩写入 `Langfuse v4` Scores API，夜间 `Taskiq` 任务自动统计高踩率条目执行 `downrank`，并对超过 TTL 未复核知识通过 `Centrifugo` / `Novu` 发送过期提醒；同步展示飞轮 5 大健康指标（检索精度、过期率、冲突率、纠偏耗时、采纳率）。
  4. **有界自主 Agent 与外部 MCP 开放**：
     - 实现 Tier 2 有界自主 Agent（`max_steps <= 6` + **Tool Metadata RAG 动态加载 5–8 个工具** + **`CaMeL` 无工具隔离解析器**专防间接提示词注入）；
     - 暴露 `FastMCP v4` `/mcp` 端点经 `Agentgateway` 统一鉴权与参数钉死（`extra="forbid"`，Token 覆写 `tenant_id`/`user_id`）。
- **验收 Checkpoint**：
  - 多年销量/业绩对比与趋势分析 100% 由 Cube/DuckDB 确定性计算并渲染 ECharts，零心算误差；
  - 外部 MCP 客户端（如 Cursor / Claude Desktop）通过单 URL 完成 OAuth 2.1 授权并受同一套 OpenFGA 权限约束；
  - 间接提示词注入红队样题（文档内嵌恶意指令诱导写工具）拦截率 100%；
  - 沟通捕获 → 脱敏 → 冲突标红 → 审核台一键确认 → 旧规则自动作废全链路跑通。

---

## Phase 4：生产容器化切流、灾备演练、压测与 CI 评测门禁（Week 6）

**涉及目录**：`services/api/Dockerfile`、`services/ingestion/Dockerfile`、`apps/web/Dockerfile`、`infra/caddy/Caddyfile`、`.github/workflows/`、`evals/{golden,trajectories,runners}/`。

- **任务清单**：
  1. **生产镜像化与 Caddy 正式切流**：编写 `api`、`ingestion` 生产 `Dockerfile`（基于 `uv sync --frozen --no-dev` 多阶段构建）与前端静态产物构建，Caddy 正式开启自动 HTTPS 并将 `/api/*`、`/ag-ui/*`、`/*` 从 `host.docker.internal` 切为容器内网服务与静态 `dist/`。
  2. **全量自动化评测与 CI/CD 门禁**：
     - 将 `evals/golden/` 扩充至 **100–200 题**（覆盖单跳、多跳、跨年统计数值、对抗拒答与越权隔离），在 `evals/trajectories/` 完善多轮工具调用轨迹仿真集；
     - 落地 `.github/workflows/{ci-backend.yml,ci-frontend.yml,ci-evals.yml}`，实现代码合并前强制通过 Lint、单测、OpenAPI 契约漂移检查、`Ragas`（如 `Faithfulness >= 0.92`）与 `DeepEval` 轨迹回归门禁。
  3. **灾备演练（WAL-G）与零停机重索引 Runbook**：
     - 配置 `WAL-G`（ZSTD/LZ4，避开 GPL 的 LZO）定时增量备份 PostgreSQL 与 ClickHouse 至 RustFS/异地对象存储，**执行一次真实模拟故障回档演练**，记录实际 RPO 与 RTO；
     - 固化并演练 **Embedding 模型零停机迁移流程（Expand-and-Contract）**：`ADD COLUMN` + `CREATE INDEX CONCURRENTLY` → 双写与后台异步回填 → 影子集召回对比 → 原子切流 → 观察 48–72h 后清理旧列。
  4. **Shadow Mode → Canary 渐进式灰度上线与压测**：
     - **Shadow Mode（影子模式）**：通过 `Flagsmith` 开启镜像流量，将真实检索/工单问题异步送入 AI 管道并在 `Langfuse v4` 对比人工答案与延迟/成本波动（不向用户展示）；
     - **Canary（种子团队灰度）**：指标达标后通过 `Flagsmith` 先对 1 个种子业务部门（20–50 人）开放，开启赞/踩反馈与在线抽样评测，稳定后再全量放量；
     - **压力与故障韧性验收**：模拟多租户并发检查 PgBouncer `SHOW POOLS` 无 `cl_waiting` 积压、Valkey 语义缓存命中生效、Agentgateway 故障注入触发 >5% 熔断自动切备用模型，复核 `Centrifugo` 断线重连。
- **验收 Checkpoint（正式上线 Go-Live 标准）**：
  - 全部 3 条 CI 流水线（后端、前端+契约、AI 100+ 题全量 Evals 门禁）全绿；
  - `WAL-G` 真实恢复演练与 Embedding 零停机切换演练全部通过；
  - Shadow Mode 与 Canary 种子用户阶段延迟、成本与满意度达标，故障注入（429/500 退避熔断、租户 Token 预算限流）验证通过；
  - 零遗留 `:latest` 镜像、零 AGPL/ELv2 违规依赖、零高危 CVE 低于安全基线版本。
