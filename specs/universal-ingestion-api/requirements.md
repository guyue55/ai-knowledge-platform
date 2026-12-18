# 通用推送入库 API 与 LLM 提炼管线规范（Universal Push Ingestion API）

> **设计原则**：核心知识库平台**绝不硬编码**具体外部业务系统（飞书、Slack、工单系统、CRM 等）的专属渠道代码。平台只暴露**一套通用标准化 Push Ingestion API**，配合可配置的 `raw` / `distill` / `auto` 处理管线与质量门禁；任何业务系统通过轻量推送脚本、Webhook 或外部同步器调用本契约即可完成安全沉淀。

---

## 1. 统一 API 契约（`services/api/src/api/domains/ingest/`，经 Caddy `/api/*` 原样转发至 FastAPI，不剥离前缀）

| 端点 | 用途 | 语义要求 |
| :--- | :--- | :--- |
| `POST /api/v1/ingest` | 单条文档/记录推送（文本、Markdown、对象存储引用） | 异步受理并持久化任务账本后返回 `202 Accepted` + `job_id`；按 `(tenant_id, source_system, external_id)` 幂等 Upsert |
| `POST /api/v1/ingest/batch` | 批量推送（单批上限 `500` 条或 `16 MB`） | 支持部分成功，返回 `207 Multi-Status` 与逐条状态数组（`accepted` / `skipped_stale` / `rejected`） |
| `DELETE /api/v1/ingest/{source_system}/{external_id}` | 显式删除与两阶段墓碑致盲 | 目标不存在仍返回 `200 OK`（天然幂等）；支持 `source_updated_at` + 服务端单调代次 `generation` 防乱序复活 |
| `PUT /api/v1/ingest/{source_system}/{external_id}/acl` | 独立权限/归属变更（移动项目/文件夹） | 仅更新 PostgreSQL（含同租户同项目归属校验）与 OpenFGA Outbox，**不重新解析与重算 Embedding** |
| `GET /api/v1/ingest/jobs/{job_id}` | 异步入库状态查询 | 仅限创建该任务的同租户同来源凭据或租户管理员查询；返回 `queued` / `processing` / `indexed` / `pending_review` / `discarded` / `failed` |

### 1.1 M2M 鉴权与同租户写权限边界（强制）
- 外部系统推送必须使用**绑定单一 `tenant_id` 的 Service Account JWT（Keycloak Client Credentials）或租户级 Scoped API Key / Webhook HMAC-SHA256 签名**（Webhook 签名须覆盖时间戳 + 请求体 + 路径，校验 `<= 5 分钟` 时间窗与防重放 Nonce）。
- `tenant_id` **以鉴权主体绑定的租户为准**，禁止调用方在请求体中越权伪造其他 `tenant_id`。
- **同租户最小写权限约束**：每个凭据必须显式绑定允许的 `allowed_source_systems[]`、`allowed_project_ids[]`（或 `allowed_folder_ids[]`）、允许动作（`upsert` / `delete` / `acl`）及 `max_authority_tier`（默认仅限 `reference`，严禁普通同步凭据擅自提交 `official`）；传入 `storage_uri` 时必须校验对象归属当前租户与已授权前缀/版本。

### 1.2 核心请求字段（源无关通用契约）

```json
{
  "project_id": "proj_support_prod",
  "folder_id": "fld_resolved_cases",
  "source_system": "nexusflow_tickets",
  "external_id": "TICKET-2026-10482",
  "source_updated_at": "2026-12-18T10:30:00Z",
  "title": "PostgreSQL 连接池耗尽排查记录",
  "content": "...",
  "content_type": "text/markdown",
  "ingest_mode": "distill",
  "authority_tier": "reference",
  "provenance": {
    "source_url": "https://nexusflow.example.com/tickets/10482",
    "author": "alice",
    "occurred_at": "2026-12-18T10:30:00Z"
  },
  "metadata": {
    "status": "done",
    "category": "database",
    "priority": "P1",
    "resolution_minutes": 45
  }
}
```

- **必填安全/幂等字段**：`project_id`、`source_system`、`external_id`、`source_updated_at`（ISO 8601 UTC）、`content`（或已上传 RustFS 的 `storage_uri`）。
- **受理与发布双重乱序保护（MUST）**：`202` 受理时将任务与服务端递增代次 `generation` 持久化写入账本；若 `ledger.source_updated_at > request.source_updated_at`（或同时间戳且哈希一致）直接返回 `skipped_stale`。**Worker 最终提交索引前必须再次以乐观锁校验 `(source_updated_at, generation)` 与当前账本未处于 `deleted` 状态**，杜绝慢任务晚完成覆盖新版本或让已删除文档复活（Zombie Vector）。

---

## 2. 处理模式（`ingest_mode`）与质量门禁（Quality Gate）

| 模式 | 适用场景 | 执行管线 |
| :--- | :--- | :--- |
| `raw` | 正式文档、SOP、PDF、合同、Wiki（高信噪比） | 可选 Presidio 脱敏 → 保留原文切块（不做 LLM 改写，避免细节丢失）→ 可选 Contextual Retrieval → 索引入库 |
| `distill` | 工单评论、群聊记录、会议转写（低信噪比过程文本） | **强制 Presidio 脱敏** → LLM 提炼为标准知识卡（`现象/背景 → 根因/决策 → 已验证步骤 → 适用范围 → 原文溯源链接`）→ **Quality Gate** → 冲突/近重复检测 → 入库或进审核台 |
| `auto` | 调用方不区分内容形态时 | 轻量分类步骤自动路由至 `raw`、`distill` 或 `discard` |

### 2.1 脱敏范围与 `distill` 质量门禁（MUST）
1. **全链路脱敏边界**：`distill` 模式强制在进入任何外部/本地 LLM（含 `auto` 分类器）之前对**正文、标题、元数据、原文链接与附件文本**执行 Presidio 脱敏；Langfuse Trace、DLQ 载荷与影子流量均启用脱敏（Masking），避免敏感信息旁路泄露。
2. **无有效结论直接丢弃（`discard`）**：未结案讨论、纯寒暄、无明确根因/结论的记录标记为 `discarded`，不入向量索引，避免 Context Rot（若业务需要统计总工单量，结构化指标轨道可独立按策略计入，与 RAG 丢弃解耦）。
3. **事实核验（Grounding Check）**：提炼出的知识卡不得引入原文不存在的命令、参数或结论；校验不通过则降级进 `Refine` 审核台或 `discard`。
4. **强制保留原文溯源**：每张提炼卡必须绑定 `provenance.source_url`、`external_id`、`occurred_at` 与 `authority_tier`。
5. **权威分级与冲突卡点**：
   - `authority_tier` 分三级：`official`（正式制度/SOP）> `curated`（人工审核升格的标准排障卡）> `reference`（自动提炼的历史参考）。
   - 低优先级来源不得静默覆盖高优先级条目；通过语义近邻召回 + NLI/LLM 判定发现与现有 `official`/`curated` 条目冲突时，自动进入 `Refine` 审核台（`LangGraph interrupt()`）等待人工裁决；审批恢复节点必须幂等并二次校验内容版本与审核人权限。

---

## 3. 双轨存储与分析边界（Dual-Track Storage）

- **非结构化检索轨道（RAG）**：正文/提炼卡进入 `pgvector + pg_bigm`，检索时硬性前置过滤 `tenant_id`、OpenFGA 容器权限、以及 `status = 'active'` 与有效时间窗（`valid_from` / `valid_to` / `superseded_by IS NULL`），重排阶段综合相关性、`authority_tier` 与 `Langfuse` 反馈分。
- **结构化分析轨道（Deterministic Analytics）**：
  - 通用 `metadata`（`JSONB`）支持检索时的结构化预过滤（如按 `category`/`status` 筛选）；
  - 需要高频精准统计与趋势报表（如年度工单汇总、SLA 均值）的指标，由入库/ETL 写入 `app_db` 的专用 `analytics` schema 强类型表/视图，经 **Cube（`cube_readonly` + RLS）** 确定性聚合，**禁止让 LLM 直接对非结构化文本或自由 JSONB 估数**。

---

## 4. 可靠性与权限一致性护栏（MUST / MUST NOT）

- **按文档版本独立隔离 Chunk 引用（MUST NOT 跨文件夹/跨项目/跨文档共享物理 Chunk 行）**：同项目内不同私密文件夹同样构成 ACL 边界，严禁跨文件夹、跨项目或跨文档共享物理 `document_chunks` 行；每个 `(document_id, document_version)` 维护独立可授权 Chunk 引用。若复用纯向量计算结果，缓存键必须覆盖 `(content_hash, chunker_version, context_version, embedding_model_version)`，且删除与重建不得串联影响其他文档。
- **重试与死信队列（DLQ）**：异步解析/OCR/LLM 提炼按指数退避最多重试 3 次，毒丸消息转入 DLQ 并告警。**删除与撤权事件进入 DLQ 属于 P0 安全告警**，必须高优重放；已受理 `202` 任务须支持从 PG 账本重建，不依赖 Valkey 内存不丢失。
- **两阶段墓碑与 Outbox**：`DELETE` 与撤权立即在 PG 账本提交状态收口（毫秒级阻断读取路径），再由事务性 Outbox 异步补齐 OpenFGA Tuple 变更，夜间 GC 异步物理清理向量与 RustFS；数据库层以复合外键/约束固化 `folder.parent` 与 `document.folder` 同租户同项目归属。
- **冷路径对账（Reconciliation）**：对关键外部源支持定期游标/清单对账，修补 Webhook 丢失导致的数据或权限漂移。
