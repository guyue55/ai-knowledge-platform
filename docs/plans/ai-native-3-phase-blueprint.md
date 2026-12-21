# AI 时代 3 阶段探索与落地蓝图（`ai-knowledge-platform`）

> 更新日期：2026-12-21 · 基准版本：`v0.1.9`（`main @ 8718e46`）
>
> 配套规范：[ai-native-github-repo-standard.md](../standards/ai-native-github-repo-standard.md) · 暂缓边界：[deferred-heavy-items.md](./deferred-heavy-items.md)

---

## 一、现状盘点（已实测核对，零猜测）

| 类别 | 已具备（不要重复造轮子） | 尚未具备（本蓝图范围） |
| :--- | :--- | :--- |
| **上下文入口** | `AGENTS.md`（含暂缓项索引） | `CLAUDE.md` · `.github/copilot-instructions.md` · `site/llms.txt` |
| **能力分发** | `skills/ai-knowledge-platform/SKILL.md`（`npx skills add --list` 实测通过 + 15 处版本强校验） | 面向纯查询用户的独立 `skills/ai-kb-query/SKILL.md` |
| **协议与发现** | `/mcp` 4 只读工具 · `/.well-known/mcp/server-card.json` · Pages `openapi.json` | MCP Registry `server.json` · A2A `/.well-known/agent-card.json` |
| **执行体验** | `scripts/gen-prod-env.sh` · `scripts/verify-all.sh` · `scripts/backup-and-restore-drill.sh` | 极简 `aikb` CLI（`--json` 输出）· `.devcontainer/devcontainer.json`（固定 digest） |
| **展示与转化** | `README.md` + `analytics-dashboard.png` / `audit-governance.png` | 纯虚构脱敏数据的 **AI 问答台 + 知识库** 演示截图 |
| **信任供应链** | `SECURITY.md` · `LICENSE` (Apache-2.0) · Dependabot · 固定版本镜像 | Release 流水线 **SBOM + Sigstore Cosign 无密钥签名 + SLSA Provenance** |
| **产品级创新** | 经审核、脱敏、带版本的 `active` 知识资产 | **「一键导出为标准 `SKILL.md` 知识胶囊」** |

---

## 二、阶段 1：低成本高杠杆「立即可做」（预计 1–2 小时，零运行时风险）

> 目标：不改后端核心逻辑、不增运行时依赖，立即把仓库对「人类访客 + 全部主流 AI 工具」的转化率与可读性拉满。

| # | 任务 | 状态 | 具体产出 |
| :--- | :--- | :--- | :--- |
| 1.1 | **AI 上下文薄壳对齐** | ✅ 已完成 | `CLAUDE.md`、`.github/copilot-instructions.md`（提交 `6ae827d`） |
| 1.2 | **LLM 文档索引 `site/llms.txt`** | ✅ 已完成 | `site/llms.txt` 线上 `HTTP 200`，已含双 Skill 入口（提交 `6ae827d`/`2985880`） |
| 1.4 | **门户增加 `llms.txt` 链接** | ✅ 已完成 | `site/index.html` footer 入口已上线 |
| 1.3 | **补齐 2 张纯虚构脱敏演示截图** | ⏳ 待办 | 使用纯虚构演示库截取 `AI 问答台` 与 `知识库分栏` 回填 `README.md` |

## 三、阶段 2：生态破圈与企业信任（进展更新）

| # | 任务 | 状态 | 具体产出 |
| :--- | :--- | :--- | :--- |
| 2.1 | **MCP Registry `server.json`** | ✅ 文件已就绪 | `server.json`（基于 `2025-12-11` 官方 schema，`streamable-http`），待按需手动提交外部 Registry |
| 2.2 | **Release SBOM + 无密钥 Attestation** | ✅ 已完成并两次实跑成功 | `.github/workflows/release.yml` 已接入 `anchore/sbom-action@v0` + `actions/attest-build-provenance@v1` + `actions/attest@v4`，`v0.1.10` 与 `v0.1.11` 两个镜像均已通过 |
| 2.3 | **查询专用 `skills/ai-kb-query/SKILL.md`** | ✅ 已完成 | `npx skills add --list` 实测识别双 Skill，已纳入 `check-version-sync.py`（提交 `2985880`） |
| 2.4 | **极简 `aikb_cli.py`（`--json` 输出）** | ✅ 已完成 | `ready` / `projects` / `search` 实测全部 `HTTP 200`（提交 `2985880`） |

> 原阶段 2/3 详细验收与阶段 3 规划（一键导出 `SKILL.md` 知识胶囊、A2A `agent-card.json`、固定 digest `.devcontainer`）维持下文不变。

---

## 四、阶段 3：差异化产品创新（面向企业与开源口碑的杀手锏）

> 目标：从「好用的知识库」跃升为 **「为全公司 AI Agent 生产可验证技能包的记忆中枢」**。

| # | 创新方向 | 状态 | 关键技术边界与产出 |
| :--- | :--- | :--- | :--- |
| 3.1 | **一键导出「知识胶囊」（`SKILL.md` Bundle）** | ✅ 已完成 | 规格见 `specs/skill-export/spec.md`；后端 `GET /api/v1/workspace/projects/{project_id}/export-skill`（走 OpenFGA + 发布可见性校验 + `redact_text_local` 二次脱敏 + 无 `allowed-tools` + 审计 `workspace:export_skill`），前端知识库页已加 `导出 Skill` 按钮，已补单元测试 |
| 3.2 | **只读 A2A Agent Card（`/.well-known/agent-card.json`）** | ✅ 已完成 | 按 A2A v1.0 规范实现 `GET /.well-known/agent-card.json`（含 `supportedInterfaces` / `capabilities` / `defaultInputModes` / `defaultOutputModes` / `skills` / `securitySchemes`），已补 Caddy 开发/生产路由与单测 |
| 3.3 | **固定 digest `.devcontainer/devcontainer.json`** | ✅ 已完成 | 基础镜像锁定实测 digest `mcr.microsoft.com/devcontainers/python:3.12-bookworm@sha256:810cf704128b9d4fa64dc14576335655340871e7a2c046bb08f7952549cb92c5`，含 Node 22 / uv / pnpm |

---

## 五、明确不纳入本蓝图的暂缓项（防范围失控）

以下项继续维持 [deferred-heavy-items.md](./deferred-heavy-items.md) §6 的暂缓结论，**不在本蓝图中提前施工**：
- 常驻 `authz_outbox` 后台补偿 Worker
- 向量 `index_version` 蓝绿切换
- `ingest_jobs` 可重放载荷持久化
- `linux/arm64` 多架构正式镜像构建
- 本地安装重型 `MinerU` / `Docling` / `WeKnora DocReader` 或整套替换知识引擎
- GCP Cloud Run 托管路线正式落地（仍仅预研）

---

## 六、执行节奏建议

1. **第一批（立刻可做）**：`1.1` → `1.2` → `1.4` → `1.3`（纯文档/门户/脱敏素材，零代码风险，做完立刻看到效果）。
2. **试点门槛并行**：先完成 [deferred-heavy-items.md](./deferred-heavy-items.md) §7 的 **干净 VM 空卷冷启动 + 跨组件新实例灾备恢复 + 有标注 `seed_evals.jsonl` 跑分**，再决定是否大范围推广。
3. **第二批（生态破圈）**：`2.3`（查询 Skill）→ `2.2`（SBOM + Cosign）→ `2.1`（MCP Registry）→ `2.4`（`aikb` CLI）。
4. **第三批（产品杀手锏）**：先写 `specs/skill-export/` 规格，再做 `3.1`（一键导出 `SKILL.md` 知识胶囊）。
