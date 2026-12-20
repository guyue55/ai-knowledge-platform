# AI知识库 — 仓库工程与协作契约 (`AGENTS.md`)

> 所有工程师与 AI Coding Agent 在本仓库开展设计、编码或运维前，必须先阅读本文件与 `docs/architecture/` 下的架构基准文档。

## 1. 权威文档索引
- **唯一拍板实施蓝图（立项必读）**：[docs/architecture/唯一拍板实施蓝图.md](docs/architecture/唯一拍板实施蓝图.md)
- AI 知识引擎与分析栈选型：[docs/architecture/企业级AI-Native-Web标准知识架构与开源选型指南.md](docs/architecture/企业级AI-Native-Web标准知识架构与开源选型指南.md)
- 非 AI 基础设施开源选型：[docs/architecture/企业级AI-Native-Web基础设施开源选型指南.md](docs/architecture/企业级AI-Native-Web基础设施开源选型指南.md)
- 核查修正、CVE 安全基线与资源门槛：[docs/architecture/架构核查报告与自研边界再压缩指南.md](docs/architecture/架构核查报告与自研边界再压缩指南.md)
- 知识沉淀、使用与架构持续迭代规范：[docs/architecture/知识沉淀使用与架构持续迭代规范.md](docs/architecture/知识沉淀使用与架构持续迭代规范.md)
- 全栈版本锁定与 Docker 镜像部署：[docs/architecture/全栈版本锁定与Docker部署指南.md](docs/architecture/全栈版本锁定与Docker部署指南.md)
- 行业标杆对比与生产级韧性补强：[docs/architecture/行业标杆对比与生产级韧性补强方案.md](docs/architecture/行业标杆对比与生产级韧性补强方案.md)
- 多租户安全防御与增量入库管道：[docs/architecture/多租户安全纵深防御与增量入库管道设计.md](docs/architecture/多租户安全纵深防御与增量入库管道设计.md)
- Web 前端选型与组装式 UI 架构：[docs/architecture/Web前端选型与组装式UI架构指南.md](docs/architecture/Web前端选型与组装式UI架构指南.md)
- 项目目录结构与模块边界规范：[docs/architecture/项目目录结构与模块边界规范.md](docs/architecture/项目目录结构与模块边界规范.md)
- MVP 分阶段开发实施计划：[docs/plans/2026-12-17-mvp-implementation-plan.md](docs/plans/2026-12-17-mvp-implementation-plan.md)
- 通用推送入库 API 规格：[specs/universal-ingestion-api/requirements.md](specs/universal-ingestion-api/requirements.md)
- 知识库管理与通用化计划：[docs/plans/knowledge-library-management.md](docs/plans/knowledge-library-management.md)
- 暂缓重型项待办与资源评估：[docs/plans/deferred-heavy-items.md](docs/plans/deferred-heavy-items.md)

## 2. 不可违反的架构红线
1. **开源协议红线**：核心服务端代码与闭源分发链路仅允许集成 **MIT / Apache-2.0 / BSD / PostgreSQL License** 依赖；严禁混编 `AGPL-3.0` / `GPL-3.0`（如 `OpenViking` 服务端核心、`ParadeDB`、`Permify`、`Docmost`、`Garage`、`Unleash v8+`、`NocoBase`），严禁将 `ELv2`/`BSL 1.1` 组件转售为托管服务。
2. **安全基线版本**：`Keycloak >= v26.7.2`、`Better Auth >= v1.6.5`；任何容器镜像严禁使用 `:latest` 浮动标签，必须锁定版本或 SHA256 Digest。
3. **权限隔离与连接池铁律**：OpenFGA **项目默认私密**且必须启用服务端鉴权并固定 `store_id + authorization_model_id`（首期按项目/文件夹容器授权：检索粗筛必须同时覆盖可见 `project_id` 与直授文件夹的**整棵可继承子树**确保不漏召回，最终输出逐项经 `BatchCheck` 裁决，且数据库复合外键与服务端写入须强约束 `folder.parent` 与 `document.folder` 同租户同项目归属）；`require_verified_user` 必须实时校验 `public.tenant_members.status`（`disabled` 立即返回 `403`），移出成员须级联撤销该空间全部项目关系，`KeycloakAdminClient` 仅放后端并强校验目标账号 `tenant_id` 归属（禁止在 DB 事务内执行 Keycloak/OpenFGA 外部 HTTP）；PostgreSQL 各服务使用独立 `NOSUPERUSER NOBYPASSRLS` 角色且收回数据库级 `PUBLIC CONNECT`（`app_runtime` 无 `CREATE` 权限，审计表独立于 `audit` schema 仅授追加与只读，`cube_readonly` 仅限 `analytics` schema 只读）；PgBouncer 事务池模式下**严禁使用会话级 `SET`**，必须用 `SET LOCAL` / `set_config(..., true)` + `FORCE ROW LEVEL SECURITY`。
4. **防间接提示词注入铁律**：解析不可信外部正文/网页的 LLM 必须剥夺工具调用权限；`tenant_id`/`user_id` 等敏感工具参数必须由后端/网关从 Token 强制钉死覆盖，严禁信任模型传入值。
5. **计算与防幻觉铁律**：统计、聚合、同比、趋势分析必须通过 `Cube` / `DuckDB` + `SQLGlot`（AST 校验只读与 `tenant_id` 条件）+ 隔离沙箱（`OpenSandbox` / `gVisor`）确定性计算，禁止大模型心算。
6. **通用入库与知识自进化护栏**：平台只暴露源无关的通用推送入库 API（`POST /api/v1/ingest`），严禁在核心知识库内硬编码具体业务系统的专属渠道代码；过程性低信噪比记录（`ingest_mode=distill`）必须经 `Presidio` 脱敏、质量门禁（无有效结论直接 `discard`）与冲突检测，高影响或与权威条目冲突的候选知识必须经审核台确认后方可进入正式真相层。工作台交互入库（`/api/v1/workspace/ingest` 与 `/ingest-file`）默认使用 `ingest_mode=auto`，`title` 选填并支持确定性自动提炼。
7. **文档解析复用边界**：文档解析统一走 `services/api/src/api/domains/ingest/parser.py` 薄适配层，复用成熟开源库（`markitdown[docx]`、`pdfplumber`、`beautifulsoup4` + `markdownify`、`charset_normalizer`），严禁自研格式解析轮子或将 `torch`/`transformers` 等重型框架塞入主 API 进程。PDF 扫描页采用「图片面积占比 ≥ 0.5 或可见字符 < 10」判定，全扫描件显式拒绝、混合 PDF 返回告警；扫描 PDF/图片 OCR 通过 `tenant_model_configs` 的 `ocr` 项（迁移 `0012_ocr_model_type`，Web 热配置）或 `MINERU_API_URL` 按需外挂 `MinerU` 服务，未配置时严格 fail-closed 返回 422；跨页复杂表格在具备真实样本前按 [deferred-heavy-items.md](docs/plans/deferred-heavy-items.md) 暂缓，后续按需对比 `MinerU` API、独立 `RapidOCR`/`Docling` 或 `WeKnora DocReader`。

## 3. 迭代与开发工作流（Spec-Driven + Eval-Driven）
- **重要选型变更**：必须在 `docs/adr/` 新增或更新 ADR 记录原因与边界，不得静默推翻既有架构。
- **新功能开发**：先在 `specs/<feature>/` 沉淀 `requirements.md` 与 `validation.md`，再拆解任务实现并对照验收。
- **检索与 Prompt 迭代**：任何切片、模型或检索链路调整，必须通过 `evals/` 黄金评测集（Ragas / DeepEval）回归校验，确认无准确率与忠实度退化后方可合入。
- **依赖与前端约定**：Python 依赖安装/锁文件更新优先使用阿里云源（`--index-url https://mirrors.aliyun.com/pypi/simple/`）；前端枚举状态文案统一走 `apps/web/src/api/documentLabels.ts`，`<select>` 样式受 `apps/web/src/index.css` 全局右侧留白、`::picker-icon` 隐藏与 `inline-flex` 垂直居中保护，弹窗需支持 `Escape` 关闭与防误关，禁止宣传后端尚未启用的解析能力。
- **Git 提交规范**：提交信息使用中文，格式 `type(scope): 中文说明`，提交前至少运行 `git diff --check`。

## 4. 标准发版与发布流程（SemVer）
详细说明见 [docs/releasing.md](docs/releasing.md)。用户要求“发布 / 发版”时，必须严格按以下顺序执行与核验：

1. **前置确认**：确认位于最新 `main`、工作区干净（`git status --short`），并确认目标版本号 `X.Y.Z`（不强制覆盖已发布的公开 Tag）。
2. **同步更新全部版本声明（共 5 处 + 2 份锁文件）**：
   - 5 处声明：`services/api/pyproject.toml`、`services/ingestion/pyproject.toml`、`packages/shared-py/pyproject.toml`、`apps/web/package.json`、`services/api/src/api/main.py`（`FastAPI(..., version="...")`）。
   - 2 份锁文件中的本地 editable 包版本号（防 `uv sync --frozen` 失败）：`services/api/uv.lock`（`api-orchestrator`、`shared-py`）、`services/ingestion/uv.lock`（`ingestion-worker`、`shared-py`）。
3. **更新日志与文档门户**：
   - 更新 [CHANGELOG.md](CHANGELOG.md)，在 `[Unreleased]` 下新增 `[X.Y.Z] - YYYY-MM-DD` 章节（必须与真实提交对齐，不编造变更）；
   - 更新 [site/index.html](site/index.html) 中的 `Release vX.Y.Z` 徽章、Release 链接与 `docker pull ...:X.Y.Z` 命令。
4. **本地发版前门禁**：
   - `python3 scripts/check-version-sync.py --tag vX.Y.Z`（须输出 `VERSION_SYNC_OK`）；
   - `(cd services/api && uv lock --check --offline)` 与 `(cd services/ingestion && uv lock --check --offline)`；
   - `git diff --check`；涉及代码变更时须同步通过 `./scripts/verify-all.sh`（后端 Ruff/pytest/16 处 RLS + 前端 `pnpm test`/`typecheck`/`build`）。
5. **提交、打附注 Tag 并推送**：
   - `git commit -m "chore(release): 发布 vX.Y.Z 版本并同步本地包锁文件版本号"`；
   - `git tag -a vX.Y.Z -m "Release vX.Y.Z"`；
   - `git push origin main && git push origin vX.Y.Z`。
6. **远端全链路验收**：
   - 等待并确认 GitHub Actions `Release`（`verify` + `publish-images` `api`/`web` + `create-release`）、`CI` 与 `Deploy Docs Portal (GitHub Pages)` 全部 `success`；
   - 实测 `https://guyue55.github.io/ai-knowledge-platform/` 返回 `HTTP 200` 且已显示 `Release vX.Y.Z`；
   - 交付时注明未做项（如 `services/ingestion` 重型 `docling` 镜像未自动构建、GHCR 包可见性需确认 Public）。

- **本地开发重启注意**：在沙箱内重启本地 `uvicorn` 可能注入 `HTTP_PROXY`，导致 `PyJWKClient` 请求 `127.0.0.1:8081` 报 `400` / 全站 `401`；启动时须排除代理（或设 `NO_PROXY=127.0.0.1,localhost`）。
- **Keycloak 主题静态资源缓存**：`keycloak` 在 `start` 生产模式下对 CSS 下发 `max-age=2592000`（30 天强缓存），修改 `infra/keycloak/themes/ai-kb/` CSS 后须版本化文件名（如 `ai-kb-v3.css`）并重启 `keycloak` 容器生效。
