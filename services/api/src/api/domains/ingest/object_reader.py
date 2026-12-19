"""受控 RustFS/S3 storage_uri 读取与文本提取器（严格校验租户路径隔离 + AWS SigV4）。"""

import datetime
import hashlib
import hmac
import os
import tempfile
from pathlib import Path
from urllib.parse import urlparse

import httpx

_TEXT_EXTS = {".md", ".markdown", ".txt", ".csv", ".json", ".html", ".htm"}


def validate_tenant_storage_uri(tenant_id: str, storage_uri: str) -> tuple[str, str]:
    """解析 s3://<bucket>/<key> 并强制校验对象路径归属当前租户（禁止跨租户读取）。"""
    parsed = urlparse(storage_uri.strip())
    if parsed.scheme != "s3" or not parsed.netloc or not parsed.path.lstrip("/"):
        raise ValueError(f"Invalid storage_uri format: {storage_uri}")
    bucket = parsed.netloc
    key = parsed.path.lstrip("/")
    expected_prefix = f"{tenant_id}/"
    if bucket != "documents" or not key.startswith(expected_prefix):
        raise PermissionError(
            f"storage_uri must start with 's3://documents/{expected_prefix}' for tenant isolation"
        )
    return bucket, key


def _sign_s3_get(endpoint: str, bucket: str, key: str, ak: str, sk: str, region: str = "us-east-1") -> tuple[str, dict[str, str]]:
    parsed = urlparse(endpoint.rstrip("/"))
    host = parsed.netloc
    path = f"/{bucket}/{key}"
    now = datetime.datetime.now(datetime.UTC)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    payload_hash = hashlib.sha256(b"").hexdigest()
    canonical_headers = f"host:{host}\nx-amz-content-sha256:{payload_hash}\nx-amz-date:{amz_date}\n"
    signed_headers = "host;x-amz-content-sha256;x-amz-date"
    canonical_request = f"GET\n{path}\n\n{canonical_headers}\n{signed_headers}\n{payload_hash}"
    credential_scope = f"{date_stamp}/{region}/s3/aws4_request"
    string_to_sign = (
        f"AWS4-HMAC-SHA256\n{amz_date}\n{credential_scope}\n"
        f"{hashlib.sha256(canonical_request.encode()).hexdigest()}"
    )

    def _sign(k: bytes, msg: str) -> bytes:
        return hmac.new(k, msg.encode("utf-8"), hashlib.sha256).digest()

    signing_key = _sign(
        _sign(_sign(_sign(("AWS4" + sk).encode("utf-8"), date_stamp), region), "s3"),
        "aws4_request",
    )
    signature = hmac.new(signing_key, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    headers = {
        "x-amz-date": amz_date,
        "x-amz-content-sha256": payload_hash,
        "Authorization": (
            f"AWS4-HMAC-SHA256 Credential={ak}/{credential_scope}, "
            f"SignedHeaders={signed_headers}, Signature={signature}"
        ),
    }
    return f"{endpoint.rstrip('/')}{path}", headers


async def fetch_and_extract_storage_uri(
    *,
    tenant_id: str,
    storage_uri: str,
    transport: httpx.AsyncBaseTransport | None = None,
) -> str:
    """从 RustFS 拉取当前租户对象并按文件扩展名提取结构化 Markdown/纯文本正文。"""
    bucket, key = validate_tenant_storage_uri(tenant_id, storage_uri)
    endpoint = os.environ.get("RUSTFS_ENDPOINT", "http://127.0.0.1:9000")
    ak = os.environ.get("RUSTFS_ACCESS_KEY", "rustfsadmin")
    sk = os.environ.get("RUSTFS_SECRET_KEY", "rustfsadmin")
    url, headers = _sign_s3_get(endpoint, bucket, key, ak, sk)

    async with httpx.AsyncClient(timeout=20.0, transport=transport) as client:
        resp = await client.get(url, headers=headers)
        resp.raise_for_status()
        raw_bytes = resp.content

    suffix = Path(key).suffix.lower()
    if suffix in _TEXT_EXTS or not suffix:
        return raw_bytes.decode("utf-8", errors="ignore").strip()

    from markitdown import MarkItDown

    with tempfile.NamedTemporaryFile(suffix=suffix, delete=True) as tmp:
        tmp.write(raw_bytes)
        tmp.flush()
        converted = MarkItDown().convert(tmp.name)
        return (converted.text_content or "").strip()
