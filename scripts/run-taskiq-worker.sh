#!/usr/bin/env bash
# 独立启动 Taskiq 异步入库与夜间墓碑清理 Worker（连接 Valkey Streams）
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export VALKEY_URL="${VALKEY_URL:-redis://127.0.0.1:16379/0}"

cd "$ROOT_DIR/services/api"
exec PYTHONPATH="$ROOT_DIR/services/ingestion/src" uv run taskiq worker ingestion.worker:broker --workers 2
