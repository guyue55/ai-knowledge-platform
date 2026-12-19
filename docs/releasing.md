# 版本发布指南（Releasing）

本项目采用 [语义化版本（SemVer）](https://semver.org/lang/zh-CN/)，Git Tag 格式为 `vX.Y.Z`（预发布版本如 `v0.2.0-rc.1`）。

## 一、需要保持版本一致的文件（共 5 处）

每次发版前，确保以下文件版本号完全一致，并可通过脚本自动校验：

1. `services/api/pyproject.toml`（`[project].version`）
2. `services/ingestion/pyproject.toml`（`[project].version`）
3. `packages/shared-py/pyproject.toml`（`[project].version`）
4. `apps/web/package.json`（`"version"`）
5. `services/api/src/api/main.py`（`FastAPI(..., version="...")`）

同步更新锁文件中的本地包版本号（避免 `uv sync --frozen` 失败）：
- `services/api/uv.lock`（`api-orchestrator`、`shared-py`）
- `services/ingestion/uv.lock`（`ingestion-worker`、`shared-py`）

校验命令：

```bash
python3 scripts/check-version-sync.py --tag vX.Y.Z
```

## 二、标准发布步骤

1. **确认工作区干净且位于最新 `main`**：
   ```bash
   git checkout main
   git pull origin main
   git status --short
   ```
2. **更新版本号与更新日志**：
   - 将上述 5 处版本号更新为目标版本 `X.Y.Z`；
   - 更新 [CHANGELOG.md](../CHANGELOG.md)，将 `[Unreleased]` 下本次变更归入 `[X.Y.Z] - YYYY-MM-DD`。
3. **执行本地发版前全量门禁**：
   ```bash
   python3 scripts/check-version-sync.py --tag vX.Y.Z
   ./scripts/verify-all.sh
   git diff --check
   ```
4. **提交变更并推送到 `main`**（等待 GitHub Actions `CI` 变绿）：
   ```bash
   git add -A
   git commit -m "chore(release): 发布 vX.Y.Z 版本"
   git push origin main
   ```
5. **创建带附注的 Git Tag 并推送，触发自动发布流水线**：
   ```bash
   git tag -a vX.Y.Z -m "Release vX.Y.Z"
   git push origin vX.Y.Z
   ```
6. **确认 `.github/workflows/release.yml` 全部通过**：
   - 版本一致性与 `vX.Y.Z` Tag 格式校验；
   - 后端 Ruff / pytest / Alembic `16` 处 `FORCE RLS` / Cube Fail-Closed & 前端 Typecheck / Build；
   - 构建并推送 Docker 镜像至 GHCR：
     - `ghcr.io/guyue55/ai-knowledge-platform/api:X.Y.Z`（及 `latest`，预发布除外）
     - `ghcr.io/guyue55/ai-knowledge-platform/web:X.Y.Z`（及 `latest`，预发布除外）
   - 自动创建 GitHub Release 并生成变更说明（预发布 Tag 自动标记为 `Pre-release`）。

## 三、暂不自动构建的镜像

- `services/ingestion/Dockerfile` 包含重型 `docling` 依赖（体积大、构建耗时久），当前未纳入自动 Release 构建；如需启用，须先确认 runner 磁盘预算与独立构建策略（详见 [deferred-heavy-items.md](./plans/deferred-heavy-items.md)）。

## 四、发布异常与回滚

- **发布前发现问题**：修复后按新补丁版本（如 `vX.Y.(Z+1)`）重新发布，不强制覆盖已有公开 Tag。
- **生产回滚**：将部署侧 `api` / `taskiq-worker` / `web` 镜像 Tag 切回上一稳定版本（如 `X.Y.(Z-1)`）；若涉及 Alembic 迁移，须先评估兼容性与数据库备份回档策略（参考 `scripts/backup-and-restore-drill.sh`）。
