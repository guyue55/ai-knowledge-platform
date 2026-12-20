#!/bin/bash
set -euo pipefail

# 全仓一键工程与安全回归验收脚本（涵盖静态语法、Cube 驱动、Alembic RLS、全量单测、前端构建）
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"
export UV_INDEX_URL="${UV_INDEX_URL:-https://mirrors.aliyun.com/pypi/simple/}"

echo "=== 1. Bash & Infra Config Checks ==="
bash -n infra/postgres/01-init.sh
bash -n infra/postgres/02-harden-grants.sh
bash -n scripts/backup-and-restore-drill.sh
bash -n scripts/run-taskiq-worker.sh
python3 - <<'PY'
import re, pathlib, yaml, xml.etree.ElementTree as ET
root = pathlib.Path(".")
compose_text = (root / "infra/docker-compose.yml").read_text()
prod_compose_text = (root / "infra/docker-compose.prod.yml").read_text()
yaml.safe_load(compose_text)
yaml.safe_load(prod_compose_text)
assert ":latest" not in compose_text
assert ":latest" not in prod_compose_text
env_compose = set(re.findall(r"\$\{([A-Z0-9_]+)", compose_text + "\n" + prod_compose_text))
env_example = set(re.findall(r"^([A-Z0-9_]+)=", (root / "infra/.env.example").read_text(), re.M))
env_example_all = set(re.findall(r"^(?:#\s*)?([A-Z0-9_]+)=", (root / "infra/.env.example").read_text(), re.M))
# KEYCLOAK_URL / RUSTFS_ENDPOINT 仅用于宿主机脚本，容器编排内强制使用服务名地址
host_only_env = {"KEYCLOAK_URL", "RUSTFS_ENDPOINT"}
assert not (env_compose - env_example_all), f"Missing in .env.example: {sorted(env_compose - env_example_all)}"
assert not (env_example - env_compose - host_only_env), f"Unused in .env.example: {sorted(env_example - env_compose - host_only_env)}"
cfg = ET.fromstring((root / "infra/clickhouse/low-memory.xml").read_text())
usr = ET.fromstring((root / "infra/clickhouse/low-memory-users.xml").read_text())
assert cfg.find("profiles") is None and cfg.find("background_pool_size") is None
assert usr.find("profiles") is not None
print("INFRA_CHECKS_PASSED:", len(env_example), "env vars")
PY

echo "=== 2. Cube v1.8.35 Fail-Closed & RLS Driver Self-Check ==="
node - <<'JS'
const assert = require('assert');
const cube = require('./semantic/cube/cube.js');
delete process.env.CUBEJS_ALLOWED_CUBES;
assert.throws(() => cube.queryRewrite({ measures: ['A.c'] }, { securityContext: { tenant_id: 't1' } }), /CUBEJS_ALLOWED_CUBES/);
process.env.CUBEJS_ALLOWED_CUBES = 'TicketMetricsView';
const q = cube.queryRewrite({ segments: ['TicketMetricsView.done'] }, { securityContext: { tenant_id: 't1' } });
assert.deepStrictEqual(q.filters, [{ member: 'TicketMetricsView.tenantId', operator: 'equals', values: ['t1'] }]);
console.log('CUBE_SELF_CHECK_PASSED');
JS

echo "=== 3. Backend Lint, Alembic RLS SQL & Pytest ==="
(
  cd services/api
  uv run ruff check src tests ../../packages/shared-py ../../services/ingestion/src ../../services/ingestion/tests ../../scripts/check-rls-isolation.py ../../scripts/publish-openfga-model.py ../../scripts/init-keycloak-realm.py
  RLS_CNT=$(uv run alembic upgrade head --sql | grep -c "FORCE ROW LEVEL SECURITY")
  test "$RLS_CNT" -eq 17
  PYTHONPATH=../../services/ingestion/src uv run pytest tests ../../packages/shared-py/tests ../../services/ingestion/tests -v
)

echo "=== 4. Frontend Typecheck & Production Build ==="
(cd apps/web && pnpm test && pnpm typecheck && pnpm build)

echo "=== 5. Eval Datasets & Trajectories Integrity ==="
python3 evals/runners/run_trajectory_evals.py

echo "=== ALL_VERIFY_CHECKS_PASSED ==="
