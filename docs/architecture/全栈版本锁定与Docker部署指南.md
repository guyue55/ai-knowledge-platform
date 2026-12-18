# 全栈版本锁定与 Docker 镜像部署指南

> **核查基准时间**：2026 年 12 月
> **适用范围**：本仓库项目立项初始化、Docker Compose 本地/单机部署及生产同构部署。
> **核心原则**：严禁在生产环境使用浮动 `:latest` 标签；所有核心组件均已核实官方 Registry 地址、安全基线版本与部署踩坑点。

---

## 一、 容器化基础设施镜像总表（2026-12 核验版）

| 模块 | 组件 | 官方镜像与推荐 Tag | 默认端口 | 关键部署与避坑注意 |
| :--- | :--- | :--- | :--- | :--- |
| **业务/向量库** | **PostgreSQL + pgvector** | `pgvector/pgvector:0.8.7-pg17` 或 `0.8.7-pg18` | `5432` | ⚠️ **PG18+ 容器卷挂载路径已改为 `/var/lib/postgresql`**（不再是 `/var/lib/postgresql/data`）；中文全文检索需在自定义 Dockerfile 中编译安装 `pg_bigm` / `zhparser` |
| **大规模向量库（按需）** | **Qdrant** | `qdrant/qdrant:v1.20.3`（无特权：`v1.20.2-unprivileged`） | `6333` (HTTP) / `6334` (gRPC) | **不在默认 Compose 内**；先用 `pgvector` 合并省容器，仅当性能评审点触发瓶颈时再拆出 |
| **缓存/消息队列** | **Valkey**（替代 Redis） | `valkey/valkey:8.0`（Phase 3+ 语义缓存切 `valkey-bundle`） | `6379` | BSD-3-Clause 完全开源，与 Redis 协议 100% 兼容，供 Taskiq、Centrifugo、Langfuse 共用 |
| **OLAP/审计日志** | **ClickHouse** | `clickhouse/clickhouse-server:25.12` | `8123` (HTTP) / `9000` (Native) | 供 **Langfuse v4** 观测与业务审计流水**共用**（开发机配 `low-memory.xml` 限 3.5G；生产最低预留 8 GiB RAM） |
| **对象存储 (S3)** | **RustFS** | `rustfs/rustfs:1.0.1` | `9000` (S3) / `9001` (Console) | Apache-2.0；需设 `RUSTFS_ACCESS_KEY` / `RUSTFS_SECRET_KEY` / `RUSTFS_CONSOLE_ENABLE=true`；S3 Tables 等 Preview 特性暂勿用于生产核心 |
| **实时推送** | **Centrifugo** | `centrifugo/centrifugo:v6.9.7` | `8000` | ⚠️ 官方组织为 `centrifugo/centrifugo`（非 `centrifugal`）；v6 环境变量名已迁移为 `CENTRIFUGO_CLIENT_TOKEN_HMAC_SECRET_KEY`、`CENTRIFUGO_HTTP_API_KEY`、`CENTRIFUGO_ENGINE_TYPE`、`CENTRIFUGO_ENGINE_REDIS_ADDRESS` |
| **身份认证 (IdP)** | **Keycloak** | `quay.io/keycloak/keycloak:26.8` | `8080` | **安全基线必须 `>= 26.7.2`**（修复 CVSS 9.1 密码重置接管漏洞）；本地 `start`，生产使用 `start --optimized` 配合 PG |
| **细粒度权限** | **OpenFGA** | `openfga/openfga:v1.23.0` | `8080` (HTTP) / `8081` (gRPC) | 接同一套 PostgreSQL 持久化；RAG 务必走“容器粗过滤 + `BatchCheck`” |
| **AI & MCP 网关** | **Agentgateway** | `cr.agentgateway.dev/agentgateway:v1.8.1` | `3000` | 承担 LLM 模型路由与 MCP/A2A 网关，**替代独立 LiteLLM Proxy** 减少 CVE 暴露面 |
| **长时工作流（按需）** | **Temporal** | `temporalio/auto-setup:1.32`（生产拆 `server` + `ui`） | `7233` (gRPC) / `8233` (Web UI) | **不在默认 Compose 内**；默认统一用 `Taskiq 1.2`，仅在出现跨数天分布式事务补偿时引入 |
| **灰度开关** | **Flagsmith** | `flagsmith/flagsmith:<v2.295+>` | `8000` | BSD-3-Clause；单容器内置 API + 管理台（生产可连 Postgres） |
| **AI 可观测 (v4)** | **Langfuse** | `docker.io/langfuse/langfuse:4.72.0`<br>`docker.io/langfuse/langfuse-worker:4.72.0` | `3000` | Web 与 Worker **必须共享一致的 `SALT`、`ENCRYPTION_KEY` 与 RustFS 凭据**；商用分发须仅使用 MIT 开源核心（避开 `ee/` 商业许可特性） |
| **PII 脱敏** | **Presidio** | `ghcr.io/data-privacy-stack/presidio-analyzer:2.2.366`<br>`ghcr.io/data-privacy-stack/presidio-anonymizer:2.2.366` | 容器内 `3000`（建议映射 `5001`/`5002`） | 中文脱敏需配置中文 NLP 模型或自定义正则/识别器 |
| **代码执行沙箱** | **OpenSandbox** | `docker.io/opensandbox/<component>:1.3.1` 或 `ghcr.io/opensandbox-group/opensandbox/<component>:1.3.1` | 按调度配置 | 支持 Docker Compose（单机）与 Kubernetes Helm Chart（`BatchSandbox`）；生产高并发可配 `gVisor` RuntimeClass |

---

## 二、 应用层核心 SDK 版本锁定参考（Python & Node/React）

### 1. Python 后端核心（建议 Python `3.11` / `3.12`，`uv` 锁定依赖）
- **Web 框架**：`fastapi[standard] >= 0.136.1`
- **Agent 编排**：`langgraph >= 1.2.15`（可选开发工具 `langgraph-cli >= 0.4.45`）
- **MCP 协议**：`fastmcp >= 4.2.9`、`mcp >= 2.3.x`（⚠️ **强制要求 `pydantic >= 2.12` 与 `opentelemetry-api`**，且模型字段均为 `snake_case`）
- **文档解析**：`docling >= 2.140.0`（配 `rapidocr` 中文 OCR）、`markitdown`
- **数据分析与安全**：`duckdb >= 2.0.1`、`sqlglot >= 30.39.0`（语义层由独立 `cubejs/cube:v1.8.35` 容器承载，主后端不引入 `dbt-metricflow`）
- **异步队列与评测**：`taskiq >= 0.12.0`（`0.13.x`）+ `taskiq-redis >= 1.2.x`、`ragas >= 0.4.3`、`deepeval >= 4.3.7`、`langfuse >= 5.3.0`

### 2. 前端 Web 核心（Node `22 LTS` / `pnpm`）
- **管理后台与框架**：`Refine`（MIT）
- **AI 对话与流式协议**：`@assistant-ui/react >= 0.15.40`、`@assistant-ui/react-ag-ui` / `@assistant-ui/react-langgraph`、`AG-UI 1.0`
- **协同富文本编辑器**：`@tiptap/core` & `@tiptap/react >= 3.35.2`
- **统计与关系图表**：`echarts >= 6.1.0`
- **轻量认证（若不用独立 Keycloak）**：`better-auth >= 1.6.5`（推荐 `1.7.x`）

---

## 三、 环境一致性原则（Dev/Prod Parity：绝不本地与生产用不同组件）

> **重要纠正**：严禁“本地用 `Better Auth / Taskiq / pgvector`，生产换成 `Keycloak / Temporal / Qdrant`”。不同引擎的认证协议、事务模型、过滤语义完全不同，切环境必然导致功能与安全行为不一致。
> 正确做法是 **“全环境同一套组件与同一套镜像”**，仅在**副本数、内存配额（如 ClickHouse `low-memory.xml`）**或**共享远程 Dev 基础设施**上做缩放。

### 1. 立项即锁定“唯一选型”（全环境统一，不留双套代码）
- **认证（二选一，全环境一致）**：需对接企业多 IdP / SAML / 联邦登录 → 全环境统一 **`Keycloak 26.8`**；轻量纯自建 SaaS → 全环境统一 **`Better Auth >= 1.6.5`**。
- **向量检索（二选一，全环境一致）**：1000 万向量以内 → 全环境统一 **`PostgreSQL + pgvector 0.8.7`**（`halfvec` 省半内存，ACID 零双写，Dev/Prod 一致性最高）；千万级以上 → 立项起全环境统一 **`Qdrant v1.20.3`**（Rust 单容器本地仅占几十 MB，生产开 `int8` 量化省 4 倍内存）。
- **异步工作流（二选一，全环境一致）**：常规文档解析与异步记忆整理 → 全环境统一 **`Taskiq 1.2`**（基于 Valkey，零额外服务端）；强分布式跨天事务补偿 → 全环境统一 **`Temporal 1.32`**。
- **沙箱执行**：全环境统一 **`OpenSandbox + gVisor`**（或均用受限容器运行时），避免本地 `runc` 跑通但生产 `gVisor` syscall 报错。

### 2. 如何既保持 100% 同构，又不把本地开发机内存撑爆？
1. **方式 A（最推荐）：共享远程 Dev 基础设施 + 本地跑应用代码**
   将整套底座（PG + Valkey + ClickHouse + RustFS + Keycloak + OpenFGA + Agentgateway + Langfuse + OpenSandbox）以**与生产完全一致的镜像与配置**部署在 1 台 32G–64G 的开发测试机上，本地笔记本只跑前后端源码联调，零内存压力且环境 100% 一致。
2. **方式 B：单机全套 `docker-compose.yml` + 低内存配置文件**
   全套使用与生产完全相同的镜像，仅通过配置文件限制内存上限，例如为 **ClickHouse (`>= 25.12`)** 挂载 `low-memory.xml`（`max_server_memory_usage` 设为 `3GB`、关闭冗余系统日志、设置 `ulimits.nofile: 262144`、`deploy.resources.limits.memory: 3.5G`），即可在普通开发机上跑通包括 **Langfuse v4** 在内的完整闭环。

### 3. 生产共享底座拓扑（1 套复用，不重复部署）
- `PostgreSQL (pgvector + pg_bigm)`：业务库 + `OpenFGA` + `Keycloak` + `Temporal`（若选）+ `Langfuse` 元数据（按 Schema/Database 逻辑隔离）；
- `Valkey`：业务缓存 + `Taskiq` + `Centrifugo` + `Langfuse` 队列；
- `ClickHouse LTS`：业务审计事件 + `Langfuse` Traces/Scores；
- `RustFS`：企业文档/Parquet + `Langfuse` Exports/Media。
- **入口与网关分工**：Caddy 作为唯一公网入口负责自动 HTTPS、SPA 静态托管与路径分流（`/api/*`、`/ag-ui/*` 转发 `api-orchestrator`，`/auth*` 转发 `keycloak`）；外部 MCP 流量（`/mcp*`、`/.well-known/*`）与内部出站 LLM 调用统一经 `Agentgateway` 治理。


---

## 四、 生产必备配套与全栈“零遗漏”补充清单（2026-12 核验版）

针对入口托管、数据库连接池、私有化模型推理、会议音视频转写、前后端契约生成与灾备恢复，补齐以下 6 项标准件（全部经过 2026-12 仓库、版本与协议核查）：

| 模块 | 推荐开源组件 | 仓库 / 官方镜像 | 协议 | 关键版本与选型说明 |
| :--- | :--- | :--- | :--- | :--- |
| **外层 HTTPS / SPA 入口** | **Caddy** 或 **Traefik** | `caddyserver/caddy` / `traefik` | **Apache-2.0** (Caddy) / **MIT** (Traefik) | 负责自动 HTTPS/TLS、前端 SPA 静态托管与路径分流（`/mcp` 与 LLM 流量转发至 `Agentgateway`） |
| **PG 连接池** | **PgBouncer** | `edoburu/pgbouncer:v1.26.2-p0` | **ISC** (核心) / **MIT** | **必配**：高并发运行时流量（`api`/`ingestion` `app_runtime`、`openfga`、`cube`）经 PgBouncer 事务池；`keycloak`/`langfuse`/`flagsmith` 与 Alembic 迁移直连 `postgres:5432` 避开 Liquibase/DDL 事务池死锁 |
| **数据库/OLAP 灾备** | **PG: WAL-G** + **ClickHouse: 原生 `BACKUP/RESTORE`** | [wal-g/wal-g](https://github.com/wal-g/wal-g) / [ClickHouse Backup](https://clickhouse.com/docs/concepts/features/backup-restore/overview) | **Apache-2.0**（WAL-G 避开 GPL 的 LZO，用 ZSTD/LZ4） | **WAL-G 仅负责 PostgreSQL** 增量归档直推 RustFS（注：`pgBackRest` 仍在活跃维护，本项目为统一 Go/S3 工具链选用 WAL-G）；**ClickHouse 使用自身原生 `BACKUP` / `RESTORE` 推 RustFS**（WAL-G 不支持 ClickHouse） |
| **私有化 Embedding / Rerank** | **Hugging Face TEI** | `ghcr.io/huggingface/text-embeddings-inference` | **Apache-2.0** | Rust 高性能推理（`:cpu-latest` 或 CUDA 标签如 `:89-1.9.4`），直接挂载 `BAAI/bge-m3` 与 `bge-reranker`，无需自写 PyTorch 服务 |
| **私有化 LLM 推理** | **vLLM** | `vllm/vllm-openai` / `ghcr.io/vllm-project/vllm` | **Apache-2.0** | 需要内网离线/私有化大模型推理时的标准件，原生暴露 OpenAI 兼容接口给 `Agentgateway` |
| **会议音视频转写 (ASR)** | **Speaches**（原 faster-whisper-server） | `ghcr.io/speaches-ai/speaches` | **MIT** | 兼容 OpenAI `/audio/transcriptions` 接口，底层 `faster-whisper`，直接把会议录音转写文本喂入知识沉淀流水线 |
| **前后端 API 契约生成** | **Hey API (`@hey-api/openapi-ts`)** | [hey-api/hey-api](https://github.com/hey-api/hey-api) (`v0.99.x`) | **MIT** | 从 FastAPI OpenAPI Schema 自动生成 TypeScript 客户端、类型与 TanStack Query Hooks，彻底消除手写两遍 DTO/请求层 |


---

## 五、 实操防阻塞配置补充（Dockerfile 与 PgBouncer 参数）

1. **PostgreSQL 17 + `pgvector` + `pg_bigm` 定制 Dockerfile（锁定稳定 Tag `v1.2-20261118`，解决内置 `pg_trgm` 不支持 1–2 字中文搜索）**：
   ```dockerfile
   FROM pgvector/pgvector:0.8.7-pg17
   ARG PG_BIGM_TAG=v1.2-20261118
   RUN apt-get update && apt-get install -y --no-install-recommends \
       build-essential postgresql-server-dev-17 git ca-certificates \
       && cd /tmp && git clone --depth 1 --branch "${PG_BIGM_TAG}" https://github.com/pgbigm/pg_bigm.git \
       && cd pg_bigm && make USE_PGXS=1 && make USE_PGXS=1 install \
       && rm -rf /tmp/pg_bigm \
       && apt-get purge -y --auto-remove build-essential postgresql-server-dev-17 git \
       && rm -rf /var/lib/apt/lists/*
   ```
2. **PgBouncer 事务池（`edoburu/pgbouncer:v1.26.2-p0`，含 amd64/arm64；上线前按 SHA256 Digest 固定）**：
   ```ini
   pool_mode = transaction
   max_prepared_statements = 200
   ```
3. **语义层微服务 `Cube` 官方镜像**：`cubejs/cube:v1.8.35`（Apache-2.0；**生产/测试均须设 `CUBEJS_DEV_MODE=false` 与 `CUBEJS_ALLOWED_CUBES` 白名单**，绑定仅限 `analytics` schema 的 `cube_readonly`；首期仅开放 `4000` REST/GraphQL，若需 `15432` SQL API 须显式配置 `CUBEJS_PG_SQL_PORT` 与 `checkSqlAuth`）。
4. **Compose Profiles 分阶段启用**：默认 `docker compose up -d` 仅启动首期核心 9 容器（`caddy`、`postgres`、`pgbouncer`、`valkey`、`rustfs`+`rustfs-init`、`keycloak`、`openfga`+`openfga-migrate`）；后续按需追加 `--profile observability` / `--profile analytics` / `--profile gateway` / `--profile governance`。所有非 `caddy` 调试端口均绑定 `127.0.0.1:`。


---

## 六、 全栈无冲突端口分配矩阵与 Caddy 统一入口路由规范

避免在同一宿主机启动 `docker-compose.yml` 时发生 `8080`/`8000`/`9000`/`3000` 端口撞车，明确如下统一规划：

### 1. 宿主机端口与内网 DNS 分配表（仅暴露必要调试端口，生产仅暴露 `80/443`）

| 服务名（Compose 内网 DNS） | 容器内部端口 | 宿主机映射端口（本地开发无冲突） | 生产是否对外暴露 |
| :--- | :--- | :--- | :--- |
| `caddy` | `80`, `443` | `80:80`, `443:443` | **是（唯一对外入口）** |
| `web-frontend` | `5173` (dev) / 静态产物 | `5173:5173` (dev) | 否（由 Caddy 托管/反代） |
| `api-orchestrator` (FastAPI) | `8000` | `8000:8000` | 否（经 Caddy `/api/*`） |
| `agentgateway` | `3000` (或配置端口) | `8088:3000` | 否（经 Caddy `/mcp*` 与 `/.well-known/*`） |
| `keycloak` | `8080` | `8081:8080` | 否（经 Caddy `/auth/*`） |
| `openfga` | `8080` (HTTP), `8081` (gRPC) | `8082:8080`, `8083:8081` | 否（纯内网） |
| `pgbouncer` | `5432` | `6432:5432` | 否（纯内网） |
| `postgres` (PG17+pgvector+pg_bigm) | `5432` | `5432:5432` | 否（纯内网） |
| `valkey` | `6379` | `6379:6379` | 否（纯内网） |
| `rustfs` | `9000` (S3), `9001` (Console) | `9000:9000`, `9001:9001` | 否（纯内网/签名 URL） |
| `clickhouse` | `8123` (HTTP), `9000` (Native) | `8123:8123`, `9002:9000` | 否（纯内网，避开 RustFS 9000） |
| `cube` (`cubejs/cube:v1.8.35`) | `4000` (REST/GQL) | `4000:4000` | 否（纯内网；SQL 端口按需显式启用） |
| `langfuse-web` | `3000` | `3001:3000` | 否（按需内网/SSO 访问） |
| `centrifugo` | `8000` | `8001:8000` | 否（经 Caddy `/connection/*`） |
| `flagsmith` | `8000` | `8002:8000` | 否（纯内网/管理台） |
| `presidio-analyzer` / `anonymizer` | `3000` | `5001:3000`, `5002:3000` | 否（纯内网） |

### 2. Caddy 统一入口路由规则（单域名同源，消除 CORS 与端口泄露）

| 路径前缀 | 转发目标（Docker 内网） | 用途 |
| :--- | :--- | :--- |
| `/auth*` | `http://keycloak:8080` | 统一 OIDC / OAuth2 登录与回调（Keycloak 必配 `KC_HTTP_ENABLED=true`、`KC_PROXY_HEADERS=xforwarded`、`KC_HTTP_RELATIVE_PATH=/auth`、`KC_HOSTNAME=https://<domain>`；健康检查 `/auth/health/ready` 端口 `9000`） |
| `/mcp`, `/.well-known/oauth-*`, `/.well-known/mcp/*` | `http://agentgateway:3000`（或直连 `api-orchestrator`） | 外部 AI 客户端 MCP 协议与发现元数据 |
| `/api/*`, `/ag-ui/*` | `http://api-orchestrator:8000` | 业务 REST/GraphQL 与 LangGraph AG-UI 流式接口 |
| `/connection/*` | `http://centrifugo:8000` | WebSocket / SSE 实时消息推送 |
| `/*`（兜底） | 静态前端 `dist/`（开发期 `http://web-frontend:5173`） | React 19 + Vite SPA 页面路由 |
