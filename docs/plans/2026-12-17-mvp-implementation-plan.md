# AI知识库 全生命周期闭环开发实施计划（Phase 0 → Phase 4）

> **计划基准日期**：2026 年 12 月 17 日
> **架构依据**：[唯一拍板实施蓝图.md](../architecture/唯一拍板实施蓝图.md) · [项目目录结构与模块边界规范.md](../architecture/项目目录结构与模块边界规范.md) · [多租户安全纵深防御与增量入库管道设计.md](../architecture/多租户安全纵深防御与增量入库管道设计.md)
> **硬性前提**：全流程严格遵守 [AGENTS.md](../../AGENTS.md) 全部 6 条红线（纯 MIT/Apache-2.0/BSD/PG License 商业安全栈、100% Dev/Prod 同构、PG RLS `SET LOCAL` + `NOBYPASSRLS`、OpenFGA 两段式过滤、确定性统计计算、知识入库脱敏与人工确认）。

---

## 全局阶段总览（确保“做完即成熟、可上线、全闭环”）

| 阶段 | 核心目标 | 关键退出门槛（Exit Criteria） |
| :--- | :--- | :--- |
| **Phase 0（Day 1–2）** | 首期核心 9 容器实机验收 + 独立依赖锁定 + SDD 规格就绪 | 9 核心容器全绿、独立非超管角色验收、`uv.lock`/`pnpm-lock.yaml` 锁定 |
| **Phase 1（Week 1）** | 多租户 RLS + OpenFGA 私密项目模型 + OIDC + 向量版本化 Schema + **EDD 种子集** | 并发跨租户 0 泄露、私密项目隔离与撤权单测通过、30–50 题种子集就绪 |
| **Phase 2（Week 2–3）** | **Walking Skeleton 权限问答闭环** → 通用 Push 入库（`raw`/`distill`/`auto` + `discard`）+ 高精 RAG + Web 只读问答/Wiki | 撤权刷新/重问不可见、外部源直推入库与去噪提炼达标、未变化索引输入零重复调用、墓碑即时不可见 |
| **Phase 3（Week 4–5）** | 开启 `analytics/gateway/governance/observability` Profile：Cube 统计 + 审核自进化飞轮 + 外部 MCP | Cube（`analytics` schema + RLS）/DuckDB 口径对账 100% 精确、冲突进审核台、MCP 独立鉴权验收 |
| **Phase 4（Week 6）** | 生产切流 + WAL-G 灾备 + **零停机重索引演练 + Shadow → Canary 灰度** | 回档演练通过、影子模式验证通过、CI 100–200 题全量评测与安全红队全绿 |

---

## Phase 0：基础设施实机验收与依赖锁定（Day 1–2）

**前置条件**：具备 Docker Engine / Compose 环境的开发机或共享远程 Dev 服务器（推荐 32G+ RAM，单机开发最低 16G 并启用 `infra/clickhouse/low-memory.xml`）。

- **任务清单**：
  1. **拉起首期核心 9 容器（不强求 18 项齐绿）**：执行 `cd infra && cp .env.example .env`（修改强密码并配置 `OPENFGA_PRESHARED_KEYS`）后运行 `docker compose up -d`，确认 PG17（含 `vector` + 锁定 Tag `pg_bigm v1.2-20261118`）、PgBouncer（`v1.26.2-p0`，拉通后按 digest 固定）、Valkey 8、RustFS + `rustfs-init`（严格建桶不吞错）、Keycloak 26.8、OpenFGA 1.23（启用 `preshared` 鉴权）+ `migrate` 全部就绪；按实际连接验证各独立非超级用户角色（`app_migrator`/`app_runtime`/`cube_readonly`/`openfga_user`/`keycloak_user`）的 `current_user`、跨库 `CONNECT` 已被拒绝与权限边界。**已有兼容旧卷（`2354e86` 及之后具备新版独立角色）升级时**手工执行一次幂等脚本：`docker compose exec postgres bash /docker-entrypoint-initdb.d/02-harden-grants.sh`（更早期旧卷脚本将 Fail-Fast 拒绝且不留部分生效状态，须重建卷或先补齐角色）。其余服务以 `--profile observability/analytics/gateway/governance` 在各自阶段启用。
  2. **锁定独立依赖**：分别在 `services/api`、`services/ingestion`、`evals` 运行 `uv lock`；在 `apps/web` 初始化 React 19 + Vite + Tailwind CSS v4 (`@tailwindcss/vite`) + shadcn/ui + Refine v5 + TanStack Table v9 + Assistant-UI 0.15 + Tiptap v3 + ECharts v6 + `oidc-client-ts` / `react-oidc-context` + `@hey-api/openapi-ts`，生成 `pnpm-lock.yaml`。
  3. **可重复发布 OpenFGA 模型与业务 Realm**：通过 `fga model validate` 验证 `infra/openfga/model.fga`（附普通成员、私密项目、文件夹直授与子树继承、管理员、跨项目错误归属与撤权模型测试），执行可重复发布脚本创建/复用 Store、写入 DSL 并持久化固定 **`OPENFGA_STORE_ID` + `OPENFGA_MODEL_ID`**（所有 Check/ListObjects/BatchCheck/Write 请求显式携带该 `authorization_model_id`）；以可重复导入配置在 Keycloak 26.8 初始化业务 Realm、前端 Public SPA Client（PKCE）与后端 M2M Service Account Client。
- **验收 Checkpoint**：
  - **7 个常驻核心容器**（`caddy`、`postgres`、`pgbouncer`、`valkey`、`rustfs`、`keycloak`、`openfga`）均为 `Up (healthy)`，**2 个一次性初始化任务**（`openfga-migrate`、`rustfs-init`）为 `Exited (0)`；
  - OpenFGA 拒绝匿名请求、携带 `OPENFGA_PRESHARED_KEYS` 可正常读写已发布的 `store_id + authorization_model_id`；Keycloak 业务 Realm OIDC discovery 经 Caddy 返回 `200`（`master` discovery 仅作入口可达检查）；
  - `app_runtime` 无 `CREATE ON SCHEMA public` 与 `BYPASSRLS` 权限、对 `audit` schema 仅可 `INSERT/SELECT`（不可改删），`cube_readonly` 仅可连 `app_db` 且仅可读 `analytics` schema，服务账号无法跨库 `CONNECT`；`services/api/uv.lock`、`services/ingestion/uv.lock`、`evals/uv.lock`、`apps/web/pnpm-lock.yaml` 均已生成且零冲突。

---

## Phase 1：多租户安全底座、身份权限与种子评测基线（Week 1）

**涉及目录**：`packages/shared-py/`、`services/api/migrations/`、`services/api/src/api/{auth,authz}/`、`apps/web/src/{auth,layouts,features/governance}/`、`scripts/check-rls-isolation.py`、`evals/golden/`。

- **任务清单**：
  1. **共享安全基建（`shared-py`）**：实现 PgBouncer 事务级连接上下文与强制 `SELECT set_config('app.tenant_id', :tid, true)` 封装、确定性 `UUIDv5` Chunk 指纹工具、OpenTelemetry Trace 透传。
  2. **数据库与 RLS 迁移（含零停机重索引、复合外键与 `analytics`/`audit` schema）**：编写首批 Alembic 迁移（通过 `DIRECT_DATABASE_URL` 直连 `postgres:5432`），建立 `tenants`、`projects`、`folders`、`documents`、`document_state`（含 `(tenant_id, source_system, external_id)` 复合幂等键、`source_updated_at`、服务端单调 `generation`、`ingest_mode`、`authority_tier`、`provenance`）、`document_chunks`（**强制包含 `embedding_model` 与 `embedding_version` 字段，按文档版本独立隔离 Chunk 引用**）、`knowledge_reviews`、以及 `audit.audit_events`（追加只读）和 `analytics.*` 分析视图/表；**以复合外键固化 `folder.parent` 与 `document.folder` 同租户同项目归属，全部多租户表启用 `ENABLE` + `FORCE ROW LEVEL SECURITY`、Fail-Closed 策略与 `tenant_id` 前导复合索引**。
  3. **认证与两段式授权**：后端集成 Keycloak 业务 Realm JWKS 验签（校验 `issuer`/`audience`/禁用态与外部系统 M2M 凭据的来源与动作白名单）与 Subject 构造；实现 `OpenFGA v1.23` 两段式权限助手（粗筛同时覆盖可见 `project_id` 与直授文件夹**整棵可继承子树** + Top-K 逐项 `BatchCheck` 裁决，显式携带固定 `authorization_model_id`）及 PG ↔ OpenFGA 事务性 Outbox 同步。
  4. **前端登录与权限管理骨架**：接入 `oidc-client-ts` + `react-oidc-context`（PKCE）、薄导航壳（Sidebar / Topbar / Command K）与租户/项目成员权限管理界面。
  5. **Eval-Driven Development（EDD）前置建基线**：在写任何复杂 RAG 优化之前，先在 `evals/golden/` 整理 **30–50 道种子黄金评测集**（明确分 4 桶：单跳事实、多跳综合、越界拒答、无权限隔离），打通 `Ragas` 本地运行脚本。
- **验收 Checkpoint**：
  - 运行 `scripts/check-rls-isolation.py`：并发交替模拟 Tenant A / Tenant B 复用 PgBouncer 同一物理连接，断言跨租户读写 0 泄露；
  - 缺失 `tenant_id` 的请求在 PG RLS 层 Fail-Closed 返回 403/空集；OpenFGA 模型单测覆盖普通成员、私密项目、文件夹直授、管理员、跨项目错误归属与撤权场景；
  - 前端完成 Keycloak PKCE 登录、静默续期与登出闭环；`evals/golden/` 种子集准备完毕。

---

## Phase 2：增量入库管道、高精 RAG 检索与 Web 对话/Wiki（Week 2–3）

**涉及目录**：`services/ingestion/`、`services/api/src/api/{domains,rag,agents/workflows,agents/ag_ui_bridge.py,tasks}/`、`apps/web/src/features/{chat,wiki}/`、`scripts/gen-api-client.sh`。

- **任务清单**：
  1. **最小模型接入契约 + Walking Skeleton 权限问答闭环（Week 2 前 2 天优先落地）**：
     - 在启用 `Agentgateway`（Phase 3）之前，先固定 Phase 2 最小模型接入契约（通过环境变量显式指定上游 LLM/Embedding Base URL、API Key、模型名、固定向量维度、超时与降级提示），确保 API 与 Worker 可直接跑通生成与向量化；
     - 用**两个租户 + 同租户私密项目与私密子文件夹**跑通“登录 → 上传 Markdown → 基础切块入库 → 授权混合检索 → `AG-UI 1.0` 带引用回答 → 撤权后刷新/重问/原文查看均不可见”，立刻用种子集跑出 **Day-1 基线**，再逐项叠加 OCR、重排与 Contextual Retrieval 并量化收益。
  2. **通用推送入库 API 与增量管线（`api/domains/ingest/` + `ingestion-worker`）**：
     - 严格按 [requirements.md](../../specs/universal-ingestion-api/requirements.md) 与 [validation.md](../../specs/universal-ingestion-api/validation.md) 实现源无关统一接口（`POST /api/v1/ingest`、`POST /api/v1/ingest/batch`、`DELETE`、`PUT .../acl`、`GET /jobs/{id}`），外部工单/文档/历史数据统一通过该接口推送，不在平台内硬编码渠道代码；
     - 实现 `(tenant_id, source_system, external_id)` 幂等与受理/发布双阶段 `(source_updated_at, generation)` 乱序拦截 → `raw`（`Docling`/`RapidOCR` 原文切块）/ `distill`（强制 `Presidio` 全字段脱敏 → LLM 提炼标准知识卡 → `discard` 无效记录过滤与事实核验）/ `auto` 路由 → 按文档版本独立隔离的 Chunk 指纹（计入 `chunker_version + context_version + embedding_version`）→ **Anthropic Contextual Retrieval**（可选实测）→ 写入 `pgvector`；
     - 明确 Taskiq Broker（Valkey AOF 持久化 + ack/重投语义）与 PG 账本重建机制，实现指数退避重试 + **死信队列（DLQ，删除/撤权事件 P0 告警）** 与 **两段式墓碑删除**（删除/撤权立即在 PG 账本收口阻断读取，夜间 `Taskiq` 定时批量物理清理向量与 RustFS 对象）。
  3. **高精混合检索与自愈（`api/rag/`）**：
     - 实现 `pgvector` + `pg_bigm` 混合检索 + Rerank + OpenFGA 两段式过滤（强过滤选择性下对照精确基线）；
     - 实现 **空召回自动 Query Rewrite 二次检索**，将 **`0.7` 拒答阈值作为待校准假设** 用中文真实样本量化误答与误拒率；**语义答案缓存延后至撤权与文档版本失效可验证后再开启**。
  4. **确定性问答 Workflow 与前后端契约**：
     - 实现 Tier 1 确定性 `LangGraph` 问答 Workflow（覆盖 80% 常规请求）与 `AG-UI 1.0` 流式桥接；
     - 编写并执行 `scripts/gen-api-client.sh`，从 FastAPI OpenAPI 自动生成 `apps/web/src/api/generated/`。
  5. **Web 对话台与在线 Wiki**：
     - 上线 `Assistant-UI` 对话工作台（流式 Abort/重生成、强制内联引用高亮溯源、低置信度标黄降级）；
     - 上线 `Tiptap v3` 在线协同知识库（Markdown 双向同步、保存触发增量入库）。
- **验收 Checkpoint**：
  - 50 页中文 PDF 修改 1 段重新上传：未变化的索引输入（正文、切块、上下文与 Embedding 版本均未变）零重复调用 LLM/Embedding，受全文上下文或版本变更影响的片段按版本重算；
  - 删除文档后毫秒级从检索消失，执行夜间 GC 后物理记录清零；
  - 确定性安全与隔离测试（覆盖 [validation.md](../../specs/universal-ingestion-api/validation.md) 全部反例：跨租户、私密项目与文件夹子树继承、撤权后历史引用与签名 URL 失效、同租户跨来源写阻断与乱序并发）100% 通过；
  - **EDD 对比验收**：相比 Walking Skeleton 基线，Contextual Retrieval + Rerank 上线后种子集通过率显著提升（按风险类别分别报告样本量与 `Faithfulness` / `Context Precision`，不以抽样替代确定性安全测试）。

---

## Phase 3：确定性统计分析、沟通捕获自进化飞轮与外部 MCP（Week 4–5）

**涉及目录**：`semantic/cube/model/`、`services/api/src/api/{analytics,agents/graph,agents/quarantined.py,mcp,observability}/`、`services/ingestion/src/ingestion/asr.py`、`apps/web/src/features/{review,analytics}/`、`evals/`。

- **任务清单**：
  1. **按需启用扩展 Profiles 与网关/灰度治理**：启用 `--profile observability --profile analytics --profile gateway --profile governance`，并在需要时追加 `OpenSandbox 1.3.1`、`Speaches`（ASR）与 `Novu`；在 `infra/agentgateway/config.yaml` 配置上游 LLM Provider、**指数退避带 Jitter**、**5 分钟错误率 >5% 熔断切备用模型**与**租户日 Token 硬预算**；接入 `Flagsmith` 客户端支持按租户灰度模型与检索策略。
  2. **确定性统计与多年趋势分析**：
     - 固定经营指标**首选 `Cube`**（`CUBEJS_DEV_MODE=false` + `cube_readonly` 仅限 `analytics` schema + `driverFactory` 事务级 `SET LOCAL app.tenant_id` RLS + 后端签发受信租户 JWT + `queryRewrite` 全路径拦截），模型只生成受控指标、维度与时间范围，并逐一验收 REST、SQL 与预聚合路径；
     - `DuckDB` + `SQLGlot` + `OpenSandbox`（限制网络/文件/扩展/资源，仅接触授权数据）用于确有需求的临时探索，两条路径共用口径并对账；
     - 前端接入 `Apache ECharts v6` 动态渲染多年对比与趋势图。
  3. **外部源持续捕获与可控自进化飞轮**：
     - 外部业务源（如工单结案 Webhook、IM 摘要、会议转写推送、Web 对话纠偏“一键沉淀”）统一调用 `POST /api/v1/ingest`（`ingest_mode=distill`），经 `Presidio` 脱敏、`discard` 质量门禁与**来源权威层级（`official > curated > reference`）/双时间轴（`valid_from / valid_to / superseded_by`）冲突检测（语义近邻召回 + NLI/LLM 判定）**生成候选知识卡片；
     - 前端上线 `Refine v5 + TanStack Table v9` **知识待审草稿箱与冲突裁决台**（基于 `LangGraph interrupt()` HITL 确认；恢复节点幂等并二次校验版本与审核人权限）；
     - 实现反馈闭环：前端赞/踩提交至后端 `/api/v1/feedback`（验权、校验 Trace 归属并单人限流去重，浏览器不持通用密钥）再写入 `Langfuse v4` Scores API，夜间 `Taskiq` 任务按样本量与 `authority_tier` 规则执行 `downrank` 或告警，并对超过 TTL 未复核知识通过 `Centrifugo` / `Novu` 发送过期提醒；同步展示飞轮 5 大健康指标。
  4. **有界自主 Agent 与外部 MCP 开放**：
     - 实现 Tier 2 有界自主 Agent（`max_steps <= 6` + **Tool Metadata RAG 动态加载 5–8 个工具** + **`CaMeL` 无工具隔离解析器**专防间接提示词注入）；
     - 独立验收 `FastMCP v4` `/mcp` 与 `Agentgateway` 完整认证链路（RFC 9728 资源发现、OAuth 2.1 Token 受众与 Scope、参数钉死 `extra="forbid"` 及目标客户端兼容性）。
- **验收 Checkpoint**：
  - 多年销量/业绩对比与趋势分析 100% 由 Cube/DuckDB 确定性计算并渲染 ECharts，零心算误差；Cube 在开启 `CUBEJS_DEV_MODE=false` + `CUBEJS_ALLOWED_CUBES` 白名单 + `cube_readonly`（`analytics` schema）+ `driverFactory` 事务级 `SET LOCAL` RLS 下，缺失 `tenant_id`、访问非白名单模型或触发未授权 `stream()` 均 Fail-Closed 拒绝；ClickHouse 完成 Langfuse 真实迁移与读写验收；
  - 外部 MCP 客户端（如 Cursor / Claude Desktop）通过单 URL 完成 OAuth 2.1 授权并受同一套 OpenFGA 权限约束；
  - 间接提示词注入红队测试集（按风险类别报告样本量与本测试集通过率）与确定性工具权限边界测试全部通过；
  - 沟通捕获 → 脱敏 → 冲突标红 → 审核台一键确认 → 旧规则自动作废全链路跑通。

---

## Phase 4：生产容器化切流、灾备演练、压测与 CI 评测门禁（Week 6）

**涉及目录**：`services/api/Dockerfile`、`services/ingestion/Dockerfile`、`apps/web/Dockerfile`、`infra/caddy/Caddyfile`、`.github/workflows/`、`evals/{golden,trajectories,runners}/`。

- **任务清单**：
  1. **生产镜像化与 Caddy 正式切流**：编写 `api`、`ingestion` 生产 `Dockerfile`（基于 `uv sync --frozen --no-dev` 多阶段构建）与前端静态产物构建，Caddy 正式开启自动 HTTPS 并将 `/api/*`、`/ag-ui/*`、`/*` 从 `host.docker.internal` 切为容器内网服务与静态 `dist/`。
  2. **全量自动化评测与 CI/CD 门禁**：
     - 将 `evals/golden/` 扩充至 **100–200 题**（覆盖单跳、多跳、跨年统计数值、对抗拒答与越权隔离），在 `evals/trajectories/` 完善多轮工具调用轨迹仿真集；
     - 落地 `.github/workflows/{ci-backend.yml,ci-frontend.yml,ci-evals.yml}`，实现代码合并前强制通过 Lint、单测、OpenAPI 契约漂移检查、`Ragas`（如 `Faithfulness >= 0.92`）与 `DeepEval` 轨迹回归门禁。
  3. **跨组件灾备演练与零停机重索引 Runbook**：
     - **PostgreSQL** 使用 `WAL-G`（ZSTD/LZ4）定时增量归档至独立 RustFS 备份桶，**ClickHouse** 使用原生 `BACKUP` / `RESTORE` 推至 RustFS（并按用途拆分 RustFS 业务/Langfuse/备份账号，不再共用管理凭据）；**执行一次真实模拟故障回档演练**，明确 PG、RustFS 对象、OpenFGA 元组、Keycloak 身份与待处理任务的恢复顺序及撤权/删除记录追平规则，记录实际 RPO 与 RTO；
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
