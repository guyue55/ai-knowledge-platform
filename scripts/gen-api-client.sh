#!/bin/bash
set -euo pipefail

# 从 FastAPI 唯一真相源导出 OpenAPI 契约至 apps/web/openapi.json（无需启动服务）
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR/services/api"
uv run python -c "
import json
from pathlib import Path
from api.main import app

out = Path('../../apps/web/openapi.json')
out.write_text(json.dumps(app.openapi(), ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
print('Exported OpenAPI schema to', out.resolve())
"
