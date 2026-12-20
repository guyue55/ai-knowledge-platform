"""模型与服务热配置 API（租户隔离 + 连通性测试 + 一键重建向量索引 + 审计日志）。"""

import json
import time
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from shared_py.db.rls import tenant_transaction
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from api.auth.jwt import VerifiedUser
from api.authz.openfga_client import OpenFGAAuthzClient
from api.rag.model_client import (
    discover_models,
    embed_text,
    format_pgvector,
    test_model_connection,
    validate_model_base_url,
)
from api.rag.model_config import (
    MODEL_TYPES,
    ModelType,
    decrypt_api_key,
    encrypt_api_key,
    invalidate_tenant_model_cache,
    load_tenant_model_configs,
    mask_api_key,
)

router = APIRouter(prefix="/api/v1/models", tags=["models"])


ProviderType = Literal[
    "openai_compatible",
    "openai_responses",
    "ollama",
    "anthropic",
    "rerank_http",
    "huggingface_tei",
    "mineru_http",
]


class ModelConfigUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: ProviderType = "openai_compatible"
    base_url: str = Field(default="", max_length=500)
    model_name: str = Field(default="", max_length=200)
    api_key: str | None = Field(default=None, max_length=500)
    clear_api_key: bool = False
    dimensions: int = Field(default=768, ge=64, le=4096)
    enabled: bool = True


class ModelTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_type: ModelType
    provider: ProviderType = "openai_compatible"
    base_url: str = Field(min_length=1, max_length=500)
    model_name: str = Field(min_length=1, max_length=200)
    api_key: str | None = Field(default=None, max_length=500)


class ModelDiscoverRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_type: ModelType
    provider: ProviderType = "openai_compatible"
    base_url: str = Field(min_length=1, max_length=500)
    api_key: str | None = Field(default=None, max_length=500)


def get_models_user() -> VerifiedUser:
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing authenticated user")


def get_models_session_factory() -> async_sessionmaker[AsyncSession]:
    raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database not configured")


def get_models_fga() -> OpenFGAAuthzClient:
    raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="OpenFGA not configured")


ModelsUserDep = Annotated[VerifiedUser, Depends(get_models_user)]
ModelsSfDep = Annotated[async_sessionmaker[AsyncSession], Depends(get_models_session_factory)]
ModelsFgaDep = Annotated[OpenFGAAuthzClient, Depends(get_models_fga)]


async def _require_tenant_admin(user: VerifiedUser, fga: OpenFGAAuthzClient) -> None:
    is_admin = await fga.check_relation(
        user_id=user.user_id,
        relation="admin",
        object_ref=f"tenant:{user.tenant_id}",
    )
    if not is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only tenant admin can modify or test model configurations",
        )


@router.get("/config")
async def get_model_configs(
    user: ModelsUserDep,
    sf: ModelsSfDep,
    fga: ModelsFgaDep,
) -> dict[str, Any]:
    """读取当前租户的 LLM / Embedding / Rerank 生效配置与向量索引分布统计（仅租户管理员）。"""
    await _require_tenant_admin(user, fga)
    configs = await load_tenant_model_configs(
        tenant_id=user.tenant_id,
        session_factory=sf,
        bypass_cache=True,
    )
    async with tenant_transaction(sf, user.tenant_id) as session:
        index_rows = (
            await session.execute(
                text(
                    "SELECT c.embedding_model, c.embedding_version, COUNT(*) AS chunk_count "
                    "FROM public.document_chunks c "
                    "JOIN public.documents d ON d.id = c.document_id AND d.tenant_id = c.tenant_id "
                    "WHERE d.status = 'active' "
                    "GROUP BY c.embedding_model, c.embedding_version "
                    "ORDER BY chunk_count DESC"
                )
            )
        ).mappings().all()

    active_embed = configs["embedding"]
    active_embed_model = active_embed.model_name if (active_embed.enabled and active_embed.base_url) else "local-bigram-hash-768"
    index_stats = [
        {
            "embedding_model": str(r["embedding_model"]),
            "embedding_version": str(r["embedding_version"]),
            "chunk_count": int(r["chunk_count"]),
            "matches_active": str(r["embedding_model"]) == active_embed_model,
        }
        for r in index_rows
    ]
    stale_chunks = sum(item["chunk_count"] for item in index_stats if not item["matches_active"])

    return {
        "tenant_id": user.tenant_id,
        "models": {
            mt: {
                "model_type": mt,
                "provider": configs[mt].provider,
                "base_url": configs[mt].base_url,
                "model_name": configs[mt].model_name,
                "has_api_key": bool(configs[mt].api_key),
                "api_key_masked": mask_api_key(configs[mt].api_key),
                "dimensions": configs[mt].dimensions,
                "enabled": configs[mt].enabled,
                "source": configs[mt].source,
            }
            for mt in MODEL_TYPES
        },
        "index_stats": index_stats,
        "stale_chunks": stale_chunks,
    }


@router.put("/config/{model_type}")
async def update_model_config(
    model_type: ModelType,
    body: ModelConfigUpdateRequest,
    user: ModelsUserDep,
    sf: ModelsSfDep,
    fga: ModelsFgaDep,
) -> dict[str, Any]:
    """保存租户模型配置并立即热生效（仅租户管理员可执行，留空 api_key 时保留旧值，记录审计日志）。"""
    await _require_tenant_admin(user, fga)
    try:
        cleaned_url = validate_model_base_url(body.base_url)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    async with tenant_transaction(sf, user.tenant_id) as session:
        existing_key = (
            await session.execute(
                text(
                    "SELECT api_key FROM public.tenant_model_configs "
                    "WHERE tenant_id = :t AND model_type = :mt"
                ),
                {"t": user.tenant_id, "mt": model_type},
            )
        ).scalar_one_or_none() or ""

        if body.clear_api_key:
            final_key = ""
        elif body.api_key is not None and body.api_key.strip():
            final_key = body.api_key.strip()
        else:
            final_key = decrypt_api_key(str(existing_key))

        stored_key = encrypt_api_key(final_key) if final_key else ""

        await session.execute(
            text(
                "INSERT INTO public.tenant_model_configs "
                "(tenant_id, model_type, provider, base_url, model_name, api_key, dimensions, enabled, updated_by, updated_at) "
                "VALUES (:t, :mt, :prov, :url, :mname, :key, :dim, :enabled, :actor, NOW()) "
                "ON CONFLICT (tenant_id, model_type) DO UPDATE SET "
                "provider = EXCLUDED.provider, base_url = EXCLUDED.base_url, model_name = EXCLUDED.model_name, "
                "api_key = EXCLUDED.api_key, dimensions = EXCLUDED.dimensions, enabled = EXCLUDED.enabled, "
                "updated_by = EXCLUDED.updated_by, updated_at = NOW()"
            ),
            {
                "t": user.tenant_id,
                "mt": model_type,
                "prov": body.provider,
                "url": cleaned_url,
                "mname": body.model_name.strip(),
                "key": stored_key,
                "dim": body.dimensions,
                "enabled": body.enabled,
                "actor": user.user_id,
            },
        )
        await session.execute(
            text(
                "INSERT INTO audit.audit_events (tenant_id, actor_id, action, resource_type, resource_id, detail) "
                "VALUES (:t, :a, 'model:config_update', 'model_config', :rid, CAST(:detail AS jsonb))"
            ),
            {
                "t": user.tenant_id,
                "a": f"user:{user.user_id}",
                "rid": model_type,
                "detail": json.dumps(
                    {
                        "provider": body.provider,
                        "base_url": cleaned_url,
                        "model_name": body.model_name.strip(),
                        "enabled": body.enabled,
                        "has_api_key": bool(final_key),
                    },
                    ensure_ascii=False,
                ),
            },
        )

    invalidate_tenant_model_cache(user.tenant_id)
    return {
        "status": "saved",
        "model_type": model_type,
        "provider": body.provider,
        "base_url": cleaned_url,
        "model_name": body.model_name.strip(),
        "enabled": body.enabled,
        "has_api_key": bool(final_key),
        "api_key_masked": mask_api_key(final_key),
    }


@router.post("/test")
async def test_model_endpoint(
    body: ModelTestRequest,
    user: ModelsUserDep,
    sf: ModelsSfDep,
    fga: ModelsFgaDep,
) -> dict[str, Any]:
    """实时探测表单中填写的模型服务连通性（仅租户管理员可执行，且仅当地址一致时复用已存 Key）。"""
    await _require_tenant_admin(user, fga)
    try:
        target_url = validate_model_base_url(body.base_url)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    effective_key = (body.api_key or "").strip()
    if not effective_key:
        configs = await load_tenant_model_configs(
            tenant_id=user.tenant_id,
            session_factory=sf,
            bypass_cache=True,
        )
        stored = configs[body.model_type]
        stored_url = validate_model_base_url(stored.base_url) if stored.base_url else ""
        if stored_url and stored_url == target_url:
            effective_key = stored.api_key

    try:
        return await test_model_connection(
            model_type=body.model_type,
            provider=body.provider,
            base_url=target_url,
            model_name=body.model_name,
            api_key=effective_key,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc


@router.post("/discover")
async def discover_model_list(
    body: ModelDiscoverRequest,
    user: ModelsUserDep,
    sf: ModelsSfDep,
    fga: ModelsFgaDep,
) -> dict[str, Any]:
    """动态从上游服务拉取可选模型列表（仅租户管理员，且仅当 Base URL 一致时复用已存 Key）。"""
    await _require_tenant_admin(user, fga)
    try:
        target_url = validate_model_base_url(body.base_url)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    effective_key = (body.api_key or "").strip()
    if not effective_key:
        configs = await load_tenant_model_configs(
            tenant_id=user.tenant_id,
            session_factory=sf,
            bypass_cache=True,
        )
        stored = configs[body.model_type]
        stored_url = validate_model_base_url(stored.base_url) if stored.base_url else ""
        if stored_url and stored_url == target_url:
            effective_key = stored.api_key

    try:
        return await discover_models(
            provider=body.provider,
            base_url=target_url,
            api_key=effective_key,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc


@router.post("/reindex")
async def reindex_tenant_embeddings(
    user: ModelsUserDep,
    sf: ModelsSfDep,
    fga: ModelsFgaDep,
) -> dict[str, Any]:
    """使用当前租户生效的 Embedding 模型全量重建活跃 Chunk 向量索引（仅租户管理员可执行）。"""
    await _require_tenant_admin(user, fga)
    configs = await load_tenant_model_configs(
        tenant_id=user.tenant_id,
        session_factory=sf,
        bypass_cache=True,
    )
    embed_cfg = configs["embedding"]
    started = time.perf_counter()

    async with tenant_transaction(sf, user.tenant_id) as session:
        rows = (
            await session.execute(
                text(
                    "SELECT c.id, c.document_version, c.content, c.embedding_model, c.embedding_version "
                    "FROM public.document_chunks c "
                    "JOIN public.documents d ON d.id = c.document_id AND d.tenant_id = c.tenant_id "
                    "WHERE d.status = 'active' "
                    "  AND c.status = 'active' "
                    "  AND c.document_version = d.current_version "
                    "ORDER BY c.created_at ASC"
                )
            )
        ).mappings().all()

    updated = 0
    expect_real_model = bool(embed_cfg.enabled and embed_cfg.base_url and embed_cfg.model_name)
    actual_model = embed_cfg.model_name if expect_real_model else "local-bigram-hash-768"
    computed: list[tuple[str, int, str, str]] = []
    for row in rows:
        vec, model_used = await embed_text(str(row["content"]), config=embed_cfg)
        if expect_real_model and model_used == "local-bigram-hash-768":
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Embedding 服务异常发生降级，已中止向量重建以避免写入混合索引",
            )
        actual_model = model_used
        # 已显式调用向量计算，重建接口须真实覆盖写入（避免同名模型切换端点后误报 updated_chunks=0）
        computed.append((str(row["id"]), int(row["document_version"]), format_pgvector(vec), model_used))

    if computed:
        async with tenant_transaction(sf, user.tenant_id) as session:
            for chunk_id, doc_version, vec_lit, model_used in computed:
                res = await session.execute(
                    text(
                        "UPDATE public.document_chunks "
                        "SET embedding = CAST(:vec AS vector), embedding_model = :model, embedding_version = 'v1' "
                        "WHERE id = :id AND tenant_id = :t AND status = 'active' AND document_version = :ver"
                    ),
                    {
                        "vec": vec_lit,
                        "model": model_used,
                        "id": chunk_id,
                        "t": user.tenant_id,
                        "ver": doc_version,
                    },
                )
                updated += int(res.rowcount or 0)
            await session.execute(
                text(
                    "INSERT INTO audit.audit_events (tenant_id, actor_id, action, resource_type, resource_id, detail) "
                    "VALUES (:t, :a, 'model:reindex', 'embedding_index', :rid, CAST(:detail AS jsonb))"
                ),
                {
                    "t": user.tenant_id,
                    "a": f"user:{user.user_id}",
                    "rid": actual_model,
                    "detail": json.dumps(
                        {"total_chunks": len(rows), "updated_chunks": updated, "model": actual_model},
                        ensure_ascii=False,
                    ),
                },
            )

    latency_ms = round((time.perf_counter() - started) * 1000, 1)
    return {
        "status": "completed",
        "embedding_model": actual_model,
        "total_chunks": len(rows),
        "updated_chunks": updated,
        "latency_ms": latency_ms,
    }
