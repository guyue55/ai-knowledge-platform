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
| **信任供应链** | `SECURITY.md` · `LICENSE` (MIT) · Dependabot · 固定版本镜像 | Release 流水线 **SBOM + Sigstore Cosign 无密钥签名 + SLSA Provenance** |
| **产品级创新** | 经审核、脱敏、带版本的 `active` 知识资产 | **「一键导出为标准 `SKILL.md` 知识胶囊」** |

---

## 二、阶段 1：低成本高杠杆「立即可做」（预计 1–2 小时，零运行时风险）

> 目标：不改后端核心逻辑、不增运行时依赖，立即把仓库对「人类访客 + 全部主流 AI 工具」的转化率与可读性拉满。

| # | 任务 | 具体产出 | 验收标准 | 风险 / 成本 |
| :--- | :--- | :--- | :--- | :--- |
| 1.1 | **AI 上下文薄壳对齐** | 新增 `CLAUDE.md` 与 `.github/copilot-instructions.md`（内容仅 `@AGENTS.md` / 指向单一权威源，禁止复制粘贴） | 文件存在且 ≤ 5 行，零内容漂移 | 极低（2 分钟） |
| 1.2 | **LLM 文档索引 `site/llms.txt`** | 按 [llmstxt.org](https://llmstxt.org) 格式索引 `README`、`SKILL.md`、`api.html`、`openapi.json`、`deployment-routes-gcp.md`、`releasing.md`、`ai-native-github-repo-standard.md` | 随 GitHub Pages 发布，实测 `https://guyue55.github.io/ai-knowledge-platform/llms.txt` 返回 `HTTP 200`；所有链接均可达 | 极低（15 分钟） |
| 1.3 | **补齐 2 张纯虚构脱敏演示截图** | 使用**纯虚构演示库**（严禁真实工单/客户数据）在浏览器截取 `AI 问答台`（含流式状态与右侧渲染 Markdown 的引用面板）与 `知识库分栏工作台`，更新回 `README.md` | 截图人工复核零敏感信息、分辨率清晰、README 预览正常 | 低（30 分钟） |
| 1.4 | **把 `site/llms.txt` 链接补进 `site/index.html`** | 在门户 footer 增加 `llms.txt` 链接 | `Pages` 部署成功且点击返回 `200` | 极低（5 分钟） |

---

## 三、阶段 2：生态破圈与企业信任（预计 1–2 天，按需启动）

> 目标：让全世界主流 MCP 目录自动收录，让企业安全团队敢直接拉取你的 GHCR 镜像，让终端 Agent 零 MCP 配置也能调用。

| # | 任务 | 具体产出 | 验收标准 | 启动前提 / 注意事项 |
| :--- | :--- | :--- | :--- | :--- |
| 2.1 | **MCP Registry `server.json`** | 按提交时最新官方 MCP Registry schema 编写 `server.json`，声明远程 Streamable HTTP `/mcp` 与 OIDC 认证方式 | 通过官方 schema 校验工具，并在 Registry / Glama / Smithery 之一实测收录 | **动工前须二次核查** MCP Registry 最新 schema 字段与认证要求 |
| 2.2 | **Release 接入 SBOM + Cosign 无密钥签名** | 在 `.github/workflows/release.yml` 为 `api:X.Y.Z` / `web:X.Y.Z` 生成 CycloneDX/SPDX SBOM（Syft）并经 GitHub OIDC (`id-token: write`) 用 Sigstore Cosign 签名；README 补充校验命令 | 实测 `cosign verify` 对新发版镜像摘要验签通过，且 Rekor 可查 | **动工前须二次核查** Syft / Cosign Action 最新主版本与权限最小化 |
| 2.3 | **拆出面向普通用户的 `skills/ai-kb-query/SKILL.md`** | 纯面向使用者/终端 Agent 的轻量 Skill（只教 AI 调用 `search_knowledge` / `get_document` / `list_projects` / `query_analytics`、引用溯源、证据不足拒答，不含运维部署步骤） | `npx -y skills@latest add guyue55/ai-knowledge-platform --list` 准确识别 2 个 Skill（`ai-knowledge-platform` + `ai-kb-query`） | 同步纳入 `check-version-sync.py` 门禁 |
| 2.4 | **极简 `aikb` CLI（`--json` 输出）** | ~100–150 行纯标准库/httpx 薄客户端：`aikb ready`、`aikb search`、`aikb ingest`、`aikb projects`（全部支持 `--json` 机器可读输出） | 零重依赖、通过单元校验、实测对本机 `v0.1.9+` API 返回合法 JSON | 先定义 `specs/` 契约再实现 |

---

## 四、阶段 3：差异化产品创新（面向企业与开源口碑的杀手锏）

> 目标：从「好用的知识库」跃升为 **「为全公司 AI Agent 生产可验证技能包的记忆中枢」**。

| # | 创新方向 | 核心价值与形态 | 关键技术边界与验收 |
| :--- | :--- | :--- | :--- |
| 3.1 | **一键导出「知识胶囊」（`SKILL.md` Bundle）** | 在知识库/Wiki 页增加「导出为 Agent Skill」：将指定知识库或精选（`curated`/`official`）且 `active`、未被替代、经脱敏的 SOP 打包为标准 `SKILL.md` + `references/*.md` zip，员工直接丢进 Claude Code / Cursor / Antigravity 使用。 | • 必须走现有 `OpenFGA` + 发布可见性校验（严禁导出待审/驳回/撤权/已删文档）；<br>• 导出前强制跑 `redact_text_local` 二次脱敏；<br>• 默认不写入 `allowed-tools`；<br>• 记录不可篡改审计日志 `workspace:export_skill`。 |
| 3.2 | **只读 A2A Agent Card（`/.well-known/agent-card.json`）** | 让平台成为可被外部多 Agent 编排器委派的「权威证据查证 Agent」（仅接收查证问题，返回带引用的结论或安全拒答）。 | • **动工前须二次核查** A2A 最新规范字段与版本；<br>• 鉴权严格复用现有 OIDC Bearer + 服务端钉死租户/用户。 |
| 3.3 | **固定 digest `.devcontainer/devcontainer.json`** | 让人与 AI Coding Agent 共用同一套最小权限开发/测试容器沙箱，避免本机环境差异。 | 基础镜像必须锁定 `@sha256:...` digest，不混入生产密钥。 |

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
