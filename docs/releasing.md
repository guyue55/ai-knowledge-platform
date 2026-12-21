# 版本发布指南（Releasing）

本项目采用 [语义化版本（SemVer）](https://semver.org/lang/zh-CN/)，Git Tag 格式为 `vX.Y.Z`（预发布版本如 `v0.2.0-rc.1`）。

## 一、需要保持版本一致的目标（脚本自动强校验）

`scripts/check-version-sync.py` 已作为 CI 与 Release 的统一门禁，自动校验以下 **17 处**版本目标及 `CHANGELOG.md` 章节：

1. **5 处核心声明**：
   - `services/api/pyproject.toml`（`[project].version`）
   - `services/ingestion/pyproject.toml`（`[project].version`）
   - `packages/shared-py/pyproject.toml`（`[project].version`）
   - `apps/web/package.json`（`"version"`）
   - `services/api/src/api/main.py`（`FastAPI(..., version="...")`）
2. **2 份锁文件中的 4 处本地 editable 包**（防 `uv sync --frozen` 失败）：
   - `services/api/uv.lock`（`api-orchestrator`、`shared-py`）
   - `services/ingestion/uv.lock`（`ingestion-worker`、`shared-py`）
3. **文档门户 `site/index.html` 的 4 处版本引用**：
   - `Release vX.Y.Z` 徽章、Release 下载链接、`ghcr.io/.../api:X.Y.Z`、`ghcr.io/.../web:X.Y.Z`
4. **Agent Skills 的 3 处版本引用**：
   - `skills/ai-knowledge-platform/SKILL.md`（frontmatter `metadata.version`、部署示例 `APP_VERSION=X.Y.Z`）
   - `skills/ai-kb-query/SKILL.md`（frontmatter `metadata.version`）
5. **MCP Registry 声明与自动发布（1 处）**：
   - `server.json`（`"version"`，遵循官方 `2025-12-11` schema；正式 Release 由 `release.yml` 末尾通过 `workflow_call` 串联 `.github/workflows/publish-mcp.yml` 无密钥同步至官方 MCP Registry，也可手动触发 `dry_run` 仅校验）
6. **发版日志（传 `--tag` 时强校验）**：
   - [CHANGELOG.md](../CHANGELOG.md) 必须包含非空的 `## [X.Y.Z]` 章节。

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
2. **同步更新版本目标、OpenAPI 与更新日志**：
   - 更新上述 5 处声明、2 份 `uv.lock` 本地包、`site/index.html`、双 `SKILL.md` 与 `server.json` 为目标版本 `X.Y.Z`；
   - **锁文件防误改**：`uv.lock` 中第三方依赖 `markitdown` 等可能与项目版本号撞号（如 `0.1.10`），**严禁全局字符串替换 `version = "..."`**，必须按 `name = "api-orchestrator" | "ingestion-worker" | "shared-py"` 精准替换；
   - **重新导出 OpenAPI 契约**（版本变化或增删路由时必做）：
     ```bash
     (cd services/api && .venv/bin/python -c 'import json, pathlib; from api.main import app; pathlib.Path("../../apps/web/openapi.json").write_text(json.dumps(app.openapi(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")')
     ```
   - 若 HTTP 路由总数发生变化，同步更新 `site/llms.txt` 中的路径数说明（及按需更新 `README.md` 示例版本号）；
   - 更新 [CHANGELOG.md](../CHANGELOG.md)，在 `[Unreleased]` 下新增 `[X.Y.Z] - YYYY-MM-DD` 章节（须与真实提交对齐，不编造变更）。
3. **执行本地发版前门禁**：
   ```bash
   python3 scripts/check-version-sync.py --tag vX.Y.Z
   (cd services/api && uv lock --check --offline)
   (cd services/ingestion && uv lock --check --offline)
   git diff --check
   # 涉及代码变更时须同时通过：
   ./scripts/verify-all.sh
   ```
4. **提交变更、打附注 Tag 并推送**：
   ```bash
   git add -A
   git commit -m "chore(release): 发布 vX.Y.Z 版本并同步本地包锁文件版本号"
   git tag -a vX.Y.Z -m "Release vX.Y.Z"
   git push origin main && git push origin vX.Y.Z
   ```
5. **远端全链路验收**：
   - 确认 GitHub Actions `Release`（`verify` + 双架构原生构建矩阵 `publish-images`（`ubuntu-24.04` / `ubuntu-24.04-arm`）+ `merge-manifest` + `create-release` + `publish-mcp`）、`CI` 与 `Deploy Docs Portal (GitHub Pages)` 全部 `success`；
   - 确认 GHCR 双架构 Manifest Index（`linux/amd64` + `linux/arm64` + 各架构 `attestation-manifest`）已推送：
     - `ghcr.io/guyue55/ai-knowledge-platform/api:X.Y.Z`（及 `X.Y`、`latest`，预发布除外）
     - `ghcr.io/guyue55/ai-knowledge-platform/web:X.Y.Z`（及 `X.Y`、`latest`，预发布除外）
     ```bash
     docker buildx imagetools inspect ghcr.io/guyue55/ai-knowledge-platform/api:X.Y.Z
     docker buildx imagetools inspect ghcr.io/guyue55/ai-knowledge-platform/web:X.Y.Z
     ```
   - 确认 GitHub Release 页面已生成且变更说明非空（预发布 Tag 自动标记为 `Pre-release`）；
   - 实测 `https://guyue55.github.io/ai-knowledge-platform/`（及 `api.html`、`openapi.json`、`llms.txt`）返回 `HTTP 200` 且首页显示 `Release vX.Y.Z`；
   - **三端 OpenAPI 摘要对齐**：核对 `repo`（`apps/web/openapi.json`）、本机 `live`（`http://127.0.0.1:8000/openapi.json`，修改代码后须重启无热重载的本机 `uvicorn`）与 `pages`（`https://guyue55.github.io/ai-knowledge-platform/openapi.json`）的版本、路径数与规范化 SHA-256 摘要完全一致；
   - **供应链来源证明验签**（`v0.1.19+` 由 BuildKit 原生为各架构内嵌 SPDX SBOM 与 SLSA v1 Provenance，并对合并后的 OCI Index Digest 签发顶层 `attest-build-provenance`）：
     ```bash
     gh attestation verify oci://ghcr.io/guyue55/ai-knowledge-platform/api:X.Y.Z --owner guyue55
     gh attestation verify oci://ghcr.io/guyue55/ai-knowledge-platform/web:X.Y.Z --owner guyue55
     ```
   - **本机就绪检查**：重启 `uvicorn` 后实测 `GET http://127.0.0.1:8000/api/v1/ready` 返回 `ready`（确认迁移版本与 OpenFGA store/model 均正常）；
   - 交付时注明未做项（如 `services/ingestion` 重型 `docling` 镜像未自动构建、GHCR 包匿名可见性需在 Package 设置确认 Public）。

## 三、暂不自动构建的镜像

- `services/ingestion/Dockerfile` 包含重型 `docling` 依赖（体积大、构建耗时久），当前未纳入自动 Release 构建；如需启用，须先确认 runner 磁盘预算与独立构建策略（详见 [deferred-heavy-items.md](./plans/deferred-heavy-items.md)）。

## 四、发布异常与回滚

- **发布前发现问题**：修复后按新补丁版本（如 `vX.Y.(Z+1)`）重新发布，不强制覆盖已有公开 Tag。
- **生产回滚**：将部署侧 `api` / `taskiq-worker` / `web` 镜像 Tag 切回上一稳定版本（如 `X.Y.(Z-1)`）；若涉及 Alembic 迁移，须先评估兼容性与数据库备份回档策略（参考 `scripts/backup-and-restore-drill.sh`）。
