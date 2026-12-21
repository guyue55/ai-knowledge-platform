# 贡献指南（Contributing）

感谢关注并参与 AI知识库 项目！在提交代码或文档前，请先阅读 [AGENTS.md](./AGENTS.md) 与 [行为准则](./CODE_OF_CONDUCT.md)；提问与求助请见 [SUPPORT.md](./SUPPORT.md)，问题反馈请使用 `.github/ISSUE_TEMPLATE/` 中的结构化表单。

## 开发环境要求

- **Python**：`uv` 管理依赖（`services/api`、`packages/shared-py`、`services/ingestion`）
- **Node.js / Frontend**：Node 22 + `pnpm` 11（`apps/web`）
- **基础设施**：Docker Compose v2（参考 [infra/.env.example](./infra/.env.example) 与 [README.md](./README.md)）

## 提交规范

- Git Commit Message 统一使用中文说明，格式为：
  `type(scope): 中文说明`
  例如：`fix(web): 修复窄屏下文档表格标题列挤压问题`
- 常用 `type`：`feat`、`fix`、`docs`、`chore`、`refactor`、`test`。

## 提交 PR 前必检

请确保本地通过以下检查：

```bash
# 全量静态检查、Cube 自检、Alembic RLS 校验、单测、前端构建与评测集校验
./scripts/verify-all.sh

# 空白字符与格式检查
git diff --check
```

## 安全与架构红线

- 不得绕过或弱化 PostgreSQL `FORCE ROW LEVEL SECURITY`、OpenFGA 鉴权与租户成员停用拦截。
- 不得提交 `.env`、私钥、真实 API Key 或包含敏感信息的调试日志。
- 新增重型本地镜像/模型依赖前，请先评估磁盘与内存占用并同步更新 `docs/plans/deferred-heavy-items.md`。
