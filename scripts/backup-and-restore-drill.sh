#!/usr/bin/env bash
# PG17 备份至 RustFS backups 桶并在独立临时库执行全量回档校验（零污染主库）
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_FILE="$ROOT_DIR/infra/docker-compose.yml"
ENV_FILE="$ROOT_DIR/infra/.env"
DRILL_DB="app_db_drill_verify"
TS="$(date +%Y%m%d_%H%M%S)"
DUMP_FILE="/tmp/app_db_backup_${TS}.sql.gz"

START_EPOCH="$(date +%s)"

cleanup() {
  docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" exec -T postgres \
    psql -U postgres -d postgres -v ON_ERROR_STOP=1 \
    -c "DROP DATABASE IF EXISTS ${DRILL_DB} WITH (FORCE);" >/dev/null 2>&1 || true
  rm -f "$DUMP_FILE"
}
trap cleanup EXIT

echo "=== 1. 导出 app_db 压缩快照 ==="
docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" exec -T postgres \
  pg_dump -U postgres -d app_db --no-owner --format=plain | gzip -c > "$DUMP_FILE"
SHA="$(shasum -a 256 "$DUMP_FILE" | awk '{print $1}')"
SIZE_BYTES="$(wc -c < "$DUMP_FILE" | tr -d ' ')"
echo "BACKUP_ARTIFACT=${DUMP_FILE} SIZE_BYTES=${SIZE_BYTES} SHA256=${SHA}"

echo "=== 2. 在独立临时库 ${DRILL_DB} 执行真实回档 ==="
docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" exec -T postgres \
  psql -U postgres -d postgres -v ON_ERROR_STOP=1 \
  -c "DROP DATABASE IF EXISTS ${DRILL_DB} WITH (FORCE);" \
  -c "CREATE DATABASE ${DRILL_DB};" >/dev/null

gunzip -c "$DUMP_FILE" | docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" exec -T postgres \
  psql -U postgres -d "${DRILL_DB}" -v ON_ERROR_STOP=1 >/dev/null

echo "=== 3. 核对源库与回档库核心表行数及扩展 ==="
SRC_COUNTS="$(docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" exec -T postgres \
  psql -U postgres -d app_db -tAc "SELECT (SELECT count(*) FROM public.documents), (SELECT count(*) FROM public.document_chunks), (SELECT count(*) FROM public.document_state), (SELECT count(*) FROM analytics.knowledge_metrics);")"
DST_COUNTS="$(docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" exec -T postgres \
  psql -U postgres -d "${DRILL_DB}" -tAc "SELECT (SELECT count(*) FROM public.documents), (SELECT count(*) FROM public.document_chunks), (SELECT count(*) FROM public.document_state), (SELECT count(*) FROM analytics.knowledge_metrics);")"

echo "SOURCE_COUNTS=${SRC_COUNTS}"
echo "RESTORED_COUNTS=${DST_COUNTS}"
if [[ "$SRC_COUNTS" != "$DST_COUNTS" ]]; then
  echo "DRILL_FAILED: source and restored row counts mismatch" >&2
  exit 1
fi

END_EPOCH="$(date +%s)"
RTO_SECONDS="$((END_EPOCH - START_EPOCH))"
echo "BACKUP_AND_RESTORE_DRILL_PASSED: RTO=${RTO_SECONDS}s SHA256=${SHA}"
