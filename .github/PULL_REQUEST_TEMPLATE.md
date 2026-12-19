## 变更说明

<!-- 简述本次变更解决的问题、背景或新增能力 -->

## 影响范围

- [ ] 后端 API / 数据库迁移（`services/api` / `packages/shared-py`）
- [ ] 文档解析 / 异步入库（`services/ingestion`）
- [ ] 前端工作台（`apps/web`）
- [ ] 语义层 / 评测 / 基础设施（`semantic/` / `evals/` / `infra/`）
- [ ] 文档 / CI（`docs/` / `.github/`）

## 自检清单

- [ ] 提交信息符合 `type(scope): 中文说明`
- [ ] 已运行 `./scripts/verify-all.sh` 并通过（或说明未运行原因）
- [ ] 已运行 `git diff --check`
- [ ] 未提交 `.env`、真实密钥或无关文件
- [ ] 未弱化 RLS / OpenFGA 多租户权限边界
