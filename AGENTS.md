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
