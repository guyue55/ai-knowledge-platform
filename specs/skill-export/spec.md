# Knowledge Capsule (`SKILL.md` Bundle) Export Spec

## 1. Goal
将指定知识库中**当前用户有权访问、已发布、未被替代、经二次本地脱敏**的知识文档，一键导出为符合 [agentskills.io](https://agentskills.io) 规范的标准 `SKILL.md` zip 压缩包（含 `SKILL.md` 与 `references/*.md`），供 Claude Code / Cursor / Codex / Antigravity 按需加载。

## 2. API Contract
- `GET /api/v1/workspace/projects/{project_id}/export-skill`
  - 鉴权：复用现有 OIDC Bearer（`WorkspaceUserDep`）
  - 可选查询参数：
    - `authority_tier`: `all` | `curated` | `official` | `reference`（默认 `all`；传 `curated` 时仅导出 `curated` 与 `official`）
  - 成功响应：`200 OK`，`Content-Type: application/zip`，`Content-Disposition: attachment; filename="<slug>-skill.zip"`
  - 错误响应：
    - `403 Forbidden`：当前用户对 `project_id` 无 `viewer` 权限
    - `404 Not Found`：知识库不存在，或过滤后无任何可导出的已发布授权文档

## 3. Security & Correctness Invariants
1. **权限零绕过**：必须先校验 `project:{project_id}` 的 `viewer` 关系，再对每篇候选文档做 `OpenFGA.batch_check` `viewer` 过滤。
2. **发布可见性一致**：仅选取 `document_state.status = 'active'`、`d.superseded_by IS NULL`，且排除 `review_status IN ('pending', 'rejected')` 的当前候选版本（与 Web 详情 / RAG / MCP 一致）。
3. **二次脱敏（Defense in Depth）**：导出前对每篇文档标题与正文强制执行 `redact_text_local(...)`。
4. **安全 Frontmatter**：`SKILL.md` 的 YAML frontmatter 仅含 `name`、`description`、`metadata`，**严禁**写入 `allowed-tools` 或任何可执行脚本/凭据。
5. **路径安全**：`references/*.md` 文件名仅使用消毒后的 `doc_id`（`[a-zA-Z0-9_-]`），绝不拼接用户原始标题到文件路径，防 Zip Slip。
6. **不可篡改审计**：每次成功导出写入 `audit.audit_events`（`action='workspace:export_skill'`，`resource_type='project'`，`detail={'doc_count': ..., 'authority_tier': ...}`）。
7. **上限保护**：单次导出最多 `100` 篇活跃文档（按权威等级与更新时间排序），避免超大内存占用。
