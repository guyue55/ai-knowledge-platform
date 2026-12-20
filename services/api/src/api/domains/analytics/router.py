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
from api.authz.openfga_client import OpenFGAAuthzClient

router = APIRouter(prefix="/api/v1/analytics", tags=["analytics"])


class AnalyticsQueryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metric: Literal["by_status", "by_product", "by_authority"] = "by_product"
    project_id: str | None = None


def get_analytics_user() -> VerifiedUser:
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing authenticated user")


def get_analytics_session_factory() -> async_sessionmaker[AsyncSession]:
    raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database not configured")


def get_analytics_fga() -> OpenFGAAuthzClient:
    raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="OpenFGA not configured")


AnalyticsUserDep = Annotated[VerifiedUser, Depends(get_analytics_user)]
SessionFactoryDep = Annotated[async_sessionmaker[AsyncSession], Depends(get_analytics_session_factory)]
AnalyticsFgaDep = Annotated[OpenFGAAuthzClient, Depends(get_analytics_fga)]


@router.post("/query")
async def run_deterministic_analytics(
    body: AnalyticsQueryRequest,
    user: AnalyticsUserDep,
    sf: SessionFactoryDep,
    fga: AnalyticsFgaDep,
) -> dict[str, Any]:
    """仅统计当前用户有权限访问的知识库（支持按 project_id 进一步收窄），零 LLM 心算。"""
    visible = await fga.list_visible_containers(user.user_id)
    proj_ids = sorted(visible.project_ids)
    folder_ids = sorted(visible.folder_ids)
    if body.project_id:
        if body.project_id not in visible.project_ids:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="No permission to view this project")
        proj_ids = [body.project_id]
        folder_ids = []
    if not proj_ids and not folder_ids:
        return {"metric": body.metric, "total_records": 0, "sql_validated": True, "series": []}

    # by_product / by_authority 仅统计活跃文档，与 MCP 统计口径保持一致；by_status 保留全状态分布
    active_filter = "" if body.metric == "by_status" else "AND d.status = 'active'"
    async with tenant_transaction(sf, user.tenant_id) as session:
        rows = (
            await session.execute(
                text(
                    f"""
                    SELECT
                        ds.tenant_id,
                        ds.status,
                        COALESCE(d.authority_tier, ds.authority_tier) AS authority_tier,
                        COALESCE(NULLIF(ds.metadata->>'product', ''), '(未分类)') AS product
                    FROM public.documents d
                    LEFT JOIN public.document_state ds
                      ON ds.tenant_id = d.tenant_id AND ds.document_id = d.id
                    WHERE (
                        (cardinality(CAST(:project_ids AS text[])) > 0 AND d.project_id = ANY(CAST(:project_ids AS text[])))
                     OR (cardinality(CAST(:folder_ids AS text[])) > 0 AND d.folder_id = ANY(CAST(:folder_ids AS text[])))
                    ) {active_filter}
                    """
                ),
                {"project_ids": proj_ids, "folder_ids": folder_ids},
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
