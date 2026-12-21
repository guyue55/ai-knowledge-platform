# AI 原生 GitHub 项目建设与复用规范

> 更新日期：2026-12-21 · 提炼基线：`ai-knowledge-platform @ v0.1.15`
>
> 目标：为任何新建或存量 GitHub 项目提供一份**可直接复制复用、按 ROI 分阶段落地**的「人 + AI Agent 友好」工程规范。核心思路是从单纯「给人看、给人装」升级为 **AI 可理解、可发现、可调用、可验证、可信任**。

---

## 一、6 层全景架构与职责边界

| 层级 | 核心产物 | 职责（解决什么问题） | 加载 / 使用方式 |
| :--- | :--- | :--- | :--- |
| **1. 上下文入口层** | `AGENTS.md` · `CLAUDE.md` · `.github/copilot-instructions.md` · `.cursor/rules/*.mdc` · `site/llms.txt` | 让所有 AI Coding Agent 快速掌握架构红线、命令、目录与文档索引，避免塞爆上下文。 | `AGENTS.md` 为单一权威源（SSOT）；其余入口仅做薄壳引用或路径级作用域过滤。 |
| **2. 能力分发层** | `skills/<name>/SKILL.md`（支持多技能矩阵：运维部署 + 纯使用查询） | 遵循 [agentskills.io](https://agentskills.io) 开放标准：发链接即可让 AI 按步骤部署/使用，或通过 `npx skills add <owner/repo>` 一键安装。 | 渐进式披露：启动只读 `name` + `description`，命中意图再读正文，按需读附属文件。 |
| **3. 协议与发现层** | `openapi.json` · `/.well-known/mcp/server-card.json` · MCP `server.json` · A2A `/.well-known/agent-card.json` | 让外部 Agent / 目录自动发现接口、工具、认证方式与能力，免去人工读长文档。 | 静态托管在 GitHub Pages 或服务端 `/.well-known/` 端点；官方 MCP Registry 通过 CI 无密钥同步。 |
| **4. 零摩擦执行层** | `.devcontainer/devcontainer.json` · `Makefile`/`Justfile` · `CLI --json` · 幂等引导脚本 | 让人和 AI 共用一致的隔离运行环境，减少环境漂移与人工交互阻塞。 | 基础镜像固定 `sha256` digest；引导/运维脚本支持 `--dry-run`、无硬编码密码与幂等重跑。 |
| **5. 可验证质量层** | `evals/` 黄金评测集 + CI 门禁 + 负例回归 + 三端 OpenAPI 摘要核对 | 除了单测与编译，把「准确度、忠实度、拒答、权限隔离、契约一致」做成可复跑证据。 | 区分「结构校验」「安全硬门禁」「有标注召回/质量分」；缺标注必须标记 `unscorable`，不能算通过。 |
| **6. 供应链信任层** | `LICENSE`（Apache-2.0）/ `NOTICE` · `SECURITY.md` · SPDX SBOM · SLSA v1 Provenance · `cosign verify-blob` | 证明构建产物、容器镜像与下载工具来自受审 CI 工作流，未被投毒或篡改。 | 基于 GitHub Actions OIDC 无密钥签发与验签（`gh attestation verify`）；发布物固定 SemVer Tag / Digest。 |

> **分工口诀**：`AGENTS.md` 管**项目内部协作规矩**；`SKILL.md` 管**对外可分发的使用/部署/查询手册**；`MCP` 管**实时工具与数据协议**；`A2A` 管**只读跨 Agent 能力卡片**；`llms.txt` 管**文档站点机器可读索引**。

---

## 二、最小可复用目录骨架

```text
<your-repo>/
├── AGENTS.md                        # 单一权威源：架构红线、命令、测试与发版索引
├── CLAUDE.md                        # 薄壳引用：@AGENTS.md（禁止复制粘贴）
├── README.md                        # 面向人类 + AI 概览（含快速开始与 Skill 安装入口）
├── LICENSE                          # 推荐 Apache-2.0（专利授权清晰，适合企业/商用友好开源）
├── NOTICE                           # Apache-2.0 版权与归属声明
├── SECURITY.md                      # 漏洞上报与安全边界
├── CHANGELOG.md                     # 遵循 Keep a Changelog，与发布 Tag 联动强校验
├── server.json                      # 官方 MCP Registry 声明（2025-12-11 schema）
├── .devcontainer/
│   └── devcontainer.json            # 固定 sha256 digest 的隔离开发容器
├── .github/
│   ├── copilot-instructions.md      # 薄壳引用 AGENTS.md
│   └── workflows/
│       ├── ci.yml                   # 常规 lint / 类型检查 / 单测 / 版本同步门禁
│       ├── pages.yml                # GitHub Pages 静态文档门户 + openapi.json + llms.txt
│       ├── release.yml              # verify → 构建推送镜像 + SBOM + SLSA → Release → workflow_call
│       └── publish-mcp.yml          # workflow_call / workflow_dispatch 无密钥发布 MCP Registry
├── skills/
│   ├── <repo-name>/SKILL.md         # 面向部署/运维/集成（name 必须等于父目录名）
│   └── <repo-query>/SKILL.md        # 可选：面向纯使用者的只读查询 Skill
├── specs/                           # 关键对外能力规格说明书（如 skill-export/spec.md）
├── site/
│   ├── index.html                   # GitHub Pages 静态门户
│   ├── api.html                     # 交互式 OpenAPI 文档页
│   └── llms.txt                     # 面向 LLM 的 Markdown 文档索引
├── scripts/
│   ├── check-version-sync.py        # 统一强校验包清单、锁文件、门户、双 SKILL.md、server.json 与 CHANGELOG
│   └── bootstrap-prod-admin.py      # 可选：幂等初始化脚本（零硬编码密码、支持 --dry-run）
└── docs/
    ├── releasing.md                 # 唯一发版操作手册
    ├── standards/                   # 可跨项目复用的规范文档
    └── plans/deferred-heavy-items.md # 暂缓项与未验收待办清单（防 AI 遗忘或误报完成）
```

---

## 三、标准模板（新项目直接复制）

### 1. `CLAUDE.md` / `.github/copilot-instructions.md`（薄壳防漂移）

```markdown
@AGENTS.md
```

### 2. `skills/<skill-name>/SKILL.md`（6 个可移植 Frontmatter 字段）

- `name`（必填）：小写字母、数字、连字符，≤ 64 字符，**必须与父目录同名**。
- `description`（必填）：≤ 1024 字符，**面向模型写清能力、触发时机、输入输出**。
- 可选：`license`、`compatibility`、`metadata`、`allowed-tools`（**慎用**）。
- 正文建议 **< 500 行**，长细则外链到 `docs/` 或 `specs/`。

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
```

### 3. `server.json`（官方 MCP Registry `2025-12-11` schema）

> **硬限制提示**：`description` 必须 **≤ 100 字符**，超长会直接返回 HTTP `422`。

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

### 4. `site/llms.txt`（[llmstxt.org](https://llmstxt.org) 格式）

```markdown
# Your Project Name

> One-sentence summary of what the project does and who it is for.

## Docs

- [Quick Start & Skill](https://raw.githubusercontent.com/<owner>/<repo>/main/skills/<skill-name>/SKILL.md): Agent-ready setup and integration guide
- [OpenAPI Spec](https://<owner>.github.io/<repo>/openapi.json): Complete HTTP API contract
- [Release Guide](https://github.com/<owner>/<repo>/blob/main/docs/releasing.md): SemVer release checklist
```

---

## 四、安全与防幻觉红线（强制）

1. **禁止在 `SKILL.md` / `AGENTS.md` / `README.md` / 导出的 Skill 胶囊包中写入**：
   - 真实客户数据、私有截图、默认生产密码或任何 `.env` 密钥；
   - 隐藏 HTML 注释（`<!-- -->`）或不可见 Unicode 指令；
   - `curl ... | sh` / `wget ... | bash` 等未经校验的远程执行命令。
2. **最小权限 `allowed-tools`**：公开发布及业务导出的 `SKILL.md` 默认**不声明**宽泛 `allowed-tools`（如 `shell:*`），避免绕过用户确认被提示注入利用。
3. **单一权威源（SSOT）**：版本号、发版步骤、暂缓项只维护一处；用 CI 脚本（如 `check-version-sync.py`）强校验清单、锁文件、门户、`SKILL.md`、`server.json` 与 `CHANGELOG.md` 一致。
4. **可复现与防浮动**：容器镜像（含 `.devcontainer`）与核心依赖锁定版本或 `sha256` digest，严禁在生产编排使用 `:latest`。
5. **诚实标注验证边界**：未做项与暂缓项统一记录在 `docs/plans/deferred-heavy-items.md`，并在 `AGENTS.md` 中显式索引；禁止将「仅结构校验」「替身单测」或「本机 `/ready=200`」宣称为完整生产业务验收。
6. **下载即验签**：CI 中拉取的第三方发布二进制（如 `mcp-publisher`）须先通过 `cosign verify-blob` 验证 Sigstore 签名与证书身份后再执行。

---

## 五、实战踩坑与避坑清单（来自 `v0.1.10`–`v0.1.15` 真实发版）

| 坑位 | 真实症状 / 原因 | 标准解法 |
| :--- | :--- | :--- |
| **1. `GITHUB_TOKEN` 创建的 Release 不触发下游工作流** | `release.yml` 用内置 `GITHUB_TOKEN` 创建 Release 后，监听 `on: release` 的 `publish-mcp.yml` **不会被 GitHub 触发**。 | 在 `release.yml` 的 `create-release` 完成后通过 **`workflow_call`** 直接串联调用 `publish-mcp.yml`（同时保留 `workflow_dispatch` + `dry_run`）。 |
| **2. MCP Registry `server.json` 描述超长** | 官方 Registry 对 `description` 有 **`<= 100` 字符**硬限制，超长直接返回 HTTP `422`。 | 保持描述精炼（本项目缩短至 93 字符后通过），在发版前通过 `dry_run` 校验。 |
| **3. `uv.lock` 版本批量替换撞号** | 第三方依赖（如 `markitdown 0.1.10`）可能与项目自身版本号完全相同，全局替换 `version = "0.1.10"` 会改坏第三方锁条目导致 `--offline` 校验失败。 | **严禁全局替换**，必须按 `name = "<local-pkg>"\nversion = "..."` 精准正则匹配，并跑 `uv lock --check --offline`。 |
| **4. 开源协议变更是否重写历史** | 从 `MIT` 切换到 `Apache-2.0` 时，若强推重写公开 Git 历史会导致已有 Release Tag / 镜像 Provenance 溯源断裂。 | **只向前切换**（更新 `LICENSE` + 新增 `NOTICE` + 在 `CHANGELOG.md` 注明历史版本发布时为 MIT），不重写公开历史。 |
| **5. macOS 大小写不敏感文件名冲突** | 同目录存在 `TablePagination.tsx` 与 `tablePagination.ts` 时，`tsc` 报 `TS1261`，且重命名后旧 Vite dev server 可能继续缓存小写路径导致浏览器白屏 `404`。 | 命名必须跨平台唯一（如 `paginationItems.ts`）；重命名后重启 Vite 清理模块缓存，并在浏览器实际刷新验证。 |
| **6. 后端批量鉴权上限** | OpenFGA `/batch-check` 默认单批上限 `50` 条，文档较多时整批提交会直接报错。 | 在客户端封装层按 `<= 50` 自动分片调用（如 `batch_check_documents`）。 |
| **7. 三端 OpenAPI 静默漂移** | 版本号变更或路由增删后，仓库文件、本机热运行进程与 Pages 静态契约容易不一致。 | 每次发版重导 `apps/web/openapi.json`，重启无热重载的本机 `uvicorn`，比对 `repo` / `live` / `pages` 三端的版本、路径数与规范化 SHA-256 摘要。 |

---

## 六、新项目分阶段落地清单（按 ROI 排序）

### P0 · 建仓即做（15 分钟内）
- [ ] `AGENTS.md` + `CLAUDE.md`（`@AGENTS.md`）+ `.github/copilot-instructions.md`
- [ ] `skills/<repo-name>/SKILL.md`，用 `npx -y skills@latest add <owner>/<repo> --list` 实测可发现
- [ ] `README.md` 写入 `npx skills add` 与 `SKILL.md` 直链
- [ ] `LICENSE`（推荐 `Apache-2.0`）+ `NOTICE` + `SECURITY.md` + `.gitignore`（拦截 `.env` 与私有数据）
- [ ] `scripts/check-version-sync.py` 接入 CI 与 Release 门禁

### P1 · 开放生态与可发现性（有对外用户时）
- [ ] `site/llms.txt`（随 GitHub Pages 发布）与交互式 `openapi.json` / `api.html`
- [ ] 纯虚构脱敏演示数据与高质量 `README` 截图
- [ ] 若提供 MCP 服务：暴露 `/.well-known/mcp/server-card.json`，编写 `server.json`（`<= 100` 字符描述）并用 `workflow_call` 接入官方 MCP Registry 无密钥发布
- [ ] 可选：拆分纯使用者向的只读查询 `SKILL.md`（如 `skills/<repo>-query/`）
- [ ] 极简 `CLI --json`（让无 MCP 的终端 Agent 也能直接调用）

### P2 · 企业级信任与产品差异化（正式商业化 / 试点前）
- [ ] Release 流水线接入 **SPDX SBOM + SLSA v1 Provenance + 无密钥验签**（`gh attestation verify`）
- [ ] `.devcontainer/devcontainer.json`（固定 `sha256` digest 隔离沙箱）
- [ ] CI 接入真实有标注黄金集 `evals/`（分离拒答、隔离、检索命中、回答忠实度）
- [ ] 进阶产品创新：支持将业务沉淀资产**一键导出为标准 `SKILL.md` 能力包**（含脱敏与无 `allowed-tools` 约束），或暴露只读 A2A `/.well-known/agent-card.json`

---

## 七、验证边界与复查提示

- **已在 `ai-knowledge-platform @ v0.1.15` 实测确认**：
  - `AGENTS.md` / `CLAUDE.md` / `.github/copilot-instructions.md` 薄壳体系；
  - 双 `SKILL.md` 矩阵（`ai-knowledge-platform`、`ai-kb-query`）与 `npx skills add --list` 识别；
  - `scripts/check-version-sync.py --tag v0.1.15` 强校验 **17 处**版本目标；
  - `release.yml` 全链路（`verify` → `api`/`web` 镜像 + SPDX SBOM + SLSA v1 Provenance → `create-release` → `workflow_call` 调用 `publish-mcp.yml`），`gh attestation verify` 双镜像验签通过；
  - 官方 MCP Registry 线上收录（`0.1.12`–`0.1.15`，当前 `0.1.15` 为 `isLatest=True`）；
  - 三端 OpenAPI 摘要完全一致（`('0.1.15', 52, '4ca42dea61709de1')`）及 GitHub Pages `/`, `/api.html`, `/llms.txt` HTTP `200`；
  - 知识胶囊一键导出 `GET /api/v1/workspace/projects/{project_id}/export-skill`（真实 PG17 + OpenFGA + 浏览器下载 `200 OK`）与只读 A2A `/.well-known/agent-card.json`；
  - `Apache-2.0` `LICENSE` + `NOTICE`、固定 digest `.devcontainer/devcontainer.json`。
- **仍未在本仓库闭环 / 须人工确认的项**：
  - 外部第三方 MCP 目录（Glama / Smithery）需账号手动导入；
  - `services/ingestion` 重型 `docling` 镜像暂未纳入自动 Release 构建；
  - GHCR 包匿名可见性需在 GitHub Package 设置中确认 Public；
  - 正式 VM 冷启动、跨组件备份恢复与有标注 `evals/golden/seed_evals.jsonl` 仍按 `docs/plans/deferred-heavy-items.md` 暂缓待办。
- **新项目复用前须二次核查外部最新规范**：MCP Registry `server.schema.json` 最新版本、A2A `agent-card.json` 字段演进、GitHub Actions / Cosign / Syft / Attestation Action 的最新主版本与最小 `permissions`（`id-token: write` 等）。
