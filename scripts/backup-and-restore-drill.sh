#!/usr/bin/env bash
# PG17 全量导出 -> AWS SigV4 上传至 RustFS backups 桶 -> 从 RustFS 拉回校验 SHA256 -> 独立临时库回档对账（零污染主库）
set -euo pipefail
umask 077

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_FILE="$ROOT_DIR/infra/docker-compose.yml"
ENV_FILE="$ROOT_DIR/infra/.env"
TS="$(date +%Y%m%d_%H%M%S)"
RUN_ID="${TS}_$$"
DRILL_DB="app_db_drill_${RUN_ID}"
DUMP_FILE="/tmp/app_db_backup_${RUN_ID}.sql.gz"
RESTORED_DUMP="/tmp/app_db_restored_${RUN_ID}.sql.gz"
OBJECT_KEY="drills/${RUN_ID}/app_db_backup.sql.gz"

# 从 infra/.env 安全读取 POSTGRES_USER 与 RUSTFS_ENDPOINT（避免硬编码开发默认值）
PG_USER="$(grep -E '^POSTGRES_USER=' "$ENV_FILE" | tail -n 1 | cut -d= -f2- | tr -d '\r' || true)"
PG_USER="${PG_USER:-postgres}"

START_EPOCH="$(date +%s)"

cleanup() {
  for db_name in "$DRILL_DB" "openfga_db_drill_${RUN_ID}" "keycloak_db_drill_${RUN_ID}"; do
    docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" exec -T postgres \
      psql -U "$PG_USER" -d postgres -v ON_ERROR_STOP=1 \
      -c "DROP DATABASE IF EXISTS ${db_name} WITH (FORCE);" >/dev/null 2>&1 || true
  done
  rm -f "$DUMP_FILE" "$RESTORED_DUMP"
  rm -f "/tmp/openfga_db_backup_${RUN_ID}.sql.gz" "/tmp/keycloak_db_backup_${RUN_ID}.sql.gz"
  rm -f "/tmp/openfga_db_restored_${RUN_ID}.sql.gz" "/tmp/keycloak_db_restored_${RUN_ID}.sql.gz"
}
trap cleanup EXIT

echo "=== 1. 导出 app_db 压缩快照（及可选附属库 openfga_db / keycloak_db） ==="
docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" exec -T postgres \
  pg_dump -U "$PG_USER" -d app_db --no-owner --format=plain | gzip -c > "$DUMP_FILE"
SHA="$(shasum -a 256 "$DUMP_FILE" | awk '{print $1}')"
SIZE_BYTES="$(wc -c < "$DUMP_FILE" | tr -d ' ')"
echo "BACKUP_ARTIFACT=${DUMP_FILE} SIZE_BYTES=${SIZE_BYTES} SHA256=${SHA}"

for aux_db in openfga_db keycloak_db; do
  if docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" exec -T postgres \
    psql -U "$PG_USER" -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='${aux_db}';" | grep -q 1; then
    aux_dump="/tmp/${aux_db}_backup_${RUN_ID}.sql.gz"
    docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" exec -T postgres \
      pg_dump -U "$PG_USER" -d "$aux_db" --no-owner --format=plain | gzip -c > "$aux_dump"
    echo "AUX_BACKUP_ARTIFACT=${aux_dump} SIZE_BYTES=$(wc -c < "$aux_dump" | tr -d ' ')"
  fi
done

echo "=== 2. 上传快照至 RustFS backups 桶并拉回校验 SHA256（含附属库） ==="
python3 - "$ENV_FILE" "$DUMP_FILE" "$RESTORED_DUMP" "$OBJECT_KEY" "$RUN_ID" <<'PY'
import datetime, hashlib, hmac, pathlib, sys, urllib.parse, urllib.request

env_file, src_path, dst_path, key, ts = sys.argv[1:6]
kv = {}
for line in pathlib.Path(env_file).read_text(encoding="utf-8").splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        kv[k.strip()] = v.strip()

ak = kv["RUSTFS_ACCESS_KEY"]
sk = kv["RUSTFS_SECRET_KEY"]
endpoint = kv.get("RUSTFS_ENDPOINT", "http://127.0.0.1:9000").rstrip("/")
host = urllib.parse.urlparse(endpoint).netloc
bucket = "backups"
region = "us-east-1"

def sign_request(method: str, path: str, payload: bytes) -> urllib.request.Request:
    now = datetime.datetime.now(datetime.UTC)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    payload_hash = hashlib.sha256(payload).hexdigest()
    canonical_headers = f"host:{host}\nx-amz-content-sha256:{payload_hash}\nx-amz-date:{amz_date}\n"
    signed_headers = "host;x-amz-content-sha256;x-amz-date"
    canonical_request = f"{method}\n{path}\n\n{canonical_headers}\n{signed_headers}\n{payload_hash}"
    credential_scope = f"{date_stamp}/{region}/s3/aws4_request"
    string_to_sign = f"AWS4-HMAC-SHA256\n{amz_date}\n{credential_scope}\n{hashlib.sha256(canonical_request.encode()).hexdigest()}"

    def _sign(k: bytes, msg: str) -> bytes:
        return hmac.new(k, msg.encode("utf-8"), hashlib.sha256).digest()

    signing_key = _sign(_sign(_sign(_sign(("AWS4" + sk).encode("utf-8"), date_stamp), region), "s3"), "aws4_request")
    signature = hmac.new(signing_key, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    auth = f"AWS4-HMAC-SHA256 Credential={ak}/{credential_scope}, SignedHeaders={signed_headers}, Signature={signature}"
    req = urllib.request.Request(f"{endpoint}{path}", data=payload if method == "PUT" else None, method=method)
    req.add_header("x-amz-date", amz_date)
    req.add_header("x-amz-content-sha256", payload_hash)
    req.add_header("Authorization", auth)
    return req

def upload_and_verify(local_file: pathlib.Path, obj_key: str) -> bytes:
    raw = local_file.read_bytes()
    obj_path = f"/{bucket}/{obj_key}"
    with urllib.request.urlopen(sign_request("PUT", obj_path, raw), timeout=15) as resp:
        assert resp.status in (200, 201), f"PUT failed: {resp.status}"
    with urllib.request.urlopen(sign_request("GET", obj_path, b""), timeout=15) as resp:
        fetched = resp.read()
    assert hashlib.sha256(fetched).hexdigest() == hashlib.sha256(raw).hexdigest(), (
        f"RustFS round-trip SHA256 mismatch for {obj_key}"
    )
    print(f"RUSTFS_BACKUP_VERIFIED: s3://{bucket}/{obj_key} bytes={len(fetched)}")
    return fetched

# 幂等确保 backups 桶存在（兼容旧卷）
try:
    with urllib.request.urlopen(sign_request("PUT", f"/{bucket}", b""), timeout=10):
        pass
except urllib.error.HTTPError as exc:
    if exc.code not in (200, 409):
        raise

fetched_main = upload_and_verify(pathlib.Path(src_path), key)
pathlib.Path(dst_path).write_bytes(fetched_main)

for aux_db in ("openfga_db", "keycloak_db"):
    aux_file = pathlib.Path(f"/tmp/{aux_db}_backup_{ts}.sql.gz")
    if aux_file.exists():
        aux_fetched = upload_and_verify(aux_file, f"drills/{ts}/{aux_db}_backup.sql.gz")
        pathlib.Path(f"/tmp/{aux_db}_restored_{ts}.sql.gz").write_bytes(aux_fetched)
PY

echo "=== 3. 使用 RustFS 拉回快照在独立临时库 ${DRILL_DB} 执行真实回档 ==="
docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" exec -T postgres \
  psql -U "$PG_USER" -d postgres -v ON_ERROR_STOP=1 \
  -c "DROP DATABASE IF EXISTS ${DRILL_DB} WITH (FORCE);" \
  -c "CREATE DATABASE ${DRILL_DB};" >/dev/null

gunzip -c "$RESTORED_DUMP" | docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" exec -T postgres \
  psql -U "$PG_USER" -d "${DRILL_DB}" -v ON_ERROR_STOP=1 >/dev/null

echo "=== 4. 核对源库与回档库核心表/视图行数 ==="
SRC_COUNTS="$(docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" exec -T postgres \
  psql -U "$PG_USER" -d app_db -tAc "SELECT (SELECT count(*) FROM public.documents), (SELECT count(*) FROM public.document_chunks), (SELECT count(*) FROM public.document_state), (SELECT count(*) FROM analytics.knowledge_metrics);")"
DST_COUNTS="$(docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" exec -T postgres \
  psql -U "$PG_USER" -d "${DRILL_DB}" -tAc "SELECT (SELECT count(*) FROM public.documents), (SELECT count(*) FROM public.document_chunks), (SELECT count(*) FROM public.document_state), (SELECT count(*) FROM analytics.knowledge_metrics);")"

echo "SOURCE_COUNTS=${SRC_COUNTS}"
echo "RESTORED_COUNTS=${DST_COUNTS}"
if [[ "$SRC_COUNTS" != "$DST_COUNTS" ]]; then
  echo "DRILL_FAILED: source and restored row counts mismatch" >&2
  exit 1
fi

for aux_db in openfga_db keycloak_db; do
  aux_restored="/tmp/${aux_db}_restored_${RUN_ID}.sql.gz"
  if [[ -f "$aux_restored" ]]; then
    aux_drill_db="${aux_db}_drill_${RUN_ID}"
    echo "=== 5. 使用 RustFS 拉回快照在独立临时库 ${aux_drill_db} 执行真实回档 ==="
    docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" exec -T postgres \
      psql -U "$PG_USER" -d postgres -v ON_ERROR_STOP=1 \
      -c "DROP DATABASE IF EXISTS ${aux_drill_db} WITH (FORCE);" \
      -c "CREATE DATABASE ${aux_drill_db};" >/dev/null
    gunzip -c "$aux_restored" | docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" exec -T postgres \
      psql -U "$PG_USER" -d "${aux_drill_db}" -v ON_ERROR_STOP=1 >/dev/null
    AUX_SRC_TABLES="$(docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" exec -T postgres \
      psql -U "$PG_USER" -d "$aux_db" -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema='public';")"
    AUX_DST_TABLES="$(docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" exec -T postgres \
      psql -U "$PG_USER" -d "${aux_drill_db}" -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema='public';")"
    echo "AUX_DRILL=${aux_db} SOURCE_TABLES=${AUX_SRC_TABLES} RESTORED_TABLES=${AUX_DST_TABLES}"
    if [[ "$AUX_SRC_TABLES" != "$AUX_DST_TABLES" ]]; then
      echo "DRILL_FAILED: ${aux_db} table count mismatch" >&2
      exit 1
    fi
    if [[ "$aux_db" == "openfga_db" ]]; then
      ROW_SQL="SELECT (SELECT count(*) FROM public.store), (SELECT count(*) FROM public.tuple);"
    else
      ROW_SQL="SELECT (SELECT count(*) FROM public.realm), (SELECT count(*) FROM public.user_entity);"
    fi
    AUX_SRC_ROWS="$(docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" exec -T postgres \
      psql -U "$PG_USER" -d "$aux_db" -tAc "$ROW_SQL")"
    AUX_DST_ROWS="$(docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" exec -T postgres \
      psql -U "$PG_USER" -d "${aux_drill_db}" -tAc "$ROW_SQL")"
    echo "AUX_ROWS=${aux_db} SOURCE_ROWS=${AUX_SRC_ROWS} RESTORED_ROWS=${AUX_DST_ROWS}"
    if [[ "$AUX_SRC_ROWS" != "$AUX_DST_ROWS" ]]; then
      echo "DRILL_FAILED: ${aux_db} key row counts mismatch" >&2
      exit 1
    fi
  fi
done

END_EPOCH="$(date +%s)"
RTO_SECONDS="$((END_EPOCH - START_EPOCH))"
echo "BACKUP_AND_RESTORE_DRILL_PASSED: RTO=${RTO_SECONDS}s RUSTFS_KEY=s3://backups/${OBJECT_KEY} SHA256=${SHA}"
