# 更新日志（Changelog）

本项目遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 与 [语义化版本（SemVer）](https://semver.org/lang/zh-CN/)。

## [Unreleased]

## [0.1.19] - 2026-12-21

### Changed
- **镜像发布升级为原生双架构（`linux/amd64` + `linux/arm64`）**：`.github/workflows/release.yml` 的 `publish-images` 拆分为 `ubuntu-24.04` 与 `ubuntu-24.04-arm` 原生并发构建（`push-by-digest=true` + 按架构隔离 BuildKit 缓存），并启用 BuildKit 原生每架构 `sbom: true` 与 `provenance: mode=max`。
- **多架构 Manifest Index 合并与顶层 SLSA 溯源签名**：新增 `merge-manifest` 任务，使用 `docker buildx imagetools create` 合并 `api`/`web` 双架构摘要并推送统一标签，同时对合并后的 OCI Index Digest 执行 `actions/attest-build-provenance@v1` 签名。
- **前端构建阶段跨平台加速**：`apps/web/Dockerfile` 的 `builder` 阶段新增 `--platform=$BUILDPLATFORM`，避免构建静态资源时引入不必要的跨架构模拟开销。

## [0.1.18] - 2026-12-21

### Fixed
- **修复 `qa/router.py` 3 处 Ruff 静态检查问题**：将 `_is_noise_query` 改为集合推导直接返回布尔表达式（消除 `SIM103`、`C401`），并将 `_attach_suggested_doc_titles` 的异常捕获收窄为 `(SQLAlchemyError, OSError, RuntimeError)`（消除 `BLE001`）。

## [0.1.17] - 2026-12-21

### Added
- **双模式问答（`仅查知识库` / `智能解答`）与弱命中授权文档引导**：`QAQueryRequest` 新增 `answer_mode: "strict" | "hybrid"`（默认 `strict` 向后兼容）；响应统一返回 `answer_source` 与 `suggested_docs`（经 OpenFGA 校验、补齐可读标题、支持 `SUGGESTED_DOC_MIN_SCORE=0.15` 逐切片分数过滤，并在读回历史消息时过滤撤权文档）。
- **历史会话完整元数据持久化**：新增 Alembic 迁移 `0014_chat_message_meta`（`public.chat_messages.meta JSONB`）持久化检索步骤、思考过程、耗时、拒答状态、`answer_source` 与 `suggested_docs`，并在引用撤权遮蔽（`redacted=True`）时同步清空 `meta`。
- **一体化两行问答输入卡片**：`ChatPage.tsx` 升级为自动增高多行 `<textarea>`（`Enter` 发送、`Shift+Enter` 换行，兼容中文输入法防误发）与底部左下角紧凑胶囊切换 `[仅查知识库 | 智能解答]`。
- **跨项目复用避坑清单**：新增 `docs/standards/engineering-pitfalls-and-ui-checklist.md`（覆盖 `2026-12-18`～`2026-12-21` 全量 262 次提交、`UI-*`/`AUTH-*`/`FE-*`/`RAG-*`/`ING-*`/`DB-*`/`OPS-*`/`CI-*`/`META-*` 编号与症状速查表）并补入 `AGENTS.md` 索引。

### Changed
- **BLUF 精炼提示词与推理模型防截断**：抽取 `_GROUNDED_SYSTEM_PROMPT` 并升级 `_GENERAL_FALLBACK_SYSTEM_PROMPT` 为「意图分析 → 核对参考 → 核查边界 → 结论先行」；默认输出上限从 `2048` 提升至 `4096`（支持 `LLM_MAX_TOKENS` 环境变量配置），补齐 `anthropic` / `openai_responses` 通用兜底分支，并统一自然中文文案与中性参考芯片样式。
- **噪声输入快速拦截**：`qa/router.py` 新增 `_is_noise_query` 预检，纯数字（如 `6666`）、纯标点、单字或重复字符直接跳过检索毫秒级引导。

### Fixed
- **消除登录跳转闪烁与取消自动弹出证据抽屉**：`ChatPage` 接入 `authLoading` 抑制首屏/回调态误报未登录；取消 SSE `onMeta` 自动弹出右侧原文抽屉，改为用户按需点击引用芯片展开。
- **前端体验与竞态修复**：修复 `SimpleMarkdown` 加粗嵌套行内代码字面反引号与有序列表编号重置问题；修复窄屏「历史会话」浮层左侧裁切；「+ 新对话」取消在途历史加载防覆写；「AI 补充参考」回复隐藏「沉淀为知识」按钮防误沉淀。

## [0.1.16] - 2026-12-21

### Added
- **社区治理与协作基线补齐**：新增 `CODE_OF_CONDUCT.md`、`SUPPORT.md`、`.gitattributes`（LF 换行 + `linguist-generated=true`）、`.github/CODEOWNERS`、`.github/release.yml` 与 `docs/adr/template.md`；将 `.github/ISSUE_TEMPLATE/` 升级为结构化 YAML Issue Forms（`bug-report.yml`、`feature-request.yml`）。

### Changed
- **全量 GitHub Actions 工作流安全加固**：`ci.yml`、`release.yml`、`publish-mcp.yml` 与 `pages.yml` 统一补齐顶层最小 `permissions`、`concurrency`、`timeout-minutes` 与 `actions/checkout` 的 `persist-credentials: false`。
- **API 镜像非 root 运行**：`services/api/Dockerfile` 切换为系统非 root 用户 `appuser`（`uid/gid=10001`），并通过真实 `docker build` 与 `/api/v1/health` 冒烟实测。
- **规范文档升级**：全面完善 `docs/standards/ai-native-github-repo-standard.md`（20 份直接可用模板、OpenSSF / CNCF / Diátaxis / MADR / Immutable Releases 与本仓 `audit_repo.py` 97/100 实测记录）。

### Fixed
- **README 历史协议范围修正**：将 `README.md` 中的历史 MIT 版本说明修正为 `v0.1.0`–`v0.1.12`（与 `CHANGELOG.md` 对齐），并补齐社区文件导航入口。

## [0.1.15] - 2026-12-21

### Added
- **统一分页组件与知识库视口锁定布局**：新增 `TablePagination`（`apps/web/src/components/ui/TablePagination.tsx` + `paginationItems.ts`）并在 `KnowledgePage.tsx` 合并「文档列表」与「入库同步任务」为同卡 Tab 切换（桌面端视口锁定、表内细滚动条 `.kb-thin-scroll`、吸顶表头 `sticky`、底部分页栏常驻、每页 `10/20/50` 条切换、翻页自动回顶）；「入库同步任务」展示可读文档标题与所属知识库名称并支持直达文档。
- **统一二次确认弹窗组件**：新增 `ConfirmDialog`（`ConfirmProvider` + `useConfirm`，`role="alertdialog"`、默认聚焦取消按钮、支持 Escape/遮罩关闭），替换全站 6 处 `window.confirm`。

### Changed
- **Keycloak 会话续航与 RT 轮换**：调整 `ai-kb` Realm 默认会话策略（`accessTokenLifespan=600`、`ssoSessionIdleTimeout=86400`、`ssoSessionMaxLifespan=604800`、`revokeRefreshToken=True`、`refreshTokenMaxReuse=2`）；后端 `set_user_enabled(enabled=False)` 同步调用 `/logout` 立即踢出会话。
- **前端统一鉴权请求与 401 单飞静默续期**：抽离 `fetchWithAuth`（`apps/web/src/api/client.ts`）覆盖 `apiJson`、`streamQA` 及文件上传、回答反馈、导出 Skill 全部带鉴权请求；使用 `authRef` 稳定 `registerTokenRefresher` 注册。

### Fixed
- **知识库 Tab 偏移与滚动条裁切**：定高 Tab 栏、预拉取任务总数角标（独立 `jobsBadgeTotal` 避免状态筛选归零）、统一工具栏占位行实现切换 `0px` 偏移；补充 `html { scrollbar-gutter: stable; }`、窄屏响应式列隐藏、`loadJobs` `AbortController` 取消保护及末列 `pr-3` 内边距；默认目录名由 `未归档根目录` 简化为 `未分类`。

## [0.1.14] - 2026-12-21

### Added
- **生产首个租户与管理员幂等引导脚本**：新增 `scripts/bootstrap-prod-admin.py`（零硬编码密码、默认 `TENANT_ID=default`、关闭 Direct Access Grants、`tenant_id` 仅 admin 可见/可改、强制首次登录改密 `temporary=True`、支持 `--dry-run`），已在真实 Keycloak 26 + PostgreSQL 17 + OpenFGA 上连续两次幂等验收通过。

### Changed
- **Keycloak 与运维脚本默认值对齐**：`scripts/init-keycloak-realm.py`、`scripts/drain-authz-outbox.py` 与 `scripts/backfill-embeddings.py` 默认租户统一改为 `default`（支持环境变量覆盖）；`tenant_id` User Profile 属性权限收紧为 `view/edit: ["admin"]`。
- **发版工作流自动串联 MCP Registry 发布**：`release.yml` 在 `create-release` 完成后通过 `workflow_call` 直接调用 `publish-mcp.yml`（非预发布 Tag 自动同步官方 MCP Registry），并同步完善 `docs/deployment-routes-gcp.md`、`docs/releasing.md`、`AGENTS.md`、`README.md` 与 `SKILL.md`。

## [0.1.13] - 2026-12-21

### Fixed
- **知识胶囊导出 HTTP 500 修复**：修正 `GET /api/v1/workspace/projects/{project_id}/export-skill` 中 `document_chunks` 排序列名误用 `chunk_index` 为真实列名 `ordinal`，并通过真实 PostgreSQL 17 + OpenFGA 端到端下载验证（全链路读写 50/50 通过）。
- **MCP Registry 描述长度修正**：缩短 `server.json` `description` 至 93 字符，满足官方 MCP Registry `<= 100` 字符校验。

### Changed
- **开源协议切换为 Apache-2.0**：更新 `LICENSE` 为官方 Apache License 2.0 原文，新增 `NOTICE`，同步 `README.md`、`site/index.html` 与双 `SKILL.md` 声明（历史版本 `v0.1.0`–`v0.1.12` 发布时采用 MIT）。
- **官方 MCP Registry 自动发布与发版手册完善**：新增 `.github/workflows/publish-mcp.yml`（GitHub OIDC 无密钥 + `cosign verify-blob` 校验 `mcp-publisher v1.8.1`），并完善 `docs/releasing.md` 与 `AGENTS.md` 发版细则（`uv.lock` 防撞号、三端 OpenAPI 摘要与 SLSA 验签）。

## [0.1.12] - 2026-12-21

### Added
- **一键导出「知识胶囊」（`SKILL.md` zip Bundle）**：新增 `specs/skill-export/spec.md`、`GET /api/v1/workspace/projects/{project_id}/export-skill`（OpenFGA 项目与逐文档鉴权、发布可见性过滤、二次本地脱敏、无 `allowed-tools`、重名 slug 去重与审计日志 `workspace:export_skill`），并在知识库页增加 `导出 Skill` 按钮。
- **只读 A2A v1.0 Agent Card**：新增 `GET /.well-known/agent-card.json` 及 Caddy 开发/生产代理路由，复用现有 MCP 与 OIDC 鉴权。
- **固定 digest 开发容器**：新增 `.devcontainer/devcontainer.json`（锁定真实 `sha256` 基础镜像 digest，含 Node 22 / `uv` / `pnpm@latest`）。

### Fixed
- **OpenFGA 批量鉴权分片**：`OpenFGAAuthzClient.batch_check_documents` 按每批 `≤50` 分片调用 `/batch-check`，避免超过 OpenFGA 默认批量上限报错。
- **文档与索引对齐**：同步 `README.md`、`site/llms.txt`、`docs/plans/ai-native-3-phase-blueprint.md` 至 17 处版本门禁与 `52` 条 OpenAPI 路径，并补齐前端 Blob 回收延迟与单元测试。

## [0.1.11] - 2026-12-21

### Fixed
- **操作审计日志中文映射补全**：在 `GovernancePage.tsx` 补齐 `model:reindex`、`review:approve`、`review:reject`、`ingest:worker_failed`、`ingest:update_acl`、`ingest:delete` 审计动作与 `embedding_index`、`ingest_job` 资源类型中文标签，消除全量审核中发现的英文原码。
- **统计看板口径与悬停名称修正**：在 `AnalyticsPage.tsx` 按维度区分首张 KPI 卡片文案（`by_status` 明确提示含已忽略/已删除记录），并将长名称省略移至 `yAxis.axisLabel.formatter`，确保鼠标悬停 Tooltip 展示完整名称。
- **证据抽屉无障碍与版本标识**：在 `ChatPage.tsx` 与 `api/client.ts` 补齐关闭按钮 `aria-label="关闭证据抽屉"`、`Citation.document_version?: number` 类型声明及抽屉头部 `vN` 版本徽章。

## [0.1.10] - 2026-12-21

### AI 原生生态与供应链信任加固
- **上下文入口与索引层**：新增薄壳 `CLAUDE.md`（`@AGENTS.md`）、`.github/copilot-instructions.md`、`site/llms.txt`（随 GitHub Pages 发布，线上 `HTTP 200`）；新增可复用的 `docs/standards/ai-native-github-repo-standard.md` 与 `docs/plans/ai-native-3-phase-blueprint.md`。
- **双 Agent Skills 与极简 CLI**：新增纯查询只读 Skill `skills/ai-kb-query/SKILL.md`（`npx skills add --list` 实测双 Skill 识别）与零第三方重依赖 `scripts/aikb_cli.py`（`ready` / `projects` / `search` 输出统一 JSON）。
- **MCP Registry 与供应链来源证明**：新增 `server.json`（基于官方 `2025-12-11` schema，`streamable-http`）；`.github/workflows/release.yml` 接入 `anchore/sbom-action@v0`（SPDX）+ `actions/attest-build-provenance@v1` + `actions/attest@v4` 无密钥来源证明；`scripts/check-version-sync.py` 扩展至 **17 处**强校验。

## [0.1.9] - 2026-12-21

### Agent Skill 与文档门户完善
- **新增标准 Agent Skill（`skills/ai-knowledge-platform/SKILL.md`）**：遵循 `agentskills.io` 开放规范与安全最小权限原则，支持 `npx skills add guyue55/ai-knowledge-platform` 一键发现及发链接直用，涵盖部署、`/api/v1/ready` 校验、4 个只读 MCP 工具、通用推送 API 与三库回档演练。
- **版本一致性门禁扩展至 15 处**：`scripts/check-version-sync.py` 纳入 `SKILL.md` 的 `metadata.version` 与 `APP_VERSION=...` 强校验。
- **说明与门户文档同步**：更新 `README.md`、`site/index.html`、`AGENTS.md` 与 `docs/deployment-routes-gcp.md`（修正 `17 处 FORCE RLS`、`0001–0013`、补充 `SKILL.md` 入口与 `gen-prod-env.sh` 推荐步骤）。

## [0.1.8] - 2026-12-21

### 并发一致性与多协议问答加固
- **ACL 并发迁移防覆盖**：`PgKnowledgeRepository` 新增 `get_document_location()`，`PUT /api/v1/ingest/{source}/{id}/acl` 在 OpenFGA 同步前后双回读 PG 最新归属；若已被更新迁移超车则直接返回 `409 Conflict` 且**禁止旧请求执行迟到补偿写回**（消除三请求并发把 `C` 覆盖回 `B` 的问题）。
- **段落级引用三元组强校验**：`_is_citation_valid` 强制要求携带 `chunk_id` 并匹配 `(document_id, expected_ver)`，缺 `chunk_id` 时即使携带当前 `document_version` 也 fail-closed 遮蔽。
- **全协议流终态校验与 Responses 多轮历史**：`model_client.py` 补充 OpenAI Responses `max_output_tokens: 2048` 并完整传递多轮 `input` 历史数组；统一识别 Responses `status="incomplete"`、Anthropic `stop_reason="max_tokens"`、Chat Completions `finish_reason="length"`、无终止帧 EOF 与仅推理无正文；SSE `done` 透传 `truncated`，前端展示黄色提示且禁止将半截回答作为完整结论持久化至会话历史。

## [0.1.7] - 2026-12-20

### 一致性、权限对账与体验修复
- **OpenFGA 幂等写入与 ACL 迁移重试对账**：`write_document_tuples` 启用 `on_duplicate: "ignore"`，消除正常增量更新重复写入报错；新增 `sync_document_tuples`（`HIGHER_CONSISTENCY` 回读 + 清理过期关系 + 补齐目标关系）消除失败重试假成功；统一 `runtime.py`、`credentials.py`、`ingest/service.py` 默认与校验动作名为 `update_acl`（兼容历史 `"acl"` 凭据）。
- **引用来源统一强校验**：`_filter_published_documents` 补 `d.superseded_by IS NULL`（与 RAG 召回一致）；`_load_chunk_versions` 改为返回 `(document_id, document_version)`，新旧引用只要带 `chunk_id` 均核对切片归属、生效状态与当前版本（无法确定或跨文档伪造一律 fail-closed）。
- **导入弹窗草稿与目标知识库保护**：`KnowledgeImportModal` 打开时无正文草稿且无待处理文件（`pending`/`uploading`/`error`）则默认跟随左侧选中知识库，并去掉空 `projectId` 伪草稿持久化；存在待上传/失败文件时保留原目标知识库。
- **`/api/v1/ready` 与评测门禁收紧**：复用共享 `parse_openfga_preshared_key()`，缺 `DATABASE_URL` 或 OpenFGA 任一项配置（含 PSK）、迁移滞后或 `store`/`model` 不可达均返回 `503 degraded`；`run_seed_evals.py` 支持令牌注入，缺标注或全拒答不再误印通过。
- **AI 问答台与看板体验优化**：将 3 处回答生成 `max_tokens` 从 `800` 提至 `2048`；流式生成期间隐藏底部操作栏与重复进度文案；右侧「原文溯源证据」改用 `<SimpleMarkdown>` 渲染；统计看板补充 `Top 15` 提示；`deferred-heavy-items.md` 与 `AGENTS.md` 建立暂缓项及试点待办统一入口。

## [0.1.6] - 2026-12-20

### 一致性、就绪探测与灾备加固
- **PG 顾问锁与同时间戳删除优先**：`upsert_and_index` 与 `delete_document` 均按 `(tenant_id, source_system, external_id)` 加事务级 `pg_advisory_xact_lock` 串行化并发首次删除与晚到入库；同时间戳 `deleted` 状态下拦回晚到事件（`skipped_stale`）；`expected_version` 校验下沉至持锁事务内（冲突返 `409`）。
- **统一有效目录归属**：普通外部 `upsert` 保留文档既有 `folder_id`，并同步用于 `DocumentChunk.folder_id`、`AuthzOutbox.payload["folder_id"]` 及同步/异步 OpenFGA 关系写入，消除文档/切片/授权目录分叉。
- **细粒度引用版本校验与历史策略统一**：`/query` 与 `/stream` 均按统一规则由服务端重建 `history`（无 `session_id` 时丢弃客户端 `assistant` 消息）；`citations` 写入 `document_version`，历史读回与模型上下文共同校验 OpenFGA 权限、`active` 状态、当前审核门禁及引用版本号一致性（版本被替代或下线即整条遮蔽）。
- **审核分页状态修复**：`ReviewPage` 将「加载更多」按钮移出列表非空分支，补齐 `loadGenRef` 响应代次守卫，并在切换 `filter`/`refresh` 时重置 `loadingMore` 避免按钮卡死。
- **就绪探测与三库完整回档对账**：新增 `GET /api/v1/ready` 依赖就绪端点（核对 PG 连通性、`alembic_version` 与 OpenFGA store 可达性，异常返 `503`），与存活端点 `/api/v1/health` 解耦；`backup-and-restore-drill.sh` 使用唯一 `RUN_ID` 隔离并对 `app_db`、`openfga_db`、`keycloak_db` 全部执行 RustFS 回拉、临时库真实 `psql` 回档及表数/关键行对账（本地实测 `RTO=3s`）。

## [0.1.5] - 2026-12-20

### 一致性与灾备加固
- **首次删除墓碑表（`0013_ingest_tombstones`）**：新增强制 RLS 的 `public.ingest_tombstones` 表（`FORCE RLS` 总数升至 **17**），首次删除时持久化墓碑并在首次 `upsert` 前拦截晚到的旧入库事件（返回 `skipped_stale_deleted`）。
- **分离本地编辑与上游事件时钟**：Wiki 编辑与历史版本恢复传入 `preserve_source_clock=True`，避免覆盖 `source_updated_at` 导致合法上游事件被误判过时。
- **审核列表游标分页**：`GET /api/v1/reviews` 新增向后兼容的 `cursor` 与 `limit`（返回 `next_cursor`、`has_more`，非法游标返 `400`），同步更新 `OpenAPI` 契约。
- **列表发布可见性与三库备份校验**：Web 文档列表补齐 `pending`/`rejected` 当前候选版本过滤；`backup-and-restore-drill.sh` 修复 `TS` 顺序并将 `app_db`、`openfga_db`、`keycloak_db` 全部上传 RustFS 通过 SHA256 回拉校验。

## [0.1.4] - 2026-12-20

### 安全与一致性加固
- **审核发布竞态闭合**：`approve_review` 与 `reject_review` 锁外执行 OpenFGA 鉴权、事务内对 `KnowledgeReview` 与 `Document` 加 `FOR UPDATE` 行锁，锁定终态（`approved ↔ rejected` 返回 `409`），拦截已删除/失活候选审批并防止误替代有效旧文档。
- **审核列表前置过滤与仅目录权限修复**：`list_reviews` 改用 `or_()` 动态组合容器条件（修复仅目录权限 `500 TypeError`），在 `LIMIT 50` 前先按可见容器与 `review_status` 过滤；`ReviewPage` 切换状态时透传后端筛选。
- **权限与撤权全入口收口**：Web 详情与 MCP 直读补齐 `pending`/`rejected` 当前候选版本审核门禁；历史回答任一引用失效即整条遮蔽；问答续问传 `session_id` 时由服务端按当下 OpenFGA 权限重建并过滤 `history`。
- **外部入库与数据一致性**：M2M `upsert` 禁止静默跨项目改写归属，`update_acl` 与 `delete` 校验源项目权限；同步入库对齐异步 Worker 的 `distill` 标题与 `provenance` 脱敏；跨库移动改为先 DB 后 OpenFGA（失败自动回滚）；成员移除同步撤销直授目录关系；统一 Web/MCP 活跃统计口径与独立 `COUNT(*)`；向量重建限定活跃当前版本并按 `rowcount` 计数。
- **生产部署与运维加固**：`docker-compose.prod.yml` 补齐 `RUSTFS_*`、`KEYCLOAK_*`、`MODEL_CONFIG_ENCRYPTION_KEY`、`agentgateway` 生产配置挂载与 `depends_on: rustfs`；新增 `scripts/gen-prod-env.sh`（修复 macOS UTF-8 变量展开）；`api`/`web` Dockerfile 增加 `HEALTHCHECK`；`backup-and-restore-drill.sh` 使用随机临时库名并导出附属库。

## [0.1.3] - 2026-12-20

### 优化与修复
- **Keycloak 26 中文品牌登录主题（`ai-kb`）**：新增原生 `keycloak.v2` 子主题（零第三方依赖、零 `.ftl` 覆盖，版本化样式 `ai-kb-v3.css` 规避 30 天强缓存），统一圆角白底卡片、40px 等高输入与眼睛按钮、单层聚焦/错误红框、全中文文案，并收敛为仅保留简体中文（移除冗余语言切换下拉）。
- **知识库表格响应式与计数稳定性**：移除文档表固定 `min-w-[680px]`，在窄屏自动隐藏次要 `来源 / 模式`（`xl:`）与 `权威层级`（`sm:`）列，解决 `1280×800` 与 `768×900` 下的 `操作` 列裁切；修正 `group-focus-within/actions` 避免点击选中知识库时隐藏 `doc_count` 角标。
- **协作与发版规范**：在 `AGENTS.md` 固化标准 SemVer 发版 6 步流程、本地 `uvicorn` 无代理启动提示与 Keycloak 主题缓存注意事项。

## [0.1.2] - 2026-12-20

### 安全与规则闭合
- **审核驳回与权威升格门禁**：词法与向量双路召回排除 `kr.status IN ('pending', 'rejected') AND kr.candidate_generation = d.current_version`；驳回接口返回并审计 `blocked_version`；禁止普通编辑者绕过审核直接升格文档权威层级（`403`）。
- **历史会话撤权再校验**：`GET /api/v1/qa/sessions/{id}/messages` 读取时通过 OpenFGA 批量复核引用权限（部分撤权过滤引用，全部撤权隐藏正文并标 `redacted: true`）；前端追问自动排除 `redacted` 消息。
- **在线编辑乐观锁**：`PATCH /api/v1/workspace/documents/{id}` 支持 `expected_version` 校验，并发冲突返回 `409 Conflict`；Wiki 编辑页保留草稿并提示冲突。
- **生产编排加固**：`infra/docker-compose.prod.yml` 强制指定固定 `APP_VERSION`（消除 `:latest`）、透传 `PUBLIC_DOMAIN` 并统一为完整 Origin（修复 `OIDC_ISSUER` 双协议头），移除 `Caddyfile.prod` 悬空 `/connection/*` 路由。

### 交互与体验升级
- **AI 问答台升级**：SSE 流式新增真实阶段 `status`（含 `duration_ms` 与去重可点击 `sources` 证据芯片）、真实 `reasoning_content` 零伪造透传、可折叠进度条与耗时拆分；顶栏精简为固定宽度 `[知识库范围] · [历史会话浮层] · [+ 新对话]`（支持搜索、行内重命名与删除，重命名失败保留编辑态，切换会话补齐 `AbortController`）；越界预设问题补充 `拒答示例` 角标。
- **全站切换稳定性**：消除 `KnowledgePage`（文档表与入库任务表）、`ReviewPage`、`CredentialsPanel`、`TenantMembersPanel` 刷新/筛选时的整表卸载塌缩闪烁，补齐 `AbortController`、`foldersCache`、`tabular-nums` 与 `doc_count` 实时刷新。
- **OIDC 登录态完善**：开启 `automaticSilentRenew: true`，监听 `401` / `addAccessTokenExpired` / `addSilentRenewError` 在顶部提示一键「重新登录」；新增 `autoSigninGuard`（7 道防死循环/防幽灵回跳守卫）实现受保护页未登录自动跳登录并精确回跳。

### 工程与评测
- 将 11 项前端单元测试（`pnpm test`）接入 `ci.yml`、`release.yml` 与 `verify-all.sh`。
- 区分多证据 `Recall@K` 与 `Hit@K` 计算口径（`evals/runners/run_retrieval_ab.py`）。

## [0.1.1] - 2026-12-20

### 变更
- **GitHub Pages 免费自动部署**：新增 `.github/workflows/pages.yml` 与 `site/` 静态门户，自动托管项目首页及交互式 OpenAPI 文档（`apps/web/openapi.json`）。
- **GHCR 部署编排增强**：`infra/docker-compose.prod.yml` 为 `api`、`taskiq-worker` 与 `web` 增加 `image: ghcr.io/guyue55/ai-knowledge-platform/{api,web}:${APP_VERSION:-latest}`（保留 `build:` 回退）。
- **CI / Release 工具链升级**：升级 `actions/checkout@v7`、`actions/setup-node@v7`、`astral-sh/setup-uv@v7`、`pnpm/action-setup@v6`，消除 Node.js 20 弃用警告。
- **仓库元数据**：补齐 GitHub Homepage、11 个 Topics 及 `Release` / `Docs` 徽章。

## [0.1.0] - 2026-12-20

首个公开基准版本，完整跑通企业级 AI-Native 多租户知识库、确定性分析、权限治理与开源工程化闭环。

### 新增
- **基础设施与多租户隔离底座**：Docker Compose v2 同构底座（默认 9 个核心服务，共 20 个服务定义按 Profile 启停），PostgreSQL 17 + `pgvector/pg_bigm` + Alembic `0001`–`0012` 共 16 处 `FORCE ROW LEVEL SECURITY`，OpenFGA 两段式权限过滤与 Keycloak OIDC 认证。
- **分栏式知识库工作台**：`文档与空间` Master–Detail 左右分栏、知识库文档计数角标（`doc_count`）、纵向目录树、移动文档弹窗（支持目标目录）、统一知识导入弹窗（草稿自动保存、拖拽上传、自动识别模式、选填标题自动提炼）。
- **轻量统一文档解析与 OCR 热配置**：复用 `markitdown[docx]`、`pdfplumber`、`beautifulsoup4`、`markdownify` 与编码识别，异步线程池隔离解析并检测扫描页；支持在 Web 模型配置页热配置可选的外部 MinerU OCR 服务（重型本地 Docling / MinerU 镜像已按需暂缓，见 `docs/plans/deferred-heavy-items.md`）。
- **平台成员与治理能力**：Keycloak Admin API 集成（Web 建号、重置密码、启停同步）、运行时拦截已禁用成员（`403`）、移出空间级联撤销项目权限、M2M 哈希接入凭据管理、操作审计日志中文化、管理员全空间反馈汇总与需改进筛选、Wiki 权威层级修改 / 历史版本恢复 / Markdown 导出。
- **开源与工程化配置**：`MIT` 许可证、`SECURITY.md`、`CONTRIBUTING.md`、`.github/dependabot.yml`、Issue/PR 模板、GitHub Actions `CI`（后端 Ruff / pytest / Alembic 16 处 RLS / Cube Fail-Closed + 前端 Typecheck / Build）与 `Release` 发布工作流。

### 已知限制
- `services/ingestion/Dockerfile` 依赖重型 `docling`，当前自动发布流水线仅构建并推送轻量的 `api` 与 `web` 容器镜像至 GHCR。
- 本地开发示例配置（`infra/.env.example` 与 `scripts/init-keycloak-realm.py`）中的密码仅用于本地联调，生产部署前必须全部替换。
