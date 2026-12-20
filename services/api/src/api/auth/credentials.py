"""M2M 入库凭据最小写权限校验与 Webhook HMAC-SHA256 防重放验签。"""

import hashlib
import hmac
import time
from dataclasses import dataclass
from enum import IntEnum


class AuthorityTier(IntEnum):
    """来源权威分级（低权限凭据不得越权提交高权威等级）。"""

    REFERENCE = 1
    CURATED = 2
    OFFICIAL = 3

    @classmethod
    def from_str(cls, raw: str) -> "AuthorityTier":
        mapping = {
            "reference": cls.REFERENCE,
            "curated": cls.CURATED,
            "official": cls.OFFICIAL,
        }
        key = (raw or "").strip().lower()
        if key not in mapping:
            raise ValueError(f"Unsupported authority_tier: {raw!r}")
        return mapping[key]


@dataclass(frozen=True)
class IngestCredential:
    """绑定单一租户及来源/容器/动作/权威上限的 M2M 入库凭据。"""

    credential_id: str
    tenant_id: str
    allowed_source_systems: frozenset[str]
    allowed_project_ids: frozenset[str]
    allowed_actions: frozenset[str] = frozenset({"upsert", "delete", "update_acl"})
    max_authority_tier: AuthorityTier = AuthorityTier.REFERENCE
    allowed_storage_prefixes: tuple[str, ...] = ()
    is_tenant_admin: bool = False


class AuthorizationError(PermissionError):
    """鉴权或同租户越权拒绝异常。"""


def authorize_ingest_action(
    credential: IngestCredential,
    *,
    action: str,
    source_system: str,
    project_id: str | None = None,
    authority_tier: str | None = None,
    storage_uri: str | None = None,
) -> None:
    """强制校验同租户内的来源、项目、动作、权威等级与对象存储归属边界。"""
    if action not in credential.allowed_actions:
        raise AuthorizationError(f"Credential not allowed to perform action={action!r}")

    if source_system not in credential.allowed_source_systems:
        raise AuthorizationError(f"Credential not allowed to write source_system={source_system!r}")

    if project_id is not None and project_id not in credential.allowed_project_ids:
        raise AuthorizationError(f"Credential not allowed to access project_id={project_id!r}")

    if authority_tier is not None:
        requested = AuthorityTier.from_str(authority_tier)
        if requested > credential.max_authority_tier:
            raise AuthorizationError(
                f"Authority escalation denied: requested={authority_tier!r} exceeds credential ceiling"
            )

    if storage_uri is not None:
        expected_tenant_prefix = f"s3://documents/{credential.tenant_id}/"
        if not storage_uri.startswith(expected_tenant_prefix):
            raise AuthorizationError("storage_uri does not belong to credential tenant")
        if credential.allowed_storage_prefixes and not any(
            storage_uri.startswith(prefix) for prefix in credential.allowed_storage_prefixes
        ):
            raise AuthorizationError("storage_uri outside allowed_storage_prefixes")


class WebhookReplayGuard:
    """校验 Webhook HMAC-SHA256 签名（覆盖 timestamp + path + body）与 5 分钟防重放 Nonce。"""

    def __init__(self, *, max_skew_seconds: int = 300) -> None:
        self._max_skew = max_skew_seconds
        self._seen_nonces: dict[str, float] = {}

    def verify(
        self,
        *,
        secret: str,
        timestamp: int,
        nonce: str,
        path: str,
        body: bytes,
        signature: str,
        now: float | None = None,
    ) -> None:
        current = time.time() if now is None else now
        if abs(current - timestamp) > self._max_skew:
            raise AuthorizationError("Webhook timestamp outside allowed skew window")

        # 清理过期 nonce，防止内存无限增长
        cutoff = current - self._max_skew
        for k in [k for k, ts in self._seen_nonces.items() if ts < cutoff]:
            self._seen_nonces.pop(k, None)

        if not nonce or nonce in self._seen_nonces:
            raise AuthorizationError("Webhook replay detected or missing nonce")

        signing_input = f"{timestamp}\n{nonce}\n{path}\n".encode() + body
        expected = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature.strip().lower()):
            raise AuthorizationError("Invalid webhook HMAC signature")

        self._seen_nonces[nonce] = current
