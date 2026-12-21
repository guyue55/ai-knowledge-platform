# 生产部署双路线实施手册

> 本文提供两条**经源码与官方文档核查**的可实施生产部署路线，供不同阶段与预算选型：
> - **路线 A（推荐首选 · 零改动）**：单机 / GCE VM + `docker-compose.prod.yml`（全栈 Dev/Prod 同构、成本最低、可私有化搬迁）
> - **路线 B（GCP 混合托管 · 弹性免运维）**：Cloud Run + Cloud SQL for PostgreSQL 17 + GCS + Secret Manager（保留开源权限与业务核心，托管基础设施）

---

## 一、路线对比与选型

| 维度 | 路线 A：单机 VM + Docker Compose | 路线 B：Cloud Run + Cloud SQL PG17 |
| :--- | :--- | :--- |
| **代码改动量** | **零改动**（开箱即用） | **极小**（`web` 端口适配 `$PORT`；跳过 `PgBouncer`/`pg_authid` 脚本；按需验证 GCS HMAC） |
| **核心组件兼容** | `pg_bigm` / `pgvector` / `rustfs` / `valkey` / `taskiq-worker` 全原样 | Cloud SQL PG17 **官方支持 `pg_bigm 1.2` 与 `pgvector 0.8.5`**（需开 flag） |
| **可用性与运维** | 单点；需自行配定时备份到异机/GCS 与磁盘告警 | 托管 PG 自带自动备份/PITR；无状态服务自动伸缩、免管 OS 补丁 |
| **成本特征** | 最低（1 台主机） | 中等（Cloud SQL + Memorystore + 常驻 `keycloak`/`openfga`/`worker`） |
| **适用阶段** | 5–50 人内部试点、预算敏感、需私有化交付 | 明确跑在 GCP、团队不想维护数据库/证书/应用主机 |

---

## 二、路线 A：单机 / GCE VM + Docker Compose（完整步骤）

### 前置条件
- Linux 主机（建议 `>= 4 vCPU / 8 GB RAM / 50 GB` 独立数据盘）、Docker Engine + Compose v2、已解析到主机的真实域名（开放 `80`/`443`）。
- **镜像版本注意**：`api` / `web` 的 `HEALTHCHECK` 与 `caddy: depends_on: service_healthy` 于 `v0.1.3` 之后合入；拉取 GHCR 镜像部署新版 `docker-compose.prod.yml` 须使用 **`v0.1.4+`**（或加 `--build` 从源码构建）。

### 步骤 1：获取仓库并生成强随机密钥（禁止保留默认值）
```bash
git clone https://github.com/guyue55/ai-knowledge-platform.git
cd ai-knowledge-platform

# 一键生成 chmod 600 的 infra/.env（拒绝覆盖已有文件）
./scripts/gen-prod-env.sh
```
手动编辑 `infra/.env`，至少确认/补齐以下 4 项：
1. `APP_VERSION=<固定版本号，如 0.1.8>`（严禁 `:latest`；切流前以 `GET /api/v1/ready` 返回 `200` 为就绪门槛）
2. `PUBLIC_DOMAIN=https://kb.your-company.com` 与 `APP_PUBLIC_ORIGIN=https://kb.your-company.com`（完整 Origin，避免重复拼接协议头）
3. `OPENFGA_PLAYGROUND_ENABLED=false`
4. **单独安全备份 `MODEL_CONFIG_ENCRYPTION_KEY`**（丢失后无法解密库内已存的模型/OCR API Key）

### 步骤 2：启动核心底座
```bash
docker compose --env-file infra/.env -f infra/docker-compose.yml \
  up -d postgres pgbouncer valkey rustfs rustfs-init openfga-migrate openfga keycloak
```
确认全部核心服务健康（`openfga-migrate` 与 `rustfs-init` 为一次性容器，`Exited (0)` 属正常）。

### 步骤 3：执行数据库迁移与 OpenFGA 模型发布
```bash
# 1. 读取 infra/.env 中的 APP_MIGRATOR_PASSWORD，使用 app_migrator 直连 postgres:5432（勿经 PgBouncer 事务池）
cd services/api
DIRECT_DATABASE_URL="postgresql+asyncpg://app_migrator:<密码>@127.0.0.1:5432/app_db" \
  uv run alembic upgrade head
cd ../..

# 2. 发布 OpenFGA 模型并记录输出的 store_id / authorization_model_id
OPENFGA_API_URL=http://127.0.0.1:8082 \
OPENFGA_PRESHARED_KEYS="<来自 infra/.env>" \
  python3 scripts/publish-openfga-model.py
```
将输出的 `OPENFGA_STORE_ID` 与 `OPENFGA_MODEL_ID` 填入 `infra/.env`。

### 步骤 4：初始化 Keycloak 生产 Realm 与管理员（关键安全步骤）
- **严禁在生产直接运行 `scripts/init-keycloak-realm.py`**（含硬编码测试账号 `alice`/`bob` 且开启了 `directAccessGrantsEnabled: True`）。
- 通过 Keycloak 管理控制台（`https://<域名>/auth` 或 SSH 隧道访问 `127.0.0.1:8081/auth`）：
  1. 用 `KC_BOOTSTRAP_ADMIN_USERNAME` / `KC_BOOTSTRAP_ADMIN_PASSWORD` 首次登录 `master` realm；
  2. 创建**独立永久管理员账号**（强密码）并开启 **OTP / WebAuthn MFA**；
  3. 按 Keycloak 26 官方建议，在 `master` realm 初始化完成后**从 Compose 中移除 `KC_BOOTSTRAP_ADMIN_*`**（如忘密可用 `bin/kc.sh bootstrap-admin user` 恢复）；**同时务必将 `infra/.env` 中的 `KEYCLOAK_ADMIN` / `KEYCLOAK_ADMIN_PASSWORD` 更新为新的永久管理员凭据**（`api` 容器依赖这两个变量调用 Keycloak Admin API 管理「空间成员」，漏改会导致界面新增/编辑/重置成员报 `401`）；
  4. 创建业务 Realm `ai-kb`（login theme 选 `ai-kb`）、创建公开 SPA Client `ai-kb-web`（配置生产 HTTPS `Valid redirect URIs` 与 `Web origins`，开启 Standard Flow + PKCE `S256`，关闭 Direct Access Grants）；
  5. **注册 `tenant_id` User Profile 属性**（`Realm settings` → `User profile` → `Create attribute`）：`name=tenant_id`、`displayName=Tenant ID`，权限设为 **`view: ["admin"]`、`edit: ["admin"]`**（**必做**，否则 Keycloak 26 会丢弃自定义属性，且避免普通用户在「更新账户信息」页看到内部标识）；
  6. **配置 `tenant_id` JWT Protocol Mapper**（`Clients` → `ai-kb-web` → `Client scopes` → `ai-kb-web-dedicated` → `Add mapper` → `User Attribute`）：`User Attribute=tenant_id`、`Token Claim Name=tenant_id`、`Claim JSON Type=String`，勾选 `Add to ID token` / `access token` / `userinfo`（**必做**，否则后端验签报 `Missing required tenant_id claim`）；
  7. **初始化首个租户与管理员**（推荐直接使用零硬编码、默认关闭 Direct Access Grants 的幂等引导脚本 `scripts/bootstrap-prod-admin.py` 一次性完成步骤 4–7，已在真实 Keycloak 26 + PG17 + OpenFGA 上连续两次幂等验收通过；也可按需手动配置）：
     ```bash
     # 建议先加 --dry-run 校验环境变量齐全（绝不打印密钥）
     PUBLIC_DOMAIN=https://kb.example.com \
     KEYCLOAK_URL=https://kb.example.com/auth \
     KEYCLOAK_ADMIN=<管理员> KEYCLOAK_ADMIN_PASSWORD=<密码> \
     BOOTSTRAP_ADMIN_USERNAME=admin BOOTSTRAP_ADMIN_PASSWORD=<强初始密码> \
     DATABASE_URL=postgresql+asyncpg://app_runtime:<密码>@127.0.0.1:6432/app_db \
     OPENFGA_API_URL=http://127.0.0.1:8082 \
     OPENFGA_PRESHARED_KEYS=<密钥> \
     OPENFGA_STORE_ID=<store_id> OPENFGA_MODEL_ID=<model_id> \
       python3 scripts/bootstrap-prod-admin.py --dry-run
     # 校验通过后去掉 --dry-run 正式执行（默认 TENANT_ID=default、TENANT_NAME=默认空间，强制首次登录改密）
     ```
     - 脚本会在 PostgreSQL `public.tenants` 与 `public.tenant_members` 写入对应租户与 `role='admin'` 记录，并在 OpenFGA 写入 `user:<user_id>` → `admin` → `tenant:<租户ID>` 关系（此后新增成员全部在 Web「成员与权限 → 空间成员」操作，后端自动继承管理员 `tenant_id`）；
     - 运维脚本 `scripts/drain-authz-outbox.py` 与 `scripts/backfill-embeddings.py` 默认使用 `default`；若使用自定义租户 ID，运行前须显式传 `OUTBOX_TENANT_ID` / `TENANT_ID`。

### 步骤 5：启动应用与网关层
```bash
# 必须启用 --profile gateway，使 agentgateway 挂载 config.prod.yaml 并承接 /mcp 路由
APP_VERSION=<固定版本号> docker compose \
  --env-file infra/.env \
  --profile gateway \
  -f infra/docker-compose.yml \
  -f infra/docker-compose.prod.yml \
  up -d
```
*(说明：`agentgateway:v1.8.1` 在未设置 `SESSION_KEY` 时会打印一条 MCP session ID 未加密 warn，可正常监听 `3000`；后续可按需补充 `SESSION_KEY` 消除告警。)*

### 步骤 6：备份与日常运维红线
- **严禁执行 `docker compose down -v`**（会直接删除 `postgres_data`、`rustfs_data` 等 Named Volume）。
- 建议将 `./scripts/backup-and-restore-drill.sh`（已设 `umask 077`、读取 `POSTGRES_USER`/`RUSTFS_ENDPOINT` 并导出 `app_db`、`openfga_db`、`keycloak_db`）纳入定期演练，并额外配置宿主机 `cron` 将备份同步至异机/云对象存储（GCS/S3/OSS）。
- 登录后立即在 Web「**模型配置**」填入真实 LLM / Embedding（及可选 Rerank / OCR）地址与密钥（落库由 `MODEL_CONFIG_ENCRYPTION_KEY` 自动 Fernet 加密）。

---

## 三、路线 B：GCP 混合托管（Cloud Run + Cloud SQL PG17）

### 核查已确认的关键事实（迁移前必读）
1. **Cloud SQL for PostgreSQL 17 原生支持 `pgvector 0.8.5` 与 `pg_bigm 1.2`**（已对照 `cloud.google.com` 官方文档核实）：
   - 启用 `pg_bigm` 前**必须先设置数据库 Flag `cloudsql.enable_pg_bigm=on`**，再执行 `CREATE EXTENSION pg_bigm;` 与 `CREATE EXTENSION vector;`。
   - **无需改写现有 `pg_bigm` 检索 SQL**（AlloyDB 同样支持 `alloydb.enable_pg_bigm=on` + `vector`）。
2. **`infra/postgres/02-harden-grants.sh` 不可原样在 Cloud SQL 执行**：
   - 实查 [02-harden-grants.sh](file:///Users/apple/Project/Git/AI知识库/infra/postgres/02-harden-grants.sh#L65-L73) 的 `public.user_search()` 查询了 `pg_catalog.pg_authid`（供自建 PgBouncer `AUTH_QUERY` 使用）。
   - Cloud SQL 的受限管理员 `cloudsqlsuperuser` **无权读取 `pg_catalog.pg_authid`**；在 Cloud SQL 上应**直接移除自建 `PgBouncer`**，改用 **Cloud SQL Auth Proxy / Cloud Run Cloud SQL 连接**（或内置连接池），并只执行建库、建角色、扩展安装与 `public`/`analytics`/`audit` Schema 授权部分。
3. **GCS HMAC 与 `object_reader.py` 适配提醒**：
   - 实查 [object_reader.py](file:///Users/apple/Project/Git/AI知识库/services/api/src/api/domains/ingest/object_reader.py#L63-L80) 使用 **AWS SigV4 path-style URL**（`endpoint/bucket/key`）。
   - 迁移 GCS 时可使用 GCS XML API HMAC 密钥（`RUSTFS_ENDPOINT=https://storage.googleapis.com`），但**切换前须在测试项目实测 PUT/GET 签名与 `region` 头兼容性**（若 SigV4 校验差异明显，优先给对象读写层加轻量 `google-cloud-storage` 适配器）。
4. **`apps/web/Dockerfile` 端口适配**：
   - Cloud Run 默认注入 `PORT=8080`，上线前需将 `apps/web/Dockerfile` 监听地址改为 `${PORT:-80}`（或部署时显式指定 `--port=80`）。

### 推荐组件映射
| 当前组件 | GCP 托管落点 | 部署建议 |
| :--- | :--- | :--- |
| `postgres` | **Cloud SQL for PostgreSQL 17** | 开启 `cloudsql.enable_pg_bigm=on`、自动备份与 PITR；创建 `app_db`、`openfga_db`、`keycloak_db` |
| `rustfs` | **Cloud Storage (GCS)** | 私有 Bucket（`documents`、`backups`），关闭公开访问，开启版本控制与生命周期 |
| `infra/.env` 密钥 | **Secret Manager** | 存入全部 DB 密码、`MODEL_CONFIG_ENCRYPTION_KEY`、`OPENFGA_PRESHARED_KEYS` 等，按最小 IAM 挂载至 Cloud Run |
| `api` | **Cloud Run Service** | 挂载 Cloud SQL 连接 + Secret Manager；`--ingress=internal-and-cloud-load-balancing` 或受控域名 |
| `web` | **Cloud Run Service**（或 GCS + Cloud CDN） | 无状态静态资源，可缩容到 0 |
| `agentgateway` | **Cloud Run Service** | 挂载生产配置指向 `api` Cloud Run 内网/HTTPS URL，配置 `SESSION_KEY` |
| `openfga` / `keycloak` | **Cloud Run Service** | 接各自 Cloud SQL 逻辑库，建议 `--min-instances=1` 避免冷启动抖动 |
| `valkey` + `taskiq-worker` | **Memorystore for Valkey** + **Cloud Run Worker** | 常驻 Worker 须设 `--no-cpu-throttling --min-instances=1`（或后续改造为 **Cloud Tasks HTTP 推送**实现纯 Serverless 缩容到 0） |
| LLM / Embedding / Rerank | **Vertex AI** 或外部 OpenAI 兼容 API | 直接在 Web「模型配置」热配，零代码改动 |

### 实施顺序（参考命令骨架）
```bash
# 0. 先核对当前环境账号与项目（避免误操作错误项目）
gcloud config list && gcloud auth list

# 1. 创建 Cloud SQL PG17 实例并启用 pg_bigm Flag
gcloud sql instances create ai-kb-pg \
  --database-version=POSTGRES_17 \
  --edition=ENTERPRISE \
  --cpu=2 --memory=7680MB \
  --region=<REGION> \
  --database-flags=cloudsql.enable_pg_bigm=on

# 2. 创建私有 GCS Bucket
gcloud storage buckets create gs://<PROJECT>-ai-kb-docs --location=<REGION> --uniform-bucket-level-access
gcloud storage buckets create gs://<PROJECT>-ai-kb-backups --location=<REGION> --uniform-bucket-level-access

# 3. 写入 Secret Manager（示例：加密主密钥）
python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())" | \
  gcloud secrets create ai-kb-model-enc-key --data-file=-

# 4. 构建/同步镜像至 Artifact Registry 并部署 Cloud Run（api 示例）
gcloud run deploy ai-kb-api \
  --image=<REGION>-docker.pkg.dev/<PROJECT>/ai-kb/api:<APP_VERSION> \
  --region=<REGION> \
  --add-cloudsql-instances=<PROJECT>:<REGION>:ai-kb-pg \
  --set-secrets=MODEL_CONFIG_ENCRYPTION_KEY=ai-kb-model-enc-key:latest \
  --min-instances=1 --max-instances=5
```
*(说明：以上为可落地的命令骨架，实际实施时需先在测试 GCP 项目完成 Cloud SQL 角色授权脚本适配、GCS HMAC 实测与 VPC Serverless Connector / Direct VPC Egress 配置。)*

---

## 四、双路线共用上线验收清单

- [ ] **基础健康**：`/api/v1/health` → `200`、`/openapi.json` 版本与部署版本号一致、Keycloak OIDC `.well-known/openid-configuration` → `200`。
- [ ] **鉴权红线**：未登录访问业务接口返回 `401`；`OPENFGA_PLAYGROUND_ENABLED=false`；Keycloak 永久管理员已启用 MFA。
- [ ] **数据闭环**：完成 1 次文件上传 → 解析脱敏入库 → 向量 + `pg_bigm` 混合检索 → 带引用溯源回答 → 无依据拒答。
- [ ] **权限与审核**：`pending`/`rejected` 候选版本在 RAG 与 MCP 均不可读；撤权后历史回答（含部分引用撤权）自动遮蔽。
- [ ] **MCP 互通**：经统一入口访问 `/mcp`，验证 `initialize`、`tools/list` 与只读工具调用。
- [ ] **灾备恢复**：在隔离临时库完成至少 1 次真实回档对账（`app_db`、`openfga_db`、`keycloak_db` + 对象存储抽检）。
