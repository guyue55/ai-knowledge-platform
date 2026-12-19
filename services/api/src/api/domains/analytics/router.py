"""确定性统计分析接口（PG17 RLS 拉取当前租户元数据 + DuckDB 2.0 + SQLGlot 只读 AST 门禁）。"""

from typing import Annotated, Any, Literal

import duckdb
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict
from shared_py.db.rls import tenant_transaction
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from api.analytics.sql_guard import SQLSecurityError, validate_readonly_tenant_sql
from api.auth.jwt import VerifiedUser

router = APIRouter(prefix="/api/v1/analytics", tags=["analytics"])


class AnalyticsQueryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metric: Literal["by_status", "by_product", "by_authority"] = "by_product"


def get_analytics_user() -> VerifiedUser:
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing authenticated user")


def get_analytics_session_factory() -> async_sessionmaker[AsyncSession]:
    raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database not configured")


AnalyticsUserDep = Annotated[VerifiedUser, Depends(get_analytics_user)]
SessionFactoryDep = Annotated[async_sessionmaker[AsyncSession], Depends(get_analytics_session_factory)]


@router.post("/query")
async def run_deterministic_analytics(
    body: AnalyticsQueryRequest,
    user: AnalyticsUserDep,
    sf: SessionFactoryDep,
) -> dict[str, Any]:
    """在 PG RLS 隔离后的租户视图上通过 DuckDB + SQLGlot 执行 100% 确定性聚合，零 LLM 心算。"""
    async with tenant_transaction(sf, user.tenant_id) as session:
        rows = (
            await session.execute(
                text(
                    """
                    SELECT
                        ds.tenant_id,
                        ds.status,
                        COALESCE(d.authority_tier, ds.authority_tier) AS authority_tier,
                        COALESCE(NULLIF(ds.metadata->>'product', ''), '(未分类)') AS product
                    FROM public.document_state ds
                    LEFT JOIN public.documents d
                      ON d.tenant_id = ds.tenant_id AND d.id = ds.document_id
                    """
                )
            )
        ).mappings().all()

    col_map = {
        "by_status": "status",
        "by_product": "product",
        "by_authority": "authority_tier",
    }
    group_col = col_map[body.metric]
    raw_sql = (
        f"SELECT {group_col} AS dimension, COUNT(*) AS cnt "
        f"FROM tenant_docs WHERE tenant_id = '{user.tenant_id}' "
        f"GROUP BY {group_col} ORDER BY cnt DESC LIMIT 15"
    )
    try:
        safe_sql = validate_readonly_tenant_sql(
            raw_sql, tenant_id=user.tenant_id, allowed_tables={"tenant_docs"}, dialect="duckdb"
        )
    except SQLSecurityError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    con = duckdb.connect(":memory:")
    try:
        con.execute(
            "CREATE TABLE tenant_docs (tenant_id VARCHAR, status VARCHAR, authority_tier VARCHAR, product VARCHAR)"
        )
        if rows:
            con.executemany(
                "INSERT INTO tenant_docs VALUES (?, ?, ?, ?)",
                [(r["tenant_id"], r["status"], r["authority_tier"], r["product"]) for r in rows],
            )
        result_rows = con.execute(safe_sql).fetchall()
    finally:
        con.close()

    return {
        "metric": body.metric,
        "total_records": len(rows),
        "sql_validated": True,
        "series": [{"label": str(dim), "count": int(cnt)} for dim, cnt in result_rows],
    }
