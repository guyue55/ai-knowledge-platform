"""PostgreSQL 事务级 RLS 上下文封装（兼容 PgBouncer transaction pooling）。"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


async def set_tenant_context(session: AsyncSession, tenant_id: str) -> None:
    """在当前数据库事务内绑定 app.tenant_id（第三参数 true 等价于 SET LOCAL）。"""
    tid = (tenant_id or "").strip()
    if not tid:
        raise ValueError("Forbidden: tenant_id must be a non-empty string")
    await session.execute(
        text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
        {"tenant_id": tid},
    )


@asynccontextmanager
async def tenant_transaction(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: str,
) -> AsyncIterator[AsyncSession]:
    """开启显式事务并强制绑定事务级租户上下文，事务提交或回滚后自动清零。"""
    async with session_factory() as session, session.begin():
        await set_tenant_context(session, tenant_id)
        yield session
