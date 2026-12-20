# AI 原生 GitHub 项目建设与复用规范

> 更新日期：2026-12-21 · 提炼基线：`ai-knowledge-platform @ v0.1.9`
>
> 目标：为任何新建或存量 GitHub 项目提供一份**可直接复制复用、按 ROI 分阶段落地**的「人 + AI Agent 友好」工程规范。核心思路是从单纯「给人看、给人装」升级为 **AI 可理解、可发现、可调用、可验证、可信任**。

---

## 一、6 层全景架构与职责边界

| 层级 | 核心产物 | 职责（解决什么问题） | 加载/使用方式 |
| :--- | :--- | :--- | :--- |
| **1. 上下文入口层** | `AGENTS.md` · `CLAUDE.md` · `.github/copilot-instructions.md` · `.cursor/rules/*.mdc` · `llms.txt` | 让所有 AI Coding Agent 快速掌握架构红线、命令、目录与文档索引，避免塞爆上下文。 | `AGENTS.md` 为单一权威源（SSOT）；其余入口仅做薄壳引用或路径级作用域过滤。 |
| **2. 能力分发层** | `skills/<name>/SKILL.md`（可选 `scripts/`、`references/`、`assets/`） | 遵循 [agentskills.io](https://agentskills.io) 开放标准：发链接即可让 AI 按步骤部署/使用，或通过 `npx skills add <owner/repo>` 一键安装。 | 渐进式披露：启动只读 `name` + `description`，命中意图再读正文，按需读附属文件。 |
| **3. 协议与发现层** | `openapi.json` · `/.well-known/mcp/server-card.json` · MCP `server.json` · A2A `/.well-known/agent-card.json` | 让外部 Agent / 目录自动发现接口、工具、认证方式与能力，免去人工读长文档。 | 静态托管在 GitHub Pages 或服务端 `/.well-known/` 端点；按需注册到外部目录。 |
| **4. 零摩擦执行层** | `.devcontainer/devcontainer.json` · `Makefile`/`Justfile` · `CLI --json` | 让人和 AI 共用一致的隔离运行环境，命令支持结构化 JSON 输出，减少环境漂移与终端文本解析脆弱性。 | 基础镜像固定 SHA256 digest；优先提供非交互、可幂等重复执行的命令。 |
| **5. 可验证质量层** | `evals/` 黄金评测集 + CI 门禁 + 负例回归 | 除了单测与编译，把「准确度、忠实度、拒答、权限隔离」做成可复跑的自动化质量证据。 | 区分「结构校验」「安全硬门禁」「有标注召回/质量分」，缺标注必须标记 `unscorable`。 |
| **6. 供应链信任层** | `SECURITY.md` · Dependabot · SBOM · SLSA Provenance · Sigstore Cosign 无密钥签名 | 证明构建产物与容器镜像来自受审 CI 工作流，未被投毒或篡改。 | 基于 GitHub Actions OIDC 无密钥签名；发布物固定 SemVer Tag / Digest。 |

> **分工口诀**：`AGENTS.md` 管**项目内部协作规矩**；`SKILL.md` 管**对外可分发的使用/部署手册**；`MCP` 管**实时工具与数据协议**；`llms.txt` 管**文档站点机器可读索引**。

---

## 二、最小可复用目录骨架

```text
<your-repo>/
├── AGENTS.md                        # 单一权威源：架构红线、命令、测试与发版索引
├── CLAUDE.md                        # 薄壳引用：@AGENTS.md（禁止复制粘贴）
├── README.md                        # 面向人类 + AI 概览（含快速开始与 Skill 安装入口）
├── SECURITY.md                      # 漏洞上报与安全边界
├── CHANGELOG.md                     # 遵循 Keep a Changelog，与发布 Tag 联动校验
├── .github/
│   ├── copilot-instructions.md      # 薄壳引用 AGENTS.md
│   └── workflows/                   # CI / Release / Pages
├── .cursor/
│   └── rules/*.mdc                  # 可选：按 globs 条件加载的编辑器规则
├── skills/
│   └── <repo-name>/
│       └── SKILL.md                 # 符合 agentskills.io 规范，name 必须等于父目录名
├── site/
│   ├── index.html                   # GitHub Pages 静态门户
│   ├── llms.txt                     # 面向 LLM 的 Markdown 文档索引
│   └── openapi.json                 # 契约文件（建议 CI 校验与源码一致）
├── scripts/
│   └── check-version-sync.py        # 统一校验包清单、锁文件、门户、SKILL.md 与 CHANGELOG
└── docs/
    ├── releasing.md                 # 唯一发版操作手册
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
- 正文建议 **< 500 行**，长细则外链到 `docs/` 或 `references/`。

```markdown
---
name: your-project-name
description: Deploy, verify readiness, and call the core CLI/API of Your Project. Use when the user asks to install, configure, health-check, or integrate with this tool.
license: MIT
compatibility: Docker Compose v2, Python 3.12+
metadata:
  repository: https://github.com/<owner>/<repo>
  version: "0.1.0"
---
```

### 3. `site/llms.txt`（[llmstxt.org](https://llmstxt.org) 格式）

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

1. **禁止在 `SKILL.md` / `AGENTS.md` / `README.md` 中写入**：
   - 真实客户数据、私有截图、默认生产密码或任何 `.env` 密钥；
   - 隐藏 HTML 注释（`<!-- -->`）或不可见 Unicode 指令；
   - `curl ... | sh` / `wget ... | bash` 等未经校验的远程执行命令。
2. **最小权限 `allowed-tools`**：公开发布的 `SKILL.md` 默认**不声明**宽泛 `allowed-tools`（如 `shell:*`），避免绕过用户确认被提示注入利用。
3. **单一权威源（SSOT）**：版本号、发版步骤、暂缓项只维护一处；用 CI 脚本（如 `check-version-sync.py`）强校验清单、锁文件、门户与 `SKILL.md` 一致。
4. **可复现与防浮动**：容器镜像与核心依赖锁定版本或 SHA256 Digest，严禁在生产编排使用 `:latest`。
5. **诚实标注验证边界**：未做项与暂缓项统一记录在 `docs/plans/deferred-heavy-items.md`，并在 `AGENTS.md` 中显式索引，禁止将「仅结构校验」或「替身测试」宣称为完整业务验收。

---

## 五、新项目分阶段落地清单（按 ROI 排序）

### P0 · 建仓即做（10 分钟内）
- [ ] `AGENTS.md` + `CLAUDE.md`（`@AGENTS.md`）+ `.github/copilot-instructions.md`
- [ ] `skills/<repo-name>/SKILL.md`，用 `npx -y skills@latest add <owner>/<repo> --list` 实测可发现
- [ ] `README.md` 写入 `npx skills add` 与 `SKILL.md` 直链
- [ ] `SECURITY.md` + `LICENSE` + `.gitignore`（提前拦截 `.env` 与私有数据）
- [ ] `scripts/check-version-sync.py` 接入 CI 与 Release 门禁

### P1 · 开放生态与可发现性（有对外用户时）
- [ ] `site/llms.txt`（随 GitHub Pages 发布）与交互式 `openapi.json` / `api.html`
- [ ] 纯虚构脱敏演示数据与高质量 `README` 截图
- [ ] 若提供 MCP 服务：暴露 `/.well-known/mcp/server-card.json`，并按最新官方规范提交 MCP Registry `server.json`
- [ ] 极简 `CLI --json`（让无 MCP 的终端 Agent 也能直接调用）

### P2 · 企业级信任与产品差异化（正式商业化 / 试点前）
- [ ] Release 流水线接入 **SBOM（Syft/Trivy）+ Sigstore Cosign 无密钥签名 + SLSA Provenance**
- [ ] `.devcontainer/devcontainer.json`（固定 digest 隔离沙箱）
- [ ] CI 接入真实有标注黄金集 `evals/`（分离拒答、隔离、检索命中、回答忠实度）
- [ ] 进阶产品创新：支持将业务沉淀资产**一键导出为标准 `SKILL.md` 能力包**，或暴露 A2A `/.well-known/agent-card.json`

---

## 六、验证边界与复查提示

- **已在本仓库实测确认**：`AGENTS.md`、`SKILL.md`（`npx -y skills@latest add guyue55/ai-knowledge-platform --list` 实测识别）、`raw.githubusercontent.com` HTTP `200`、15 处版本一致性 CI 门禁、`/.well-known/mcp/server-card.json`、GitHub Pages `openapi.json` 同步。
- **使用前须二次核查外部最新规范的项**：MCP Registry `server.json` 提交字段、A2A `/.well-known/agent-card.json` 版本字段、GitHub Actions 中 Cosign / Syft / SLSA Action 的最新主版本与权限配置（`id-token: write` 等）。
