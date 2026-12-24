# GitHub 项目标准与 AI 原生最佳实践规范

> 更新日期：2026-12-21 · 提炼基线：`ai-knowledge-platform @ v0.1.15` · 融合标准：GitHub Community Health Files、OpenSSF Scorecard & Best Practices Badge、Immutable Releases、Conventional Commits、SemVer、Keep a Changelog、Diátaxis、MADR、SPDX/REUSE/Apache-2.0、`pre-commit`、`agentskills.io`、`llms.txt`/`llms-full.txt`、MCP Registry `server.json`、A2A、SLSA v1 / Sigstore。
>
> 目标：作为任何新建或存量 GitHub 项目的**总纲与可复制模板**——从全局架构到单文件格式，从社区治理到 AI 分发与供应链信任，实现**人可读、AI 可懂、可发现、可调用、可验证、可信任**。

---

## 一、顶层定位与 6 层全景架构

现代 GitHub 项目面向两类一等公民：**人类开发者/用户** 与 **AI Agent**。在传统「社区健康 + CI/CD + 安全」基础上，按 6 层组织：

| 层级 | 核心产物 | 职责（解决什么问题） | 加载 / 使用方式 |
| :--- | :--- | :--- | :--- |
| **1. 上下文入口层** | `AGENTS.md` · `CLAUDE.md` · `.github/copilot-instructions.md` · `.cursor/rules/*.mdc` · `site/llms.txt` | 让所有 AI Coding Agent 快速掌握架构红线、命令、目录与文档索引，避免塞爆上下文。 | `AGENTS.md` 为单一权威源（SSOT）；其余入口仅做薄壳引用或路径级规则过滤。 |
| **2. 能力分发层** | `skills/<name>/SKILL.md`（支持多技能矩阵：部署运维 + 只读查询） | 遵循 [agentskills.io](https://agentskills.io) 开放标准：发链接即可让 AI 按步骤部署/使用，或通过 `npx skills add <owner/repo>` 一键安装。 | 渐进式披露：启动只读 `name` + `description`，命中意图再读正文，按需读附属文件。 |
| **3. 协议与发现层** | `openapi.json` · `/.well-known/mcp/server-card.json` · MCP `server.json` · A2A `/.well-known/agent-card.json` | 让外部 Agent / 目录自动发现接口、工具、认证方式与能力，免去人工读长文档。 | 静态托管在 GitHub Pages 或服务端 `/.well-known/` 端点；官方 MCP Registry 通过 CI 无密钥同步。 |
| **4. 零摩擦执行层** | `.devcontainer/devcontainer.json` · `Makefile`/`Justfile` · `CLI --json` · 幂等引导脚本 | 让人和 AI 共用一致的隔离运行环境，减少环境漂移与人工交互阻塞。 | 基础镜像固定 `sha256` digest；引导/运维脚本支持 `--dry-run`、无硬编码密码与幂等重跑。 |
| **5. 可验证质量层** | `evals/` 黄金评测集 + CI 门禁 + 负例回归 + 三端 OpenAPI 摘要核对 | 把「正确性、忠实度、拒答、权限隔离、契约一致」做成可复跑证据。 | 区分「结构校验」「安全硬门禁」「有标注召回/质量分」；缺标注必须标记 `unscorable`。 |
| **6. 供应链信任层** | `LICENSE` / `NOTICE` · `SECURITY.md` · Dependabot · Rulesets · Secret Scanning · SPDX SBOM · SLSA v1 Provenance · `cosign` | 证明源码、依赖、容器镜像与下载工具来自受审 CI 工作流，未被投毒或篡改。 | GitHub Actions OIDC 无密钥签发与验签（`gh attestation verify`）；发布物固定 SemVer Tag / Digest。 |

> **分工口诀**：`README.md` 面向**人类首屏了解与上手**；`AGENTS.md` 管**仓库内部协作规矩**；`SKILL.md` 管**对外可分发的使用/部署/查询手册**；`MCP` 管**实时工具与数据协议**；`A2A` 管**只读跨 Agent 能力卡片**；`llms.txt` 管**文档站点机器可读索引**。

---

## 二、标准仓库全景目录结构（从根到子目录）

```text
<your-repo>/
├── README.md                        # 首屏总览：定位、徽章、特性、截图、快速开始、Skill/MCP 入口
├── LICENSE                          # 必须放根目录（推荐 Apache-2.0，商用与专利授权清晰）
├── NOTICE                           # Apache-2.0 版权与归属声明
├── LICENSES/ · REUSE.toml           # 可选（严格合规项目）：FSFE REUSE 机器可读版权与 SPDX 声明
├── CITATION.cff                     # 可选（研究/工具型项目）：GitHub 自动显示引用按钮与 Zenodo DOI
├── GOVERNANCE.md                    # 可选（多组织开源项目）：决策机制、角色晋升与冲突处理
├── MAINTAINERS.md                   # 可选：活跃/荣誉维护者名单、GitHub handle 与职责范围
├── DEPRECATION.md                   # 可选：API/功能弃用周期、运行时告警与迁移政策
├── CONTRIBUTING.md                  # 贡献指南：环境准备、分支、提交规范、测试与 PR 要求
├── CODE_OF_CONDUCT.md               # 社区行为准则（开源多外部协作者项目强烈建议）
├── SUPPORT.md                       # 用户求助渠道（GitHub 新建 Issue 时自动展示）
├── SECURITY.md                      # 漏洞私密上报渠道与安全边界（严禁在公开 Issue 报 0-day）
├── CHANGELOG.md                     # Keep a Changelog 格式，与发布 Tag 联动强校验
├── AGENTS.md                        # AI 内部协作单一权威源（SSOT）
├── CLAUDE.md                        # 薄壳引用：@AGENTS.md（禁止复制粘贴）
├── .editorconfig                    # 跨编辑器编码/换行/缩进规范
├── .gitattributes                   # 统一换行符与 linguist-generated（折叠锁文件/生成物 PR diff）
├── .pre-commit-config.yaml          # 本地提交前钩子（空白/YAML/大文件/密钥/lint，与 CI 共用）
├── .gitignore                       # 提前拦截 .env、私有数据、缓存与构建产物
├── .dockerignore                    # 控制 Docker 构建上下文体积与防止敏感文件打入镜像
├── server.json                      # 官方 MCP Registry 声明（2025-12-11 schema）
├── .devcontainer/
│   └── devcontainer.json            # 固定 sha256 digest 的隔离开发容器
├── .github/
│   ├── CODEOWNERS                   # 自动分配 PR 评审人（推荐团队 handle）
│   ├── FUNDING.yml                  # 可选：赞助按钮配置（GitHub Sponsors / Open Collective 等）
│   ├── release.yml                  # 可选：自动生成 Release Notes 的分类与排除标签配置
│   ├── copilot-instructions.md      # 薄壳引用 AGENTS.md
│   ├── dependabot.yml               # 自动依赖更新（github-actions / 语言包管理器，建议分组防刷屏）
│   ├── PULL_REQUEST_TEMPLATE.md     # PR 模板（变更说明、类型、测试证据、检查项）
│   ├── ISSUE_TEMPLATE/              # 推荐 YAML Issue Forms（强制必填项），兼容 Markdown 模板
│   │   ├── bug-report.yml
│   │   └── feature-request.yml
│   └── workflows/
│       ├── ci.yml                   # 常规 lint / 类型检查 / 单测 / 版本同步门禁
│       ├── pages.yml                # GitHub Pages 静态文档门户 + openapi.json + llms.txt
│       ├── release.yml              # verify → 构建推送镜像 + SBOM + SLSA → Release → workflow_call
│       └── publish-mcp.yml          # workflow_call / workflow_dispatch 无密钥发布 MCP Registry
├── apps/ · services/ · packages/    # 多端/多服务 Monorepo 分层（小项目可按 src/ 简化）
├── skills/
│   ├── <repo-name>/SKILL.md         # 面向部署/运维/集成（name 必须等于父目录名）
│   └── <repo-query>/SKILL.md        # 可选：面向纯使用者的只读查询 Skill
├── specs/                           # 关键对外能力与接口规格说明书（如 skill-export/spec.md）
├── evals/                           # 可选（AI/RAG 必选）：黄金评测集与评分运行器
├── site/
│   ├── index.html                   # GitHub Pages 静态门户
│   ├── api.html                     # 交互式 OpenAPI 文档页
│   ├── llms.txt                     # 面向 LLM 的轻量 Markdown 文档索引
│   └── llms-full.txt                # 可选：单文件全文汇总，便于 LLM 一次拉取完整上下文
├── scripts/
│   ├── check-version-sync.py        # 统一强校验清单、锁文件、门户、双 SKILL.md、server.json 与 CHANGELOG
│   ├── verify-all.sh                # 一键本地全量门禁入口
│   └── bootstrap-prod-admin.py      # 可选：幂等初始化脚本（零硬编码密码、支持 --dry-run）
└── docs/                            # 推荐按 Diátaxis 四象限组织：tutorials / how-to / reference / explanation
    ├── releasing.md                 # 唯一发版操作手册
    ├── adr/                         # 架构决策记录（推荐 MADR 格式 + template.md）
    ├── standards/                   # 可跨项目复用的规范文档
    └── plans/deferred-heavy-items.md # 暂缓项与未验收待办清单（防 AI 遗忘或误报完成）
```

> **组织级与模板仓库复用技巧**：若同一 GitHub Organization 管理多个仓库，可创建一个名为 **`.github`** 的公开仓库放置默认社区文件（`CONTRIBUTING.md`、`SECURITY.md`、`ISSUE_TEMPLATE`、`DISCUSSION_TEMPLATE` 等）；缺少本地同名文件的仓库会自动继承（注意 **`CODEOWNERS` 与 `dependabot.yml` 仍需按仓库单独配置**）。也可将骨架仓库在 **Settings → General** 勾选为 **Template repository**，实现新项目一键生成。

---

## 三、核心文件逐项规范（位置 · 职责 · 必含内容）

### 3.1 GitHub 社区治理与协作文件

| 文件 | 标准位置 | 必含内容与最佳实践 |
| :--- | :--- | :--- |
| **`README.md`** | 根目录 | 一句话定位、CI/Release/License/OpenSSF 徽章、核心能力、**纯虚构脱敏截图**、5 分钟快速开始、`npx skills add` 安装入口、文档站/OpenAPI/MCP 链接、协议声明。 |
| **`LICENSE`** | **必须在根目录**（不能放 `.github/`） | 完整官方协议原文。商用友好开源推荐 `Apache-2.0`（含清晰专利授权与免责声明），并配套 `NOTICE`；严禁仅写一句话代替全文。 |
| **`CONTRIBUTING.md`** | 根目录（或 `.github/`） | 本地环境依赖、开发/测试命令、分支与 Commit 格式、PR 提交流程、代码风格、AI 辅助提交需自审验证的声明。 |
| **`CODE_OF_CONDUCT.md`** | 根目录（或 `.github/`） | 开源协作项目推荐采用 Contributor Covenant，明确举报邮箱与处理准则。 |
| **`SUPPORT.md`** | 根目录（或 `.github/`） | 指引用户去哪里提问（GitHub Discussions / 文档 / FAQ），GitHub 在新建 Issue 页面自动展示入口。 |
| **`FUNDING.yml`** | `.github/FUNDING.yml` | 可选：配置赞助链接后，仓库顶部自动出现 Sponsor 按钮。 |
| **`SECURITY.md`** | 根目录（或 `.github/`） | 支持修复的版本范围、私密漏洞上报路径（推荐开启 GitHub Private Vulnerability Reporting）、响应时效承诺、明确安全边界。 |
| **`CODEOWNERS`** | `.github/CODEOWNERS` | 优先使用团队 Handle（`@org/team`）而非个人；先写全局兜底 `*`，再按高风险路径细分（如 `/auth/`、`/infra/`、`/.github/workflows/`）。 |
| **`ISSUE_TEMPLATE/`** | `.github/ISSUE_TEMPLATE/*.yml` | 优先使用 **YAML Issue Forms**（支持 `dropdown`、`textarea`、`validations: required: true`），强制收集版本、复现步骤、环境日志，减少无效 Issue。 |
| **`PULL_REQUEST_TEMPLATE.md`** | `.github/PULL_REQUEST_TEMPLATE.md` | 保持精简（太长会被跳过）：变更摘要、类型勾选、关联 Issue（`Closes #`）、**可复现验证证据**、破坏性变更/文档同步勾选。 |
| **`dependabot.yml`** | `.github/dependabot.yml` | 覆盖 `github-actions` 与各子目录包管理器（`npm` / `uv` / `docker` 等）；建议 `weekly` 调度、限制并发 PR 数，并用 `groups` 合并同类次要更新防刷屏。 |

### 3.2 工程基础与契约文件

| 文件 | 要点与格式要求 |
| :--- | :--- |
| **`.editorconfig`** | `root = true`、`charset = utf-8`、`end_of_line = lf`、`insert_final_newline = true`、`trim_trailing_whitespace = true`；Python 缩进 4 空格，TS/JS/JSON/YAML 2 空格，`Makefile` 使用 Tab。 |
| **`.gitattributes`** | `* text=auto eol=lf` 统一跨平台换行；为锁文件、`openapi.json`、`dist/`、`*.min.js` 标注 `linguist-generated=true`，PR diff 默认折叠且不污染仓库语言占比统计。 |
| **`.pre-commit-config.yaml`** | 本地 `git commit` 前与 CI 复用同一套轻量钩子（`trailing-whitespace`、`end-of-file-fixer`、`check-yaml`、`check-added-large-files`、密钥扫描与语言 lint），实现质量左移。 |
| **`CITATION.cff`** | 可选（科研/学术/基准项目）：放根目录后 GitHub 侧边栏自动渲染「Cite this repository」（APA/BibTeX），对接 Zenodo 可为每次 Release 自动铸造 DOI。 |
| **`LICENSES/` + `REUSE.toml`** | 可选（严格合规项目）：按 FSFE REUSE 规范为源码标注 `SPDX-FileCopyrightText` 与 `SPDX-License-Identifier`，配合 CI `reuse lint` 确保无未授权文件混入。 |
| **`.gitignore`** | 明确忽略 `.env` / `.env.*`（保留 `.env.example`）、私钥/证书、本地临时数据库/上传物、`node_modules/`、`.venv/`、构建产物与个人 IDE 缓存。 |
| **`.dockerignore`** | 忽略 `.git`、`.env*`、`node_modules`、`.venv`、测试产物、文档与截图，避免镜像臃肿和密钥泄漏。 |
| **`CHANGELOG.md`** | 遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)：顶部保留 `## [Unreleased]`，每次发版新增 `## [X.Y.Z] - YYYY-MM-DD`，分类用 `Added / Changed / Fixed / Security / Deprecated / Removed`；**只记录真实提交，禁止编造**。 |
| **`.env.example`** | **必提交模板**：列出全部环境变量与占位符（严禁真实密钥），与后端配置解析保持同步；本地复制为 `.env`（`.gitignore` 忽略）。 |
| **`Justfile` / `Makefile`** | 多语言 Monorepo 推荐 **`Justfile`**（原生支持 `set dotenv-load`、无 Tab 缩进陷阱、支持子模块与参数），统一开发/测试/迁移入口命令。 |
| **锁文件** | 必须提交（`uv.lock` / `pnpm-lock.yaml` 等），CI 用冻结安装（`--frozen` / `--frozen-lockfile` / `--offline` 校验）。 |

### 3.3 AI 原生上下文、分发与发现文件

| 文件 | 核心约束与格式要求 |
| :--- | :--- |
| **`AGENTS.md`** | 已捐赠至 Linux Foundation **Agentic AI Foundation**；无强制 frontmatter/schema，支持子目录就近覆盖（Nested `AGENTS.md`）。写清定位、目录地图、启动/测试/构建命令、架构红线、权限边界、Git 格式与暂缓项入口，**作为单一权威源**。 |
| **`CLAUDE.md` / `.github/copilot-instructions.md`** | **薄壳引用** `@AGENTS.md`，禁止复制粘贴正文，彻底消除多份指令漂移。 |
| **`.cursor/rules/*.mdc`** | 取代旧版根目录 `.cursorrules`；支持 4 种加载模式：`alwaysApply: true`（全局常驻，慎用省 Token）、`globs`（按路径自动挂载）、仅 `description`（由 Agent 按需判断）、全省略（手动 `@` 引用）。 |
| **`skills/<name>/SKILL.md`** | YAML Frontmatter：`name`（小写/数字/连字符，≤ 64 字符，**与父目录同名**）、`description`（≤ 1024 字符，写清触发时机与输入输出）、`license`、`compatibility`、`metadata`。正文建议 `< 500` 行，默认**不写宽泛 `allowed-tools`**。 |
| **`site/llms.txt` / `llms-full.txt`** | 遵循 [llmstxt.org](https://llmstxt.org)：`llms.txt` 为轻量索引（`# 项目名` + `> 一句话定位` + `## Docs`）；可选提供 `llms-full.txt` 汇总核心全文供单次拉取，随 GitHub Pages 发布。 |
| **`/.well-known/agent-skills/index.json`** | 可选（多 Skill Web 服务）：`agentskills.io` 站点级技能发现索引，方便外部 Agent 自动枚举可安装能力。 |
| **`openapi.json`** | 由源码自动导出（禁止手改），CI 与发版时比对规范化 JSON 的版本、路径数与 SHA-256 摘要，保证 `repo` / `live` / `pages` 三端一致。 |
| **`/.well-known/mcp/server-card.json`** | 描述 MCP 端点、传输协议、鉴权方式与只读工具列表，便于客户端自动发现。 |
| **`server.json`** | 遵循官方 MCP Registry `2025-12-11` schema；**`description` 必须 `<= 100` 字符**，域名与 Bearer Token 用 `variables` / `headers`（`isSecret: true`）占位。 |
| **`/.well-known/agent-card.json`** | 可选：只读 A2A 能力卡片，供外部 Agent 发现当前服务的查询与溯源能力。 |
| **`.devcontainer/devcontainer.json`** | 基础镜像必须固定 **`sha256` digest**，预装与 CI 一致的运行时与包管理器版本。 |

---

## 四、可直接复制的标准模板与构造规范

### 0A. `README.md`（构造规范 + 标准骨架）

- **遵循原则**：结合 `standard-readme` 与「认知漏斗」——从广到细（定位 → 安装/启动 → 用法 → 架构 → 贡献 → 许可）。
- **克制徽章**：只放关键状态（CI、Release、License、`standard-readme`），避免「徽章墙」。
- **视觉与 AI 友好**：带 `alt` 文本的**纯虚构脱敏截图** + 简洁 ASCII/Unicode 目录树 + 可直接复制运行的代码块（标明语言高亮）。

````markdown
# Project Name

> 1–2 句话说清“是什么、解决什么问题、给谁用”。

[![CI](https://github.com/<owner>/<repo>/actions/workflows/ci.yml/badge.svg)](https://github.com/<owner>/<repo>/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/<owner>/<repo>)](https://github.com/<owner>/<repo>/releases)
[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](./LICENSE)

## 目录
- [核心特性](#核心特性)
- [快速开始（Install & Usage）](#快速开始)
- [AI Agent 一键使用（Skill / MCP）](#ai-agent-一键使用)
- [目录结构](#目录结构)
- [文档与接口](#文档与接口)
- [贡献与许可](#贡献与许可)

## 核心特性
- 特性 1（面向结果，不堆术语）
- 特性 2

## 快速开始
```bash
cp .env.example .env
# 填入必要占位符后启动
just dev
```

## AI Agent 一键使用
```bash
npx -y skills@latest add <owner>/<repo> --list
```
- 技能直链：`https://raw.githubusercontent.com/<owner>/<repo>/main/skills/<skill-name>/SKILL.md`
- 机器可读索引：`https://<owner>.github.io/<repo>/llms.txt`

## 目录结构
```text
apps/       # 前端应用
services/   # 后端服务
docs/       # 规范与手册
```

## 文档与接口
- 在线文档 / OpenAPI：`https://<owner>.github.io/<repo>/`
- 安全上报：[SECURITY.md](./SECURITY.md) · 变更记录：[CHANGELOG.md](./CHANGELOG.md)

## 贡献与许可
详见 [CONTRIBUTING.md](./CONTRIBUTING.md)。本项目采用 [Apache-2.0](./LICENSE) 许可（见 [NOTICE](./NOTICE)）。
````

### 0B. `AGENTS.md`（构造规范 + 标准骨架）

- **篇幅控制**：建议 **< 150 行**（简单仓库 20–50 行；规范技术上限 `32 KiB`，超长会稀释注意力、抬高 Token 成本并降低任务成功率）。
- **核心原则**：**Command-First**（把构建/测试/检查命令放最前）；**不重复 `README.md`**；不写语言常识（如 Python 基础语法）；用子目录 `AGENTS.md` 就近覆盖；细则外链到 `docs/`。
- **三类强制边界**：用 **`Never` / `Always` / `Ask first`** 明确红线。

````markdown
# Project Name

1–2 句话说明仓库定位、核心技术栈与目录分工。

## 常用命令（Command-First）
- **安装依赖**：`uv sync --frozen` / `pnpm install --frozen-lockfile`
- **运行全部测试**：`./scripts/verify-all.sh`
- **单测定位**：`uv run pytest tests/unit/test_xxx.py`
- **构建/类型检查**：`pnpm typecheck && pnpm build`

## 边界与红线
- **Never**：提交 `.env` 或真实密钥；绕过权限校验；直接修改生成物（如手改 `openapi.json`）。
- **Always**：改动后跑对应测试与 `git diff --check`；诚实区分已实测与未验证项。
- **Ask first**：新增第三方依赖、修改数据库 Schema/迁移、扩大权限范围、正式发版/部署。

## 代码与提交约定
- 提交格式：`type(scope): 中文说明`
- 复用优先：先搜现有组件/工具函数再新增。
- 细则索引：发版见 `docs/releasing.md`，暂缓项见 `docs/plans/deferred-heavy-items.md`。
````

### 0C. `CONTRIBUTING.md`（最小骨架）

```markdown
# 贡献指南

1. **环境准备**：复制 `.env.example` 为 `.env`，安装依赖并运行 `pre-commit install`（如有）。
2. **分支与提交**：从 `main` 拉取特性分支，提交格式 `type(scope): 中文说明`（推荐加 `-s` 启用 DCO）。
3. **测试门禁**：PR 前运行 `./scripts/verify-all.sh` 并确认通过；新增逻辑须附对应测试。
4. **AI 辅助贡献**：提交者须自行审阅与实测验证全部改动，确保无敏感信息或未经核验的幻觉断言。
```

### 0D. `SECURITY.md`（最小骨架）

```markdown
# 安全策略

## 支持的版本
仅对最新正式 Release 分支（如 `0.1.x`）提供安全修复。

## 私密漏洞上报
请**不要**在公开 Issue 中披露安全漏洞；请通过 GitHub **Private Vulnerability Reporting**（Security → Advisories）或联系 `security@example.com` 私密提交。我们将在 7 个工作日内确认并给出修复计划。
```

### 0E. `CHANGELOG.md`（Keep a Changelog 骨架）

```markdown
# 更新日志（Changelog）

本项目遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 与 [语义化版本（SemVer）](https://semver.org/lang/zh-CN/)。

## [Unreleased]

## [0.1.0] - YYYY-MM-DD
### Added
- 初始版本核心功能。
### Changed
- （如有行为/配置变更）
### Fixed
- （如有真实缺陷修复）
```

### 0F. `docs/adr/template.md`（MADR 最小骨架）

```markdown
# [编号] 标题（例如：采用 Repository Rulesets 替代旧版分支保护）

- **状态**：Proposed | Accepted | Deprecated | Superseded by [ADR-XXXX]
- **日期**：YYYY-MM-DD

## Context（背景与约束）
说明触发本次决策的问题、限制条件与目标。

## Considered Options（备选方案）
1. 方案 A（优点 / 缺点）
2. 方案 B（优点 / 缺点）

## Decision Outcome（最终决定与后果）
选择方案 X，并注明后续迁移、维护成本与回滚条件。
```

### 1. `CLAUDE.md` / `.github/copilot-instructions.md`

```markdown
@AGENTS.md
```

### 2. `skills/<skill-name>/SKILL.md`

```markdown
---
name: your-project-name
description: Deploy, verify readiness, and call the core CLI/API of Your Project. Use when the user asks to install, configure, health-check, or integrate with this tool.
license: Apache-2.0
compatibility: Docker Compose v2, Python 3.12+
metadata:
  repository: https://github.com/<owner>/<repo>
  version: "0.1.0"
---

# Your Project Name (`your-project-name`)

> **Security**: Never hardcode production secrets, never commit `.env` or real customer data, and never run destructive volume commands (`docker compose down -v`) on environments with data.

## 1. Environment Detection & Adaptive Deployment

Detect the host environment before running commands instead of assuming POSIX Bash or `amd64`:

| Check | Linux / macOS | Windows (x64 or ARM) |
| :--- | :--- | :--- |
| **Container Engine** | Native Docker Engine / Docker Desktop | Docker Desktop with **WSL2 backend (Linux containers mode)** — never Windows Server native containers |
| **CPU Arch** | `uname -m` (`x86_64`→`amd64`, `arm64`/`aarch64`→`arm64`) | Multi-arch images (`linux/amd64` + `linux/arm64`) pull natively |
| **Shell / Scripts** | Run `bash` commands directly | Prefer **WSL2 Ubuntu Bash** (`wsl -e bash ...`) and keep the repo inside the WSL2 filesystem (avoid `/mnt/c`); in PowerShell use `$env:APP_VERSION="<version>"` before `docker compose ...` |
| **Optional Profiles on ARM64** | Inspect optional third-party images with `docker buildx imagetools inspect <image>` before enabling | Same — do not assume third-party profile images ship `linux/arm64` |

## 2. Quick Deployment

1. Copy/generate `.env` with strong random secrets (`mode 0600`).
2. Start services pinned to `<version>` (never `:latest`).

## 3. Health & Readiness Checks

- Liveness: `GET /health`
- Readiness (use for cutover/smoke): `GET /ready`
```

### 3. `server.json`（MCP Registry `2025-12-11` schema）

```json
{
  "$schema": "https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json",
  "name": "io.github.<owner>/<repo>",
  "title": "Your Project Name (<repo>)",
  "description": "Short factual summary under 100 characters.",
  "version": "0.1.0",
  "repository": {
    "url": "https://github.com/<owner>/<repo>",
    "source": "github"
  },
  "remotes": [
    {
      "type": "streamable-http",
      "url": "https://{domain}/mcp",
      "variables": {
        "domain": {
          "description": "Your self-hosted hostname (e.g., app.example.com)",
          "isRequired": true
        }
      },
      "headers": [
        {
          "name": "Authorization",
          "description": "OIDC Bearer JWT token (e.g., Bearer <token>)",
          "isRequired": true,
          "isSecret": true
        }
      ]
    }
  ]
}
```

### 4. `site/llms.txt`

```markdown
# Your Project Name

> One-sentence summary of what the project does and who it is for.

## Docs

- [Quick Start & Skill](https://raw.githubusercontent.com/<owner>/<repo>/main/skills/<skill-name>/SKILL.md): Agent-ready setup and integration guide
- [OpenAPI Spec](https://<owner>.github.io/<repo>/openapi.json): Complete HTTP API contract
- [Release Guide](https://github.com/<owner>/<repo>/blob/main/docs/releasing.md): SemVer release checklist
```

### 5. `.github/ISSUE_TEMPLATE/bug-report.yml`（YAML Issue Form）

```yaml
name: Bug Report
description: 反馈可复现的功能缺陷或回归问题
title: "[Bug]: "
labels: ["bug", "needs-triage"]
body:
  - type: input
    id: version
    attributes:
      label: 版本 / 提交 SHA
      placeholder: 例如 v0.1.15 或 main@abcdef1
    validations:
      required: true
  - type: textarea
    id: reproduction
    attributes:
      label: 复现步骤与预期/实际结果
      placeholder: 1. ...\n2. ...\n预期：...\n实际：...
    validations:
      required: true
  - type: textarea
    id: logs
    attributes:
      label: 错误日志 / 截图（请先脱敏，勿贴密钥或真实客户数据）
```

### 6. `.github/PULL_REQUEST_TEMPLATE.md`

```markdown
## 变更摘要
<!-- 简述本次改动目标与影响范围 -->

## 变更类型
- [ ] feat（新功能）
- [ ] fix（缺陷修复）
- [ ] refactor / style / docs / chore

## 验证证据
<!-- 贴出已运行的命令与结果（测试/构建/浏览器实测） -->

## 核对清单
- [ ] 无敏感信息、密钥或无关文件混入
- [ ] 涉及接口/配置/版本变化已同步文档与契约
- [ ] 暂缓或未验证项已如实说明
```

### 7. `.github/CODEOWNERS`

```text
* @<org>/core-maintainers
/.github/workflows/ @<org>/release-maintainers
/infra/ @<org>/platform-team
```

### 8. `.github/dependabot.yml`

```yaml
version: 2
updates:
  - package-ecosystem: "github-actions"
    directory: "/"
    schedule:
      interval: "weekly"
    open-pull-requests-limit: 5
  - package-ecosystem: "npm"
    directory: "/apps/web"
    schedule:
      interval: "weekly"
    open-pull-requests-limit: 5
    groups:
      dev-deps:
        dependency-type: "development"
  - package-ecosystem: "uv"
    directory: "/services/api"
    schedule:
      interval: "weekly"
    open-pull-requests-limit: 5
```

### 9. `.editorconfig`

```ini
root = true

[*]
charset = utf-8
end_of_line = lf
insert_final_newline = true
trim_trailing_whitespace = true
indent_style = space
indent_size = 2

[*.py]
indent_size = 4

[Makefile]
indent_style = tab
```

### 10. `.gitattributes`

```gitattributes
* text=auto eol=lf

# 标记自动生成文件：PR diff 默认折叠且不计入语言占比
uv.lock linguist-generated=true
pnpm-lock.yaml linguist-generated=true
package-lock.json linguist-generated=true
apps/web/openapi.json linguist-generated=true
*.min.js linguist-generated=true
```

### 11. `.github/release.yml`（自动生成分类 Release Notes）

```yaml
changelog:
  exclude:
    labels:
      - ignore-for-release
    authors:
      - dependabot[bot]
  categories:
    - title: "Breaking Changes"
      labels: ["breaking-change"]
    - title: "Features"
      labels: ["enhancement", "feature"]
    - title: "Fixes"
      labels: ["bug", "fix"]
    - title: "Other Changes"
      labels: ["*"]
```

### 12. `.github/workflows/ci.yml`（最小加固 CI 模板）

```yaml
name: CI

on:
  push:
    branches: ["main"]
  pull_request:
    branches: ["main"]

permissions:
  contents: read

concurrency:
  group: ci-${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: true

jobs:
  check:
    runs-on: ubuntu-latest
    timeout-minutes: 15 # 防止卡死任务占满默认的 6 小时超时额度
    steps:
      # 生产级仓库推荐替换为完整 40 位 Commit SHA + 版本注释（可用 pinact 强校验）
      - uses: actions/checkout@v4
        with:
          persist-credentials: false # 不把临时 GITHUB_TOKEN 写入 .git/config
      - name: Run repository checks
        run: |
          git diff --check
          ./scripts/verify-all.sh
```

### 13. `.gitignore`（最小防泄密基线）

```gitignore
# 环境变量与私钥（严禁入库）
.env
.env.*
!.env.example
*.pem
*.key

# 依赖、虚拟环境与构建产物
node_modules/
.venv/
dist/
build/
__pycache__/
*.pyc

# 本地临时与系统文件
tmp/
.DS_Store
```

### 14. `.env.example`（配置契约模板）

```dotenv
# 复制为 .env 使用；严禁填入真实密钥或提交 .env
APP_ENV=development
DATABASE_URL=postgresql://user:password@127.0.0.1:5432/app_db
OIDC_ISSUER=http://localhost/auth/realms/app
API_KEY=replace_with_real_secret
```

---

## 五、Git 提交、分支保护与发布规范

### 5.1 提交与分支规范
- **Commit 格式**：遵循 Conventional Commits，中文团队统一为 `type(scope): 中文说明`。
  - 常用 `type`：`feat`、`fix`、`docs`、`style`、`refactor`、`perf`、`test`、`build`、`ci`、`chore`、`revert`。
  - 要求：**原子提交**（只包含本任务相关改动）、提交前至少运行 `git diff --check`。
- **仓库保护（Repository Rulesets，优先于旧版 Branch Protection）**：
  - OpenSSF Scorecard 已原生支持读取 **Repository Rulesets**（使用默认 `GITHUB_TOKEN` 即可评估，无需额外高权限 PAT）；
  - 默认分支 `main` 推荐开启：**禁止强推**、**禁止删分支**、**PR 合并 + 至少 1 人评审（含 Code Owners）**、**必需 CI 状态检查通过**、**管理员同样受约束**。
- **密钥防泄漏**：全局/仓库开启 **GitHub Secret Scanning + Push Protection**；本地或 CI 可叠加 `gitleaks` / `trufflehog`。

### 5.2 GitHub Actions 加固与最小权限原则（OpenSSF Scorecard）
- **最小权限**：工作流顶层显式声明最小 `permissions`（如 `contents: read`），仅在需要的 Job 单独提升（如 `packages: write`、`id-token: write`、`attestations: write`、`security-events: write`）。
- **默认加固三件套**：`actions/checkout` 设 `persist-credentials: false`（除非后续步骤确需回推）；每个 Job 显式设置 `timeout-minutes`（默认高达 6 小时）；**严禁**将不可信上下文（如 `${{ github.event.pull_request.title }}`、`github.head_ref`）直接拼接进 `run:`，必须经 `env:` 中转防命令注入。
- **Action SHA 锁定**：第三方 Action 推荐锁定完整 **40 位 Commit SHA + 版本注释**（例如 `sigstore/cosign-installer@<sha> # v4.1.2`），防止 Tag 被劫持篡改。
- **并发控制（`concurrency`）**：
  - CI / PR 检查设为 `cancel-in-progress: true`（新推送自动取消旧运行，节省额度并加快反馈）；
  - **Release / 部署 / 迁移**设为 `cancel-in-progress: false`（防止中途打断造成状态不一致）。
- **静态安全扫描与 Workflow 专门加固**：
  - `actionlint`：校验 Workflow 语法与表达式正确性；
  - `pinact`（`pinact run --check`）：作为 CI 门禁强校验第三方 Action 已锁定 40 位 SHA；
  - **`zizmor`**（Trail of Bits 开源）：专攻 GitHub Actions 的 SAST（模板注入、`pull_request_target` 滥用、过度权限），输出 SARIF 直传 GitHub Security；
  - **CodeQL**：业务源码语义漏洞扫描（亦支持对 `.github/workflows/*.yml` 自检）。
- **SBOM 标准选型（SPDX vs CycloneDX）**：
  - **SPDX**（ISO/IEC 5962:2021）：偏法务、许可证合规与供应链溯源；
  - **CycloneDX**（OWASP）：偏应用安全、漏洞管理与 VEX；
  - 高要求企业交付建议在 Release 中同时产出两份（如 `spdx.json` + `cdx.json`）。

### 5.3 GitHub 仓库后台设置检查清单（Repository Settings）
- **基础元数据**：补齐清晰的 `Description`、`Website`（GitHub Pages 地址）与 `Topics` 标签（提升检索发现率）。
- **合并策略**：统一约定 Squash / Rebase / Merge Commit（推荐 Squash 保持 `main` 线性可读），开启 **Automatically delete head branches**。
- **安全与合规**：开启 **Private Vulnerability Reporting**、**Secret Scanning + Push Protection**、**Dependabot alerts / security updates**。
- **Tag 与不可变发布（Immutable Releases）**：用 **Repository Rulesets** 保护 `v*` 发布标签（禁止覆盖/强删）；在 **Settings → Releases** 开启 **Enable release immutability**——CI 须采用 **先创建 Draft Release → 上传全部资产 → 再 Publish 锁定** 的两步流程，防止发布后被篡改。
- **开源治理与弃用政策（CNCF / LF 成熟度阶梯）**：
  - **`GOVERNANCE.md` / `MAINTAINERS.md`**：多组织项目明确决策方式、角色晋升及活跃/荣誉（Emeritus）维护者名单；
  - **DCO vs CLA**：优先使用低摩擦的 **DCO**（`git commit -s` 添加 `Signed-off-by`，版权归贡献者保留）；涉及企业法务/专利防御需求时改用 **CLA**（如 LF EasyCLA）；
  - **弃用政策（Deprecation Policy）**：稳定（GA）API/功能弃用需提前公告（行业常见基线：**至少 2 个次要版本或 6–8 个月**，取较长者），并在运行时日志/响应头发出告警、写入 `CHANGELOG.md`。
- **OpenSSF 认证阶梯（按需对照）**：
  - **Passing（基础达标）**：HTTPS 官网/文档、OSI 开源协议、SemVer 与 Release Notes、Bug 跟踪、私密漏洞上报（`SECURITY.md`）、自动化测试与 CI、静态分析（SAST）。
  - **Silver / Gold（成熟企业级）**：DCO/CLA、Bus Factor 多维护者治理、依赖漏洞监控、高测试覆盖率（80%+ / 90%+）、强制 2FA、多组织独立评审与可复现构建。

### 5.4 运行时可观测性与运维底线（服务型项目）
- **GitHub Environments 部署保护**：生产发布/部署 Job 绑定 `environment: production`，配置 **Required reviewers**（人工审批）、**Wait timer**、仅允许 `main` / `v*` 分支部署，并将生产密钥收口至 **Environment Secrets**。
- **生产 `Dockerfile` 底线**：多阶段构建 + 原生双架构（`linux/amd64` + `linux/arm64`）+ **非 root `USER`** + 内置 `HEALTHCHECK`（含 `--start-period` 避免冷启动误杀）+ 绑定 `sha256` digest 部署。
  - **推荐原生双架构构建方式（公开仓免费）**：GitHub Actions 使用 `ubuntu-24.04` 与 `ubuntu-24.04-arm` 并行原生构建（避免慢且易挂的 QEMU），通过 `push-by-digest=true` 与按架构隔离的 BuildKit GHA 缓存输出摘要，再经 `merge-manifest` 任务用 `docker buildx imagetools create` 合并为统一 OCI Image Index；前端构建阶段加 `FROM --platform=$BUILDPLATFORM` 加速。
  - **双架构 SBOM/Provenance 关键避坑**：`anchore/sbom-action` 在多架构 Manifest List 上仅扫描当前 runner 原生架构；应改用 BuildKit 原生每架构 `sbom: true` + `provenance: mode=max`，并在 `merge-manifest` 阶段对合并后的 **OCI Index Digest** 执行 `actions/attest-build-provenance@v1`。
  - **Windows 兼容说明**：基于 Linux 的容器栈在 Windows 上通过 Docker Desktop（WSL2 Linux 容器模式）原生拉取 `linux/amd64` 或 `linux/arm64`；**不要**尝试构建或声称支持 Windows Server 原生容器。
- **零停机数据库迁移（Expand & Contract）**：禁止直接破坏性删改列；按 **Expand（新增兼容结构）→ 回填数据 → Switchover（切换读写）→ Contract（后续版本再删旧结构）** 分步演进，保证新旧版本滚动共存期向后兼容。
- **文档体系（Diátaxis + MADR）**：中大型项目文档建议按 [Diátaxis](https://diataxis.fr/) 分为 `tutorials/`（入门学习）、`how-to/`（目标导向配方）、`reference/`（API/参数字典）、`explanation/`（架构与概念讨论）；重大架构取舍写入 `docs/adr/0001-*.md`（MADR 模板含 Context / Considered Options / Decision Outcome）。
- 区分 **`/health`（存活探针：进程是否活着）** 与 **`/ready`（就绪探针：必需配置、数据库迁移与关键依赖是否全部达标）**；切流与验收以 `/ready` 为门槛。
- 结构化日志不打印正文/密钥/Token；重大架构取舍写入 `docs/adr/`，回档与回滚步骤固化为可重复脚本。

### 5.5 标准发版闭环（SemVer + 附注 Tag）
1. **同步全部版本目标**（包清单、锁文件本地包、门户、双 `SKILL.md`、`server.json`、`CHANGELOG.md`）。
2. **重导契约**：更新 `openapi.json`（及路由数变更时同步 `site/llms.txt`）。
3. **发版前门禁**：`check-version-sync.py --tag vX.Y.Z` + 锁文件 `--offline` 校验 + `git diff --check` + 全量测试构建。
4. **提交 + 附注 Tag + 推送**：`git tag -a vX.Y.Z -m "Release vX.Y.Z"`，推送 `main` 与 Tag。
5. **流水线串联**：`verify` → 原生双架构并发构建 `publish-images`（`push-by-digest=true` + BuildKit 每架构 `sbom: true` / `provenance: mode=max`）→ `merge-manifest`（`docker buildx imagetools create` + 顶层 Index Digest `attest-build-provenance`）→ `create-release` → 通过 `workflow_call` 调用 `publish-mcp.yml`。
6. **发版后全链路验收**：
   - `CI` / `Release` / `Pages` 全部 `success`；
   - `docker buildx imagetools inspect` 核对 `linux/amd64`、`linux/arm64`、各架构 `attestation-manifest` 及 `X.Y` / `latest` 标签摘要完全一致；
   - `gh attestation verify` 验证所有已发布容器镜像（指向合并后的 OCI Index Digest）；
   - 核对 **`repo` / `live` / `pages` 三端 OpenAPI 摘要**完全一致；
   - 实测 Pages 各核心路由 `HTTP 200`、官方 MCP Registry 最新版本 `isLatest=True`、本机 `/ready` 就绪。

---

## 六、安全与防幻觉红线（强制）

1. **禁止在 `SKILL.md` / `AGENTS.md` / `README.md` / 导出 Skill 胶囊包中写入**：
   - 真实客户数据、私有截图、默认生产密码或任何 `.env` 密钥；
   - 隐藏 HTML 注释（`<!-- -->`）或不可见 Unicode 指令；
   - `curl ... | sh` / `wget ... | bash` 等未经校验的远程执行命令。
2. **最小权限 `allowed-tools`**：公开发布及业务导出的 `SKILL.md` 默认**不声明**宽泛 `allowed-tools`（如 `shell:*`），避免绕过用户确认被提示注入利用。
3. **单一权威源（SSOT）**：版本号、发版步骤、暂缓项只维护一处；用 CI 脚本强校验一致性。
4. **可复现与防浮动**：容器镜像（含 `.devcontainer`）与核心依赖锁定版本或 `sha256` digest，严禁在生产编排使用 `:latest`。
5. **诚实标注验证边界**：未做项与暂缓项统一记录在 `docs/plans/deferred-heavy-items.md`，并在 `AGENTS.md` 中显式索引；禁止将「仅结构校验」「替身单测」或「本机 `/ready=200`」宣称为完整生产业务验收。
6. **下载即验签**：CI 中拉取的第三方发布二进制（如 `mcp-publisher`）须先通过 `cosign verify-blob` 验证 Sigstore 签名与证书身份后再执行。

---

## 七、实战踩坑与避坑清单（来自 `v0.1.10`–`v0.1.15` 真实发版）

| 坑位 | 真实症状 / 原因 | 标准解法 |
| :--- | :--- | :--- |
| **1. `GITHUB_TOKEN` 创建的 Release 不触发下游工作流** | `release.yml` 用内置 `GITHUB_TOKEN` 创建 Release 后，监听 `on: release` 的 `publish-mcp.yml` **不会被 GitHub 触发**。 | 在 `release.yml` 的 `create-release` 完成后通过 **`workflow_call`** 直接串联调用 `publish-mcp.yml`（同时保留 `workflow_dispatch` + `dry_run`）。 |
| **2. MCP Registry `server.json` 描述超长** | 官方 Registry 对 `description` 有 **`<= 100` 字符**硬限制，超长直接返回 HTTP `422`。 | 保持描述精炼（本项目缩短至 93 字符后通过），发版前通过 `dry_run` 校验。 |
| **3. `uv.lock` 版本批量替换撞号** | 第三方依赖（如 `markitdown 0.1.10`）可能与项目自身版本号完全相同，全局替换 `version = "0.1.10"` 会改坏第三方锁条目导致 `--offline` 校验失败。 | **严禁全局替换**，必须按 `name = "<local-pkg>"\nversion = "..."` 精准正则匹配，并跑 `uv lock --check --offline`。 |
| **4. 开源协议变更是否重写历史** | 从 `MIT` 切换到 `Apache-2.0` 时，若强推重写公开 Git 历史会导致已有 Release Tag / 镜像 Provenance 溯源断裂。 | **只向前切换**（更新 `LICENSE` + 新增 `NOTICE` + 在 `CHANGELOG.md` 注明历史版本发布时为 MIT），不重写公开历史。 |
| **5. macOS 大小写不敏感文件名冲突** | 同目录存在 `TablePagination.tsx` 与 `tablePagination.ts` 时，`tsc` 报 `TS1261`，且重命名后旧 Vite dev server 可能继续缓存小写路径导致浏览器白屏 `404`。 | 命名必须跨平台唯一（如 `paginationItems.ts`）；重命名后重启 Vite 清理模块缓存，并在浏览器实际刷新验证。 |
| **6. 后端批量鉴权上限** | OpenFGA `/batch-check` 默认单批上限 `50` 条，文档较多时整批提交会直接报错。 | 在客户端封装层按 `<= 50` 自动分片调用（如 `batch_check_documents`）。 |
| **7. 三端 OpenAPI 静默漂移** | 版本号变更或路由增删后，仓库文件、本机热运行进程与 Pages 静态契约容易不一致。 | 每次发版重导 `apps/web/openapi.json`，重启无热重载的本机 `uvicorn`，比对 `repo` / `live` / `pages` 三端的版本、路径数与规范化 SHA-256 摘要。 |

---

## 八、新项目分阶段落地清单（按 ROI 排序）

### P0 · 建仓即做（15–30 分钟）
- [ ] 根目录：`README.md`、`LICENSE`（推荐 `Apache-2.0`）、`NOTICE`、`CONTRIBUTING.md`、`SECURITY.md`、`CHANGELOG.md`、`.editorconfig`、`.gitignore`
- [ ] `.github/`：`PULL_REQUEST_TEMPLATE.md`、`ISSUE_TEMPLATE/`（建议 `.yml` Forms）、`dependabot.yml`、`copilot-instructions.md`
- [ ] AI 入口：`AGENTS.md` + `CLAUDE.md`（`@AGENTS.md`）+ `skills/<repo-name>/SKILL.md`（用 `npx -y skills@latest add <owner>/<repo> --list` 实测）
- [ ] CI 与保护：`ci.yml` + `scripts/check-version-sync.py` + GitHub **Repository Rulesets** + **Secret Scanning & Push Protection**

### P1 · 开放生态与协作升级（有外部用户 / 团队协作时）
- [ ] `CODE_OF_CONDUCT.md` + `.github/CODEOWNERS`（团队 Handle）
- [ ] `site/llms.txt`（随 GitHub Pages 发布）与交互式 `openapi.json` / `api.html`
- [ ] 纯虚构脱敏演示数据与高质量 `README` 截图
- [ ] 若提供 MCP 服务：暴露 `/.well-known/mcp/server-card.json`，编写 `server.json`（`<= 100` 字符描述）并用 `workflow_call` 接入官方 MCP Registry 无密钥发布
- [ ] 可选：拆分纯使用者向只读查询 `SKILL.md`（`skills/<repo>-query/`）与极简 `CLI --json`

### P2 · 企业级信任与产品差异化（正式商业化 / 试点前）
- [ ] Release 流水线接入 **SPDX SBOM + SLSA v1 Provenance + 无密钥验签**（`gh attestation verify`）
- [ ] `.devcontainer/devcontainer.json`（固定 `sha256` digest 隔离沙箱）
- [ ] CI 接入真实有标注黄金集 `evals/`（分离拒答、隔离、检索命中、回答忠实度）与 OpenSSF Scorecard Action
- [ ] 进阶产品创新：业务资产**一键导出为标准 `SKILL.md` 能力包**（脱敏 + 无 `allowed-tools`），或暴露只读 A2A `/.well-known/agent-card.json`

### 新项目从 0 到 1 建仓执行顺序（5 步闭环）
1. **初始化与防泄密**：建仓时立刻落入 `LICENSE`、`NOTICE`、`.gitignore`、`.env.example`、`.editorconfig`、`.gitattributes`，并在 GitHub Settings 开启 Secret Scanning + Push Protection。
2. **双读者入口**：编写 `README.md`、`AGENTS.md`（`< 150` 行）+ 薄壳 `CLAUDE.md` / `.github/copilot-instructions.md` + `skills/<repo>/SKILL.md`（实测 `npx skills add --list`）。
3. **协作与 CI 门禁**：配置 `CONTRIBUTING.md`、`SECURITY.md`、`CHANGELOG.md`、PR/Issue 模板、`dependabot.yml` 与加固版 `ci.yml`（跑通首次绿灯）。
4. **分支与发布保护**：配置 **Repository Rulesets**（保护 `main` 与 `v*` Tag）、**Environments** 部署审批及（按需）**Immutable Releases**。
5. **生态与可信交付**：接入 GitHub Pages（`llms.txt` + `openapi.json`）、MCP `server.json`（`workflow_call` 无密钥发布）、SBOM/SLSA 验签，并在 `docs/plans/deferred-heavy-items.md` 如实维护未做项。

---

## 九、本仓库对照现状与验证边界

- **已在 `ai-knowledge-platform @ v0.1.15` 落地并实测确认**：
  - 社区与基础文件：`README.md`（198L）、`LICENSE`（`Apache-2.0`）、`NOTICE`、`CONTRIBUTING.md`、`CODE_OF_CONDUCT.md`、`SUPPORT.md`、`SECURITY.md`、`CHANGELOG.md`、`.editorconfig`、`.gitattributes`（含 `linguist-generated`）、`.gitignore`、`.dockerignore`、`infra/.env.example`（85L）、`docs/adr/0001-core-stack-and-dev-prod-parity.md`、`docs/adr/template.md`、`.github/CODEOWNERS`、`.github/release.yml`、`.github/dependabot.yml`、`.github/PULL_REQUEST_TEMPLATE.md`、`.github/ISSUE_TEMPLATE/`（YAML Issue Forms：`bug-report.yml`、`feature-request.yml`）；
  - AI 入口与分发：`AGENTS.md`（67L / 13.5 KiB，符合 `<150L` / `<32KiB`）、`CLAUDE.md`、`.github/copilot-instructions.md`、双 `SKILL.md` 矩阵（`ai-knowledge-platform`、`ai-kb-query`）、`site/llms.txt`、`server.json`、`/.well-known/mcp/server-card.json`、`/.well-known/agent-card.json`、知识胶囊一键导出 `export-skill`（真实 PG17 + OpenFGA + 浏览器下载 `200 OK`）；
  - 门禁与供应链：`ci.yml` / `release.yml` / `publish-mcp.yml` / `pages.yml`（均已补齐最小 `permissions`、`concurrency`、`timeout-minutes` 与 `persist-credentials: false`）、`scripts/check-version-sync.py`（17 处强校验）、`release.yml` 全链路（`verify` → `api`/`web` 原生双架构 `ubuntu-24.04` + `ubuntu-24.04-arm` + BuildKit 每架构 SPDX SBOM / SLSA v1 Provenance → `merge-manifest` 合并 OCI Index Digest 并签发 `attest-build-provenance` → `create-release` → `workflow_call` 调用 `publish-mcp.yml`）、双镜像 `v0.1.19` 实测 `docker buildx imagetools inspect`（含 `linux/amd64`、`linux/arm64`、`X.Y`/`latest` 摘要一致）与 `gh attestation verify` 通过、官方 MCP Registry 收录、三端 OpenAPI 摘要完全一致、固定 digest `.devcontainer/devcontainer.json`；
  - 部署自适应指南：`skills/ai-knowledge-platform/SKILL.md` 已补齐环境探测决策表（Linux/macOS vs Windows Docker Desktop+WSL2、PowerShell 等价写法、ARM64 可选第三方镜像先 `imagetools inspect`），`docs/releasing.md` 已同步双架构验收流程。
- **本仓库待调整（`audit_repo.py` 加权实测 `97/100`：PASS `33` · WARN `1` · MISS `0` · INFO `3` / 共 `37` 项；INFO 不扣分）**：
  - **已实测完成**：`services/api/Dockerfile` 已切非 root `appuser`（`uid=10001`），真实 `docker build` 与 `/api/v1/health`（`{"status":"ok"}`）通过。
  - **唯一剩余 `WARN`**：`infra/reranker/Dockerfile`（端口 `8080`）：缺 `HEALTHCHECK` 与非 root `USER`（升级既有 `reranker_cache:/cache` 卷须先 `chown`）。
  - **3 条透明 `INFO`（合理权衡，不扣分）**：
    - `apps/web/Dockerfile`（Caddy 特权端口 `80`）：已有 `HEALTHCHECK`，切换非 root 须同步改端口（如 `8080`）及 `infra/caddy/Caddyfile.prod:37`；
    - `infra/postgres/Dockerfile`（`pgvector/pg17`）：官方镜像由 entrypoint 自动 `gosu` 降权（**不可盲加 `USER`**）；
    - `services/ingestion/Dockerfile`（Taskiq Worker）：无 HTTP 端口（免 HTTP `HEALTHCHECK`），待后续构建流水线补非 root `USER`。
  - **中优先（按需）**：`.pre-commit-config.yaml`、`Justfile`（当前已有 `scripts/verify-all.sh`）。
  - **按需可选（当前阶段不必强加）**：`.github/FUNDING.yml`、`GOVERNANCE.md`、`MAINTAINERS.md`、`DEPRECATION.md`、`CITATION.cff`、`LICENSES/` + `REUSE.toml`、`.cursor/rules/*.mdc`、`site/llms-full.txt`、`/.well-known/agent-skills/index.json`、`actionlint`/`pinact`/`zizmor`、CycloneDX SBOM、CodeQL 与 OpenSSF Scorecard Action；
  - GitHub Repository Rulesets（含 `v*` Tag 保护）、**Environments** 部署审批、**Immutable Releases**（启用前须先将 `release.yml` 改为 Draft → 附件 → Publish）、Private Vulnerability Reporting、Secret Scanning / Push Protection、Topics 与合并策略属仓库后台设置，需在 GitHub Settings 页面手动确认；
  - **第三方 MCP 信任索引（M8ven）**：已自动收录于 `https://m8ven.ai/mcp/guyue55/ai-knowledge-platform`（`getm8ven.com` 自动 30x 跳转至此），`README.md` 已挂动态 `M8ven Score` 徽章（`89c1684`，`https://m8ven.ai/badge/mcp/guyue55/ai-knowledge-platform`）。
    - **授权最小权限红线**：安装 `M8ven Verify` GitHub App 时**必须**选 `Only select repositories`，仅勾选 `guyue55/ai-knowledge-platform` 单个公开仓库（**严禁**选 `All repositories`，避免暴露其他仓库代码与 Dependabot 漏洞告警）。
    - **免费可用玩法（无需购买 \$5/\$19 监控套餐或申请 API）**：① 核对列表页安全扣分项（如 `readOnlyHint` / `destructiveHint`、依赖 CVE）按需修复提分；② 利用发布者免费额监控最多 3 个仓库（自有 + 1–2 个常用第三方 MCP）；③ 后续新 MCP 项目到 `https://m8ven.ai/verified/submit` 提交认领。
  - 外部第三方 MCP 目录（Glama / Smithery）需账号手动导入；`services/ingestion` 重型 `docling` 镜像暂未自动构建；GHCR 包匿名可见性需确认 Public；
  - 正式 VM 冷启动、跨组件备份恢复与有标注 `evals/golden/seed_evals.jsonl` 仍按 `docs/plans/deferred-heavy-items.md` 暂缓待办。
- **新项目复用前须二次核查外部最新规范**：MCP Registry `server.schema.json` 最新版本、A2A `agent-card.json` 字段演进、GitHub Repository Rulesets / OpenSSF Scorecard API 与 Cosign / Syft / Attestation Action 的最新主版本及最小 `permissions`。
