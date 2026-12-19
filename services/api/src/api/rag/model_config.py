"""租户级模型配置解析与短 TTL 内存缓存（支持界面热切换，未配置时回退环境变量）。"""

import logging
import os
import time
from dataclasses import dataclass
from typing import Literal

from shared_py.db.rls import tenant_transaction
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

logger = logging.getLogger(__name__)

ModelType = Literal["llm", "embedding", "rerank"]
MODEL_TYPES: tuple[ModelType, ...] = ("llm", "embedding", "rerank")

_CACHE_TTL_SECONDS = 10.0
_CACHE: dict[str, tuple[float, dict[ModelType, "ResolvedModelConfig"]]] = {}


@dataclass(frozen=True, slots=True)
class ResolvedModelConfig:
    model_type: ModelType
    provider: str
    base_url: str
    model_name: str
    api_key: str
    dimensions: int
    enabled: bool
    source: Literal["tenant_db", "env", "fallback"]


def mask_api_key(api_key: str) -> str:
    """脱敏回显 API Key，绝不向前端暴露明文。"""
    key = api_key.strip()
    if not key:
        return ""
    if len(key) <= 8:
        return "****"
    return f"{key[:4]}****{key[-4:]}"


def env_model_config(model_type: ModelType) -> ResolvedModelConfig:
    """从环境变量读取默认模型配置。"""
    if model_type == "llm":
        base_url = os.environ.get("LLM_BASE_URL", "").strip()
        model_name = os.environ.get("LLM_MODEL", "dsh-account/deepseek-flash").strip()
        api_key = os.environ.get("LLM_API_KEY", "").strip()
        return ResolvedModelConfig(
            model_type="llm",
            provider="openai_compatible",
            base_url=base_url,
            model_name=model_name,
            api_key=api_key,
            dimensions=0,
            enabled=bool(base_url),
            source="env" if base_url else "fallback",
        )
    if model_type == "embedding":
        base_url = os.environ.get("EMBEDDING_BASE_URL", "").strip()
        model_name = os.environ.get("EMBEDDING_MODEL", "qwen3-embedding:0.6b").strip()
        api_key = os.environ.get("EMBEDDING_API_KEY", "").strip()
        return ResolvedModelConfig(
            model_type="embedding",
            provider="ollama" if "11434" in base_url else "openai_compatible",
            base_url=base_url,
            model_name=model_name,
            api_key=api_key,
            dimensions=768,
            enabled=bool(base_url),
            source="env" if base_url else "fallback",
        )
    base_url = os.environ.get("RERANK_BASE_URL", "").strip()
    model_name = os.environ.get("RERANK_MODEL", "jinaai/jina-reranker-v2-base-multilingual").strip()
    api_key = os.environ.get("RERANK_API_KEY", "").strip()
    return ResolvedModelConfig(
        model_type="rerank",
        provider="rerank_http",
        base_url=base_url,
        model_name=model_name,
        api_key=api_key,
        dimensions=0,
        enabled=bool(base_url),
        source="env" if base_url else "fallback",
    )


def invalidate_tenant_model_cache(tenant_id: str | None = None) -> None:
    """界面保存或更新模型配置后立即失效缓存，做到零重启热生效。"""
    if tenant_id is None:
        _CACHE.clear()
    else:
        _CACHE.pop(tenant_id, None)


async def load_tenant_model_configs(
    *,
    tenant_id: str,
    session_factory: async_sessionmaker[AsyncSession] | None,
    bypass_cache: bool = False,
) -> dict[ModelType, ResolvedModelConfig]:
    """加载指定租户三类模型的最终生效配置（tenant_db 覆盖 env，env 覆盖 fallback）。"""
    now = time.monotonic()
    if not bypass_cache and tenant_id in _CACHE:
        ts, cached = _CACHE[tenant_id]
        if now - ts < _CACHE_TTL_SECONDS:
            return cached

    resolved: dict[ModelType, ResolvedModelConfig] = {mt: env_model_config(mt) for mt in MODEL_TYPES}

    if session_factory is not None:
        try:
            async with tenant_transaction(session_factory, tenant_id) as session:
                rows = (
                    await session.execute(
                        text(
                            "SELECT model_type, provider, base_url, model_name, api_key, dimensions, enabled "
                            "FROM public.tenant_model_configs WHERE tenant_id = :t"
                        ),
                        {"t": tenant_id},
                    )
                ).mappings().all()
            for r in rows:
                mt = str(r["model_type"])
                if mt not in MODEL_TYPES:
                    continue
                resolved[mt] = ResolvedModelConfig(  # type: ignore[index]
                    model_type=mt,  # type: ignore[arg-type]
                    provider=str(r["provider"] or "openai_compatible"),
                    base_url=str(r["base_url"] or "").strip(),
                    model_name=str(r["model_name"] or "").strip(),
                    api_key=str(r["api_key"] or "").strip(),
                    dimensions=int(r["dimensions"] or 768),
                    enabled=bool(r["enabled"]),
                    source="tenant_db",
                )
        except (SQLAlchemyError, OSError) as exc:
            # 迁移前或无库测试场景下回退环境变量
            logger.debug("Load tenant_model_configs skipped, falling back to env: %s", exc)

    _CACHE[tenant_id] = (now, resolved)
    return resolved


async def resolve_model_config(
    *,
    tenant_id: str,
    model_type: ModelType,
    session_factory: async_sessionmaker[AsyncSession] | None,
) -> ResolvedModelConfig:
    configs = await load_tenant_model_configs(tenant_id=tenant_id, session_factory=session_factory)
    return configs[model_type]
