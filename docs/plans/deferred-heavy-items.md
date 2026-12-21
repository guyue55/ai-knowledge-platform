# 暂缓重型项待办与资源评估

> 更新日期：2026-12-20 · 基准版本：`v0.1.6`（`main @ b7cb738`）
>
> 原则：在出现明确业务场景与验收样本之前，不提前引入高体积镜像、常驻重服务或复杂运维依赖。本机当前根分区可用空间约 **16 GiB**（Docker 已占约 `6.09 GB` 镜像 + `2.52 GB` 卷 + `1.25 GB` 构建缓存）。

## 1. 复杂 PDF / 扫描件 OCR 与跨页表格解析

- **现状**：
  - API 环境已通过统一薄适配层 [parser.py](../../services/api/src/api/domains/ingest/parser.py) 接入轻量成熟组件（`markitdown[docx]`、`pdfplumber`、`beautifulsoup4` + `markdownify`、`charset_normalizer`），支持 `.md/.txt/.csv/.json/.html/.htm`、带文字层 `.pdf`（含表格与页码锚点）、`.docx` 与 GBK/GB18030 中文解码，并已启用扫描页判定（图片面积占比 ≥ 0.5 或字符数 < 10）。
  - **已补齐 Web 热配置与 MinerU 按需挂载通道**：Alembic `0012_ocr_model_type` + `ModelsPage.tsx`「文档 OCR / 扫描件解析（MinerU）」页签 + `POST {base}/file_parse` 调用与 fail-closed `422`（未配置 `MINERU_API_URL` / Web 未启用时拒绝并提示，无需重启 API 热生效）。
  - **合并单元格实测记录**：在空测试库「测试」中上传含垂直合并 + 水平合并单元格的 `sla_merged_e2e.docx` 并完成 `POST /api/v1/qa/query` 实机问答（回答命中 `17 分钟`/`23 分钟`，`top_score=0.887`，测试文档已删除）；实测确认 **`markitdown[docx]` 底层 `mammoth` 会省略垂直合并行的首列，导致该行左移 1 列**，强对齐复杂表格/财务报表场景仍建议外挂 `MinerU` 或 `WeKnora DocReader`。
  - **本地推理现状（无需 Ollama）**：本机未安装 Ollama 也无 Ollama 容器；当前 `tenant_demo` 的 Embedding 与 Rerank 均由 **`reranker-1`（Docker ONNX，端口 `11435`）** 承载（`jinaai/jina-embeddings-v2-base-zh` 768 维 + `BAAI/bge-reranker-base`），LLM 走免 Key 网关 `http://127.0.0.1:10100/v1`（`dsh-account/deepseek-flash`）。
- **候选方案与空间/资源影响**：
  - **`MinerU` API（远程/独立部署）**：参考 `OpenViking` 的 `local`/`mineru`/`auto` 双策略做法，主 API 进程零额外重依赖，仅在扫描/复杂 PDF 时外呼。
  - **`WeKnora DocReader v0.9.1`**（MIT，已实测注册表 ARM64 压缩下载量）：**1,517.3 MiB**（仅 DocReader 镜像本身，不含主应用/UI/模型；其 `pdf_parser.py` 自身不跑 OCR，扫描页转图后交由主服务 VLM/OCR 处理）；解压后磁盘占用明显大于压缩层，常驻内存估算 1.5–3 GiB。
  - **`Docling`（MIT）**：当前 `services/ingestion/uv.lock` 共锁定 **158 个包**（含 `torch`、`torchvision`、`transformers`、`onnxruntime`、`opencv-python-headless`、`rapidocr` 等），仅作独立解析 Worker 按需部署，内存峰值估算 2–4 GiB。
- **业务影响**：不阻塞当前基于文本/工单/在线文档的问答与管理闭环；若后续接入大量扫描合同、发票或带复杂表格的 SOP PDF，则成为必做项。
- **启动门槛**：准备 5–10 份真实脱敏样本（扫描 PDF、跨页表、Word），同卷对比数值准确率、页码锚点、合并单元格保真、单份耗时和峰值内存后再选型。
- **已拍板结论（2026-12-19）**：暂不在当前 Mac（仅剩约 `16 GiB` 空间）安装本地 `MinerU` / `Docling` / `RapidOCR` / `WeKnora DocReader`（且 `flagsmith`、`centrifugo` 业务代码 0 行调用、`DocReader` 无 gRPC 客户端且自身不跑 OCR，均不启用）。待有真实扫描件或强对齐复杂表格需求时，优先部署独立算力机 `MinerU` HTTP 服务（`/file_parse`），填入 Web「模型配置 → 文档 OCR」热生效。

## 2. 外部数据源连接器与 Outbox 定时调度

- **现状**：
  - 通用 Push 入库接口与数据库哈希鉴权（`X-Ingest-Tenant` + `X-Ingest-Key`）已打通并实测。
  - [drain-authz-outbox.py](../../scripts/drain-authz-outbox.py) 已完成现态安全校验（跳过已删除/过期文档，避免回放旧权限），目前需手动或外部定时器触发。
- **资源消耗**：连接器与定时任务本身 CPU/内存占用极低（单进程 < 200 MiB），主要成本在于外部平台 API 限流、增量游标恢复、删除/撤权同步与告警维护。
- **启动门槛**：确定首个真实外部渠道（如飞书/企微/工单系统）后，用后台「接入凭据」签发专用 `ak_...` Key 对接；生产部署时给 `drain-authz-outbox.py` 配置 cron / systemd timer（如每 1–5 分钟执行一次）。

## 3. 千/万级语料扩容与 Rerank 延迟治理

- **现状**：当前 `tenant_demo` 为 **85 篇活跃文档**，25 题真实基准下 `hybrid_bge_top10` 实测 `R@1/R@5=1.000`，CPU ONNX 重排 P50 `4.20s` / P95 `5.38s`（`reranker-1` 容器当前占用约 **3.47 GiB 内存**、推理期峰值可达多核满载）。
- **影响与风险**：语料增长到千/万级后，需重新确认 `RERANK_TOP_N`、混合召回 `HNSW` 索引命中计划，以及单文档多切片挤占 Top-10 的问题。
- **资源消耗**：若维持纯 CPU ONNX，并发升高时延迟会显著增加；切换 GPU 或外部 API Rerank 可消除本机 CPU 压力（外部 API 按调用/Token 计费）。
- **启动门槛**：语料突破 1,000 篇或并发问答 P95 > 8s 时，重跑 [run_retrieval_ab.py](../../evals/runners/run_retrieval_ab.py) 并评估外部 Rerank API 或 GPU 节点。

## 4. 评测集扩展（`seed_evals.jsonl` 100 题标注）

- **现状**：`evals/golden/real_ab_25.jsonl` 已有 25 题真实工单标注基准；`evals/golden/seed_evals.jsonl`（100 题）当前 `expected_doc_ids` 覆盖仍为 `0/100`。
- **资源消耗**：无额外容器/磁盘成本，主要成本为人工核对标注时间。
- **启动门槛**：每次大幅调整切块策略、Embedding 模型、融合权重或阈值前，建议将真实标注基准扩展到 50–100 题，覆盖跨库、拒答与撤权隔离。

## 5. MCP 独立只读 PAT Token 与跨组件灾备

- **现状**：
  - `/mcp` 已开放 4 个受控只读工具与 `ping`，当前仅接受 OIDC Bearer JWT；尚无专门给第三方 Agent 使用的可撤销只读 PAT Token。
  - `backup-and-restore-drill.sh` 已完成 `app_db`、`openfga_db`、`keycloak_db` 三库的 RustFS 上传、SHA256 回读校验、独立临时库（`RUN_ID` 隔离）真实 `psql` 回档及表数/关键行对账（`v0.1.6` 本机实测 `RTO=3s`：`app_db` `149|117|151|151`、`openfga_db` 表 `6/6` 行 `4|595`、`keycloak_db` 表 `101/101` 行 `2|3`）；尚未覆盖**拉起独立新 OpenFGA / Keycloak / RustFS 实例**后的端到端登录、ACL 与原件读取一致性恢复演练。
- **资源消耗**：PAT 表与校验几乎零额外资源开销；跨组件灾备演练需要与线上同规模的临时存储空间及定期演练时间窗口。
- **启动门槛**：向外部桌面客户端（Cursor / Claude Desktop）长期分发接入权限前补齐 PAT；正式承载业务生产数据前完成一次跨组件恢复演练（重点验证已撤销权限恢复后仍保持撤销）。

## 6. 明确暂缓项（当前阶段 ROI 为负，勿擅自引入）

| 项目 | 当前结论与替代做法 | 重新启动条件 |
|---|---|---|
| **常驻 `authz_outbox` 后台补偿 Worker** | 当前队列积压为 `0`，沿用 [drain-authz-outbox.py](../../scripts/drain-authz-outbox.py) 手动/cron 触发。 | 出现持续 ACL 漂移或高频跨库迁移/撤权时。 |
| **向量 `index_version` 蓝绿切换** | 语料规模小，原地重建 + `status='active' AND document_version=:ver` 写回保护已足够。 | 语料规模大到原地重建影响线上召回，或频繁切换 Embedding 模型时。 |
| **`ingest_jobs` 可重放载荷持久化** | 丢队列由上游系统重推兜底，不提前扩表与重放状态机。 | 上游无法重推或要求平台承诺零丢失 SLA 时。 |
| **`linux/arm64` 多架构正式镜像构建** | **已完成（`v0.1.19`）**：`api` 与 `web` 已通过 `ubuntu-24.04` + `ubuntu-24.04-arm` 原生并发构建并合并为双架构 OCI Index，含每架构 SPDX SBOM 与 SLSA v1 Provenance。 | — |
| **整套替换知识引擎 / 扩接全部连接器 / 默认启用全部 Profile** | 保留 PG17 + OpenFGA + Keycloak + Web/API 核心栈，只做单项能力对照。 | 真实质量评测或吞吐压测明确暴露瓶颈时。 |
| **GCP Cloud Run 托管路线落地** | [deployment-routes-gcp.md](../deployment-routes-gcp.md) 仅作技术预研，优先走通 VM + Compose。 | VM 形态试点稳定且有明确云托管扩容需求时。 |
| **Web 可视化提示词管理（Prompt Config UI）** | 核心 API 当前仅 2 条系统提示词（`services/api/src/api/rag/model_client.py` 中的 `_GROUNDED_SYSTEM_PROMPT` 与 `_GENERAL_FALLBACK_SYSTEM_PROMPT`），沿用 Git + `evals/` 回归管理更稳，避免开放编辑破坏引用/拒答边界。 | 出现 ≥ 2 个租户需定制回答风格/行业格式，或非技术人员需高频调优且无法等待发版时（届时走 `tenant_prompt_configs` + `FORCE RLS` + 不可覆盖安全尾注 + 一键恢复默认）。 |

## 7. 未完成 / 试点前必做清单（Pending Verification）

| 优先级 | 项目 | 说明与完成标准 |
|---|---|---|
| **P1 · 试点前** | **隔离干净 VM + Compose `v0.1.6` 空卷冷启动与升降级/回滚验收** | 使用固定 GHCR 镜像（非本地源码）走通空卷启动 → 迁移 → Keycloak 初始化 → OpenFGA model 回读 → 浏览器登录 → 入库/检索/引用跳转 → 回滚，并配合 `/api/v1/ready` 核对就绪状态。 |
| **P1 · 试点前** | **跨组件独立实例灾备恢复演练** | 在停止或隔离原实例条件下，从备份拉起新 OpenFGA / Keycloak / API 实例并校验登录、已有 ACL（含已撤权账号仍被拒）与 RustFS 原件读取。 |
| **P1 · 试点前** | **`run_seed_evals.py` 在线全量跑分与 `seed_evals.jsonl` 标注补齐** | 在 API 稳定运行态重跑 [run_seed_evals.py](../../evals/runners/run_seed_evals.py) 记录真实召回、忠实度与拒答分数；逐步补齐 100 题 `expected_doc_ids`（当前 `0/100`）。 |
| **P2 · 安全收尾** | **远端历史残余引用核查与清理** | `main` 与 `v0.1.0`–`v0.1.6` 已完全不含真实数据；远端仍存在 2 条重写前旧 Dependabot 分支（`dependabot/npm_and_yarn/apps/web/typescript-7.0.2`、`vitejs/plugin-react-5.2.0`）及只读 `refs/pull/1..6`（后者需 GitHub Support 清理），待仓库管理员决定。 |
| **P2 · 按需** | **`services/ingestion` 重型 `docling` 镜像独立构建** | 暂不纳入自动 Release（体积大、构建慢），有明确部署需求时再单独配置构建流水线。 |
| **P2 · 部署降门槛** | **`api-migrate` 一次性 Init 容器（Alembic 自动迁移）** | 使用同一 `api:${APP_VERSION}` 镜像执行 `alembic upgrade head`（**不设** `restart:`），`api` 依赖 `condition: service_completed_successfully`，使目标机免装 Python/`alembic`；实施前须核查 `app_migrator` 与 `DIRECT_DATABASE_URL` 网络连通性。 |
| **P2 · 部署降门槛** | **`infra/postgres`（`pgvector` + `pg_bigm`）双架构发布到 GHCR** | 纳入 `release.yml` 原生 `amd64`/`arm64` 构建后，核心基础设施部署也可彻底免本地 `build:`（可全量 `--no-build`）；实施前须实测 `ubuntu-24.04-arm` 编译耗时。 |
