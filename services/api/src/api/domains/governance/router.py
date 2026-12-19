"""项目成员与细粒度权限治理 API（基于 OpenFGA 实时授/撤权 + PG17 审计日志）。"""

import json
from typing import Annotated, Any, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from shared_py.db.rls import tenant_transaction
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from api.auth.jwt import VerifiedUser
from api.authz.openfga_client import OpenFGAAuthzClient

router = APIRouter(prefix="/api/v1/governance", tags=["governance"])


class MemberGrantRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_user_id: str = Field(min_length=1, max_length=128)
    relation: Literal["viewer", "editor", "admin"] = "viewer"


def get_gov_user() -> VerifiedUser:
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing authenticated user")


def get_gov_session_factory() -> async_sessionmaker[AsyncSession]:
    raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database not configured")


def get_gov_fga() -> OpenFGAAuthzClient:
    raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="OpenFGA not configured")


GovUserDep = Annotated[VerifiedUser, Depends(get_gov_user)]
GovSfDep = Annotated[async_sessionmaker[AsyncSession], Depends(get_gov_session_factory)]
GovFgaDep = Annotated[OpenFGAAuthzClient, Depends(get_gov_fga)]


@router.get("/projects/{project_id}/members")
async def list_project_members(
    project_id: str,
    user: GovUserDep,
    fga: GovFgaDep,
) -> dict[str, Any]:
    """查看项目成员权限列表（仅项目可见成员可读取，并标注当前用户是否为 owner）。"""
    obj = f"project:{project_id}"
    can_view = await fga.check_relation(user_id=user.user_id, relation="viewer", object_ref=obj)
    if not can_view:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="No permission to inspect project members")
    is_admin = await fga.check_relation(user_id=user.user_id, relation="admin", object_ref=obj)
    members = await fga.read_object_tuples(obj)
    return {"project_id": project_id, "is_admin": is_admin, "members": members}


def _is_idempotent_fga_write_error(exc: httpx.HTTPStatusError, *, is_grant: bool) -> bool:
    """仅将 OpenFGA 明确的幂等错误（元组已存在/不存在）视作无副作用成功，其余 400 一律报错。"""
    if exc.response.status_code != 400:
        return False
    body_text = exc.response.text.lower()
    if is_grant:
        return "already exists" in body_text or "cannot write a tuple which already exists" in body_text
    return "does not exist" in body_text or "cannot delete a tuple which does not exist" in body_text


@router.post("/projects/{project_id}/members", status_code=status.HTTP_201_CREATED)
async def grant_project_member(
    project_id: str,
    body: MemberGrantRequest,
    user: GovUserDep,
    sf: GovSfDep,
    fga: GovFgaDep,
) -> dict[str, Any]:
    """授予项目成员权限（仅项目 owner 可执行，强制写 audit.audit_events）。"""
    obj = f"project:{project_id}"
    is_admin = await fga.check_relation(user_id=user.user_id, relation="admin", object_ref=obj)
    if not is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only project admin can grant access")

    try:
        await fga.grant_relation(user_id=body.target_user_id.strip(), relation=body.relation, object_ref=obj)
    except httpx.HTTPStatusError as exc:
        if not _is_idempotent_fga_write_error(exc, is_grant=True):
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="OpenFGA grant failed") from exc

    async with tenant_transaction(sf, user.tenant_id) as session:
        await session.execute(
            text(
                "INSERT INTO audit.audit_events (tenant_id, actor_id, action, resource_type, resource_id, detail) "
                "VALUES (:t, :a, 'governance:grant', 'project', :pid, CAST(:detail AS jsonb))"
            ),
            {
                "t": user.tenant_id,
                "a": f"user:{user.user_id}",
                "pid": project_id,
                "detail": json.dumps(
                    {"target_user_id": body.target_user_id.strip(), "relation": body.relation},
                    ensure_ascii=False,
                ),
            },
        )
    return {"status": "granted", "project_id": project_id, "target_user_id": body.target_user_id.strip(), "relation": body.relation}


@router.delete("/projects/{project_id}/members")
async def revoke_project_member(
    project_id: str,
    target_user_id: str,
    relation: Literal["viewer", "editor", "admin"],
    user: GovUserDep,
    sf: GovSfDep,
    fga: GovFgaDep,
) -> dict[str, Any]:
    """撤销项目成员权限（仅项目 admin 可执行；禁止撤销自身 admin 防止项目无主）。"""
    obj = f"project:{project_id}"
    is_admin = await fga.check_relation(user_id=user.user_id, relation="admin", object_ref=obj)
    if not is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only project admin can revoke access")
    if target_user_id == user.user_id and relation == "admin":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot revoke your own admin role")

    try:
        await fga.revoke_relation(user_id=target_user_id, relation=relation, object_ref=obj)
    except httpx.HTTPStatusError as exc:
        if not _is_idempotent_fga_write_error(exc, is_grant=False):
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="OpenFGA revoke failed") from exc

    async with tenant_transaction(sf, user.tenant_id) as session:
        await session.execute(
            text(
                "INSERT INTO audit.audit_events (tenant_id, actor_id, action, resource_type, resource_id, detail) "
                "VALUES (:t, :a, 'governance:revoke', 'project', :pid, CAST(:detail AS jsonb))"
            ),
            {
                "t": user.tenant_id,
                "a": f"user:{user.user_id}",
                "pid": project_id,
                "detail": json.dumps(
                    {"target_user_id": target_user_id, "relation": relation},
                    ensure_ascii=False,
                ),
            },
        )
    return {"status": "revoked", "project_id": project_id, "target_user_id": target_user_id, "relation": relation}


@router.get("/audit-logs")
async def list_recent_audit_logs(
    user: GovUserDep,
    sf: GovSfDep,
    limit: int = 25,
    offset: int = 0,
    action: str = "",
    q: str = "",
) -> dict[str, Any]:
    """查询当前租户近期不可篡改审计日志（支持按动作前缀、关键词过滤与分页，严格在 PG17 RLS 事务内只读返回）。"""
    capped = max(1, min(limit, 100))
    safe_offset = max(0, offset)
    act = action.strip()
    kw = q.strip()
    where_sql = (
        "WHERE (:act = '' OR action LIKE (:act || '%')) "
        "  AND (:kw = '' OR actor_id ILIKE ('%' || :kw || '%') "
        "       OR resource_id ILIKE ('%' || :kw || '%') "
        "       OR action ILIKE ('%' || :kw || '%')) "
    )
    params = {"lim": capped, "off": safe_offset, "act": act, "kw": kw}
    async with tenant_transaction(sf, user.tenant_id) as session:
        total = int(
            (
                await session.execute(
                    text(f"SELECT COUNT(*) FROM audit.audit_events {where_sql}"),
                    params,
                )
            ).scalar_one()
        )
        rows = (
            await session.execute(
                text(
                    "SELECT id, actor_id, action, resource_type, resource_id, detail, created_at "
                    f"FROM audit.audit_events {where_sql}"
                    "ORDER BY created_at DESC LIMIT :lim OFFSET :off"
                ),
                params,
            )
        ).mappings().all()
        return {
            "total": total,
            "offset": safe_offset,
            "limit": capped,
            "items": [
                {
                    "id": str(r["id"]),
                    "actor_id": r["actor_id"],
                    "action": r["action"],
                    "resource_type": r["resource_type"],
                    "resource_id": r["resource_id"],
                    "detail": r["detail"],
                    "created_at": r["created_at"].isoformat() if r["created_at"] else None,
                }
                for r in rows
            ]
        }
