# 暂缓重型项待办与资源评估

> 更新日期：2026-12-19 · 基准提交：`main @ b9038c5`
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
  - 当前灾备演练脚本仅覆盖 PostgreSQL 逻辑快照与行数对账，未覆盖 PG + OpenFGA + RustFS 对象 + Valkey 跨组件一致性恢复。
- **资源消耗**：PAT 表与校验几乎零额外资源开销；跨组件灾备演练需要与线上同规模的临时存储空间及定期演练时间窗口。
- **启动门槛**：向外部桌面客户端（Cursor / Claude Desktop）长期分发接入权限前补齐 PAT；正式承载业务生产数据前完成一次跨组件恢复演练（重点验证已撤销权限恢复后仍保持撤销）。
