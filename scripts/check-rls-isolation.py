#!/usr/bin/env python3
"""Phase 1 实机验收脚本：验证 PgBouncer 事务池 + asyncpg 并发交替复用连接时跨租户 0 泄露。

用法：
  DATABASE_URL="postgresql+asyncpg://app_runtime:<pw>@127.0.0.1:6432/app_db" \
  uv run --project services/api python scripts/check-rls-isolation.py
"""

import asyncio
import os
import sys

from shared_py.db.rls import tenant_transaction
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine


async def main() -> None:
    db_url = os.environ.get("DATABASE_URL")
    if not db_url:
        print("ERROR: DATABASE_URL is required (pointing to PgBouncer with app_runtime)", file=sys.stderr)
        sys.exit(2)

    engine = create_async_engine(db_url, pool_size=2, max_overflow=0)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    try:
        # 1. 无租户上下文时 Fail-Closed（projects 返回 0 行）
        async with session_factory() as session:
            res = await session.execute(text("SELECT count(*) FROM public.projects"))
            assert res.scalar_one() == 0, "Fail-Closed violated: rows visible without app.tenant_id"

        # 2. 并发交替模拟 tenant_a 与 tenant_b 复用事务池连接
        async def check_tenant(tid: str) -> str:
            async with tenant_transaction(session_factory, tid) as session:
                cur = await session.execute(text("SELECT current_setting('app.tenant_id', true)"))
                val = cur.scalar_one()
                assert val == tid, f"Tenant context leak: expected {tid}, got {val}"
                return val

        results = await asyncio.gather(
            *[check_tenant("tenant_a" if i % 2 == 0 else "tenant_b") for i in range(20)]
        )
        assert results.count("tenant_a") == 10 and results.count("tenant_b") == 10
        print("RLS_ISOLATION_CHECK_PASSED: 20 concurrent pooled transactions verified with 0 leaks")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
