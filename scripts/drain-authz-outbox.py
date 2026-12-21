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


def resolve_sync_target(doc_row: dict[str, object] | None) -> tuple[str, str | None] | None:
    """仅对当前仍处于 active 状态的文档同步授权关系，使用最新归属而非过期载荷。"""
    if not doc_row or str(doc_row.get("status") or "") != "active":
        return None
    project_id = str(doc_row.get("project_id") or "").strip()
    if not project_id:
        return None
    folder_raw = doc_row.get("folder_id")
    folder_id = str(folder_raw).strip() if folder_raw else None
    return (project_id, folder_id)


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
    skipped = 0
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
                    async with tenant_transaction(sf, tenant_id) as session:
                        doc_row = (
                            await session.execute(
                                text(
                                    "SELECT status, project_id, folder_id "
                                    "FROM public.documents WHERE id = :id"
                                ),
                                {"id": doc_id},
                            )
                        ).mappings().first()
                    target = resolve_sync_target(dict(doc_row) if doc_row else None)
                    if target is None:
                        skipped += 1
                    else:
                        cur_project_id, cur_folder_id = target
                        try:
                            await fga.write_document_tuples(
                                document_id=doc_id,
                                project_id=cur_project_id,
                                folder_id=cur_folder_id,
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

    return {
        "tenant_id": tenant_id,
        "scanned": len(rows),
        "processed": processed,
        "skipped_stale": skipped,
        "failed": failed,
    }


def main() -> None:
    tenant_id = os.environ.get("OUTBOX_TENANT_ID", "default").strip() or "default"
    limit = int(os.environ.get("OUTBOX_LIMIT", "200"))
    result = asyncio.run(drain_tenant_outbox(tenant_id, limit=limit))
    print(f"OUTBOX_DRAIN_RESULT: {result}")
    if result["failed"] > 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
