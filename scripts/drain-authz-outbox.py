#!/usr/bin/env python3
"""幂等排空指定租户的 public.authz_outbox 待同步授权事件到 OpenFGA（严格经由 PG17 RLS）。"""

import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "packages/shared-py/src"))
sys.path.insert(0, str(ROOT / "services/api/src"))

import httpx
from shared_py.db.rls import tenant_transaction
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from api.authz.openfga_client import OpenFGAAuthzClient


async def drain_tenant_outbox(tenant_id: str, limit: int = 200) -> dict[str, int]:
    db_url = os.environ.get(
        "DATABASE_URL",
        "postgresql+asyncpg://app_runtime:rt_dev%27pass_2026@127.0.0.1:6432/app_db",
    )
    fga = OpenFGAAuthzClient(
        api_url=os.environ.get("OPENFGA_API_URL", "http://127.0.0.1:8082"),
        store_id=os.environ["OPENFGA_STORE_ID"],
        authorization_model_id=os.environ["OPENFGA_MODEL_ID"],
        preshared_key=os.environ.get("OPENFGA_PRESHARED_KEYS", "change_me_openfga_preshared_key"),
    )
    engine = create_async_engine(db_url, connect_args={"statement_cache_size": 0}, pool_pre_ping=True)
    sf = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    processed = 0
    failed = 0
    try:
        async with tenant_transaction(sf, tenant_id) as session:
            rows = (
                await session.execute(
                    text(
                        "SELECT id, aggregate_type, aggregate_id, payload "
                        "FROM public.authz_outbox "
                        "WHERE status = 'pending' "
                        "ORDER BY created_at ASC "
                        "LIMIT :lim"
                    ),
                    {"lim": limit},
                )
            ).mappings().all()

        for row in rows:
            outbox_id = str(row["id"])
            doc_id = str(row["aggregate_id"])
            payload = row["payload"] or {}
            action = payload.get("action")
            try:
                if row["aggregate_type"] == "document" and action == "sync_document_acl":
                    try:
                        await fga.write_document_tuples(
                            document_id=doc_id,
                            project_id=str(payload["project_id"]),
                            folder_id=payload.get("folder_id"),
                        )
                    except httpx.HTTPStatusError as exc:
                        if not (exc.response.status_code == 400 and "already exists" in exc.response.text.lower()):
                            raise
                async with tenant_transaction(sf, tenant_id) as session:
                    await session.execute(
                        text(
                            "UPDATE public.authz_outbox "
                            "SET status = 'processed', processed_at = NOW() "
                            "WHERE id = :id"
                        ),
                        {"id": outbox_id},
                    )
                processed += 1
            except (httpx.HTTPError, SQLAlchemyError, KeyError, ValueError) as exc:
                failed += 1
                async with tenant_transaction(sf, tenant_id) as session:
                    await session.execute(
                        text(
                            "UPDATE public.authz_outbox "
                            "SET retry_count = retry_count + 1 "
                            "WHERE id = :id"
                        ),
                        {"id": outbox_id},
                    )
                print(f"OUTBOX_FAILED id={outbox_id} doc={doc_id}: {exc}", file=sys.stderr)
    finally:
        await engine.dispose()

    return {"tenant_id": tenant_id, "scanned": len(rows), "processed": processed, "failed": failed}


def main() -> None:
    tenant_id = os.environ.get("OUTBOX_TENANT_ID", "tenant_demo").strip()
    limit = int(os.environ.get("OUTBOX_LIMIT", "200"))
    result = asyncio.run(drain_tenant_outbox(tenant_id, limit=limit))
    print(f"OUTBOX_DRAIN_RESULT: {result}")
    if result["failed"] > 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
