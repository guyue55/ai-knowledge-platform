#!/usr/bin/env python3
"""幂等回填脚本：按当前配置的 Embedding 模型统一回填指定租户的活跃 Chunk 向量与 embedding_model 标识。"""

import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "services/api/src"))
sys.path.insert(0, str(ROOT / "packages/shared-py/src"))

from api.rag.model_client import embed_text, format_pgvector  # noqa: E402
from shared_py.db.rls import tenant_transaction  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402


async def main() -> None:
    db_url = os.environ.get(
        "DATABASE_URL",
        "postgresql+asyncpg://app_runtime:rt_dev%27pass_2026@127.0.0.1:6432/app_db",
    )
    tenant_id = os.environ.get("TENANT_ID", "default").strip() or "default"
    embedding_version = os.environ.get("EMBEDDING_VERSION", "v1")

    engine = create_async_engine(db_url, pool_pre_ping=True, connect_args={"statement_cache_size": 0})
    sf = async_sessionmaker(engine, expire_on_commit=False)
    updated = 0
    target_model = ""
    try:
        async with tenant_transaction(sf, tenant_id) as session:
            rows = (
                await session.execute(
                    text(
                        "SELECT id, content, embedding_model, embedding_version, (embedding IS NOT NULL) AS has_vec "
                        "FROM public.document_chunks WHERE status = 'active'"
                    )
                )
            ).mappings().all()

            for r in rows:
                vec, model_name = await embed_text(r["content"])
                target_model = model_name
                if r["has_vec"] and r["embedding_model"] == model_name and r["embedding_version"] == embedding_version:
                    continue
                await session.execute(
                    text(
                        "UPDATE public.document_chunks "
                        "SET embedding = CAST(:vec AS vector), embedding_model = :m, embedding_version = :v "
                        "WHERE id = :id"
                    ),
                    {"vec": format_pgvector(vec), "m": model_name, "v": embedding_version, "id": r["id"]},
                )
                updated += 1
        print(f"BACKFILL_COMPLETED: tenant={tenant_id} target_model={target_model} version={embedding_version} updated={updated}")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
