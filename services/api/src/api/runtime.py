"""FastAPI 生产运行时依赖装配（连接真实 PG17/PgBouncer、OpenFGA 与 Keycloak JWKS）。"""

import hashlib
import json
import os
from functools import lru_cache

import jwt
from fastapi import Header, HTTPException, status
from shared_py.db.rls import tenant_transaction
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from api.auth.credentials import AuthorityTier, IngestCredential
from api.auth.jwt import KeycloakJWTVerifier, VerifiedUser
from api.authz.openfga_client import OpenFGAAuthzClient
from api.domains.feedback.router import FeedbackUser
from api.domains.ingest.pg_repository import PgKnowledgeRepository
from api.domains.qa.router import QAUser


@lru_cache(maxsize=1)
def get_live_jwt_verifier() -> KeycloakJWTVerifier:
    jwks_url = os.environ.get(
        "OIDC_JWKS_URL",
        "http://127.0.0.1:8081/auth/realms/ai-kb/protocol/openid-connect/certs",
    )
    issuer = os.environ.get("OIDC_ISSUER", "http://localhost/auth/realms/ai-kb")
    client_id = os.environ.get("OIDC_CLIENT_ID", "ai-kb-web")
    return KeycloakJWTVerifier(
        jwks_url=jwks_url,
        expected_issuer=issuer,
        expected_client_id=client_id,
    )


@lru_cache(maxsize=1)
def get_live_session_factory() -> async_sessionmaker:
    db_url = os.environ.get("DATABASE_URL")
    if not db_url:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="DATABASE_URL is not configured",
        )
    engine = create_async_engine(
        db_url,
        pool_size=5,
        max_overflow=5,
        pool_pre_ping=True,
        pool_recycle=180,
        connect_args={"statement_cache_size": 0},
    )
    return async_sessionmaker(engine, expire_on_commit=False)


@lru_cache(maxsize=1)
def get_live_pg_repo() -> PgKnowledgeRepository:
    return PgKnowledgeRepository(get_live_session_factory())


def parse_openfga_preshared_key() -> str:
    """统一提取首个 OpenFGA 预共享密钥，支持多密钥轮换配置。"""
    raw = os.environ.get("OPENFGA_PRESHARED_KEYS", "")
    return raw.split(",")[0].strip() if raw else ""


@lru_cache(maxsize=1)
def get_live_openfga_client() -> OpenFGAAuthzClient:
    api_url = os.environ.get("OPENFGA_API_URL", "http://127.0.0.1:8082")
    store_id = os.environ.get("OPENFGA_STORE_ID", "")
    model_id = os.environ.get("OPENFGA_MODEL_ID", "")
    preshared_key = parse_openfga_preshared_key()
    if not (store_id and model_id and preshared_key):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="OpenFGA store/model/preshared key not configured",
        )
    return OpenFGAAuthzClient(
        api_url=api_url,
        store_id=store_id,
        authorization_model_id=model_id,
        preshared_key=preshared_key,
    )


async def _assert_member_active(user: VerifiedUser) -> None:
    """若成员目录中该用户已被标记 disabled，强制 fail-closed 返回 403。"""
    if not os.environ.get("DATABASE_URL"):
        return
    try:
        sf = get_live_session_factory()
        async with tenant_transaction(sf, user.tenant_id) as session:
            row = (
                await session.execute(
                    text("SELECT status FROM public.tenant_members WHERE user_id = :u"),
                    {"u": user.user_id},
                )
            ).first()
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="无法校验成员状态，请稍后重试。",
        ) from exc
    if row is not None and row[0] == "disabled":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="该账号已被空间管理员禁用，无法继续访问。",
        )


async def require_verified_user(authorization: str | None = Header(default=None)) -> VerifiedUser:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Bearer access token",
        )
    token = authorization.removeprefix("Bearer ").strip()
    try:
        user = get_live_jwt_verifier().verify_bearer_token(token)
    except (jwt.PyJWTError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid access token: {exc}",
        ) from exc
    await _assert_member_active(user)
    return user


async def get_live_qa_user(authorization: str | None = Header(default=None)) -> QAUser:
    user = await require_verified_user(authorization)
    return QAUser(user_id=user.user_id, tenant_id=user.tenant_id)


async def get_live_feedback_user(authorization: str | None = Header(default=None)) -> FeedbackUser:
    user = await require_verified_user(authorization)
    return FeedbackUser(user_id=user.user_id, tenant_id=user.tenant_id)


async def get_live_m2m_credential(
    x_ingest_key: str | None = Header(default=None),
    x_ingest_tenant: str | None = Header(default=None),
) -> IngestCredential:
    """校验 M2M 凭据：优先匹配 INGEST_M2M_KEYS 环境变量，其次按 X-Ingest-Tenant + SHA-256 哈希查 PG17 RLS 表。"""
    if not x_ingest_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-Ingest-Key M2M credential",
        )
    raw = os.environ.get("INGEST_M2M_KEYS", "").strip()
    if raw:
        try:
            registry = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Invalid INGEST_M2M_KEYS configuration",
            ) from exc
        if not isinstance(registry, dict):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Invalid INGEST_M2M_KEYS configuration",
            )
        spec = registry.get(x_ingest_key)
        if spec:
            return IngestCredential(
                credential_id=spec["credential_id"],
                tenant_id=spec["tenant_id"],
                allowed_source_systems=frozenset(spec["allowed_source_systems"]),
                allowed_project_ids=frozenset(spec["allowed_project_ids"]),
                allowed_actions=frozenset(
                    "update_acl" if a == "acl" else a
                    for a in spec.get("allowed_actions", ["upsert", "delete", "update_acl"])
                ),
                max_authority_tier=AuthorityTier.from_str(spec.get("max_authority_tier", "reference")),
                allowed_storage_prefixes=tuple(spec.get("allowed_storage_prefixes", ())),
            )

    tenant_id = (x_ingest_tenant or "").strip()
    if tenant_id and os.environ.get("DATABASE_URL"):
        key_hash = hashlib.sha256(x_ingest_key.encode("utf-8")).hexdigest()
        sf = get_live_session_factory()
        try:
            async with tenant_transaction(sf, tenant_id) as session:
                row = (
                    await session.execute(
                        text(
                            "SELECT id, tenant_id, allowed_source_systems, allowed_project_ids, max_authority_tier "
                            "FROM public.ingest_credentials "
                            "WHERE key_hash = :h AND status = 'active'"
                        ),
                        {"h": key_hash},
                    )
                ).mappings().first()
            if row:
                return IngestCredential(
                    credential_id=str(row["id"]),
                    tenant_id=str(row["tenant_id"]),
                    allowed_source_systems=frozenset(row["allowed_source_systems"] or []),
                    allowed_project_ids=frozenset(row["allowed_project_ids"] or []),
                    allowed_actions=frozenset(["upsert", "delete", "update_acl"]),
                    max_authority_tier=AuthorityTier.from_str(str(row["max_authority_tier"] or "reference")),
                    allowed_storage_prefixes=(),
                )
        except SQLAlchemyError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Credential store temporarily unavailable",
            ) from exc

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid X-Ingest-Key",
    )
