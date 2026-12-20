#!/usr/bin/env bash
# 基于 infra/.env.example 一键生成强随机生产环境变量文件（默认拒绝覆盖已有文件）
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC_FILE="$ROOT_DIR/infra/.env.example"
OUT_FILE="${1:-$ROOT_DIR/infra/.env}"

if [[ -e "$OUT_FILE" ]]; then
  echo "ABORT: 目标文件已存在，拒绝覆盖 -> $OUT_FILE" >&2
  echo "如需重新生成，请先手动备份并移走旧文件。" >&2
  exit 1
fi

if [[ ! -f "$SRC_FILE" ]]; then
  echo "ABORT: 缺少模板文件 -> $SRC_FILE" >&2
  exit 1
fi

umask 077

python3 - "$SRC_FILE" "$OUT_FILE" <<'PY'
import base64
import pathlib
import secrets
import string
import sys

src, dst = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
alphabet = string.ascii_letters + string.digits


def rand_pw(length: int = 32) -> str:
    # 仅使用字母数字，避免在 Compose Postgres DSN 拼接中触发 URI 保留字符解析异常
    return "".join(secrets.choice(alphabet) for _ in range(length))


def rand_fernet_key() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")


out_lines: list[str] = []
replaced = 0
for line in src.read_text(encoding="utf-8").splitlines():
    stripped = line.strip()
    if not stripped or stripped.startswith("#") or "=" not in line:
        out_lines.append(line)
        continue
    key, val = line.split("=", 1)
    key_clean = key.strip()
    if key_clean == "MODEL_CONFIG_ENCRYPTION_KEY":
        out_lines.append(f"{key}={rand_fernet_key()}")
        replaced += 1
    elif key_clean == "LANGFUSE_ENCRYPTION_KEY":
        out_lines.append(f"{key}={secrets.token_hex(32)}")
        replaced += 1
    elif val.strip().startswith("change_me_"):
        out_lines.append(f"{key}={rand_pw(32)}")
        replaced += 1
    else:
        out_lines.append(line)

dst.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
print(f"GENERATED_PROD_ENV: {dst} (replaced={replaced} secrets, mode=0600)")
PY

chmod 600 "$OUT_FILE"
echo "NEXT STEPS:"
echo "  1. 编辑 ${OUT_FILE}：设置 PUBLIC_DOMAIN / APP_PUBLIC_ORIGIN 为真实 HTTPS 域名"
echo "  2. 单独安全备份 MODEL_CONFIG_ENCRYPTION_KEY（丢失后无法解密库内已存模型 API Key）"
echo "  3. 初始化 OpenFGA 后填入 OPENFGA_STORE_ID 与 OPENFGA_MODEL_ID"
