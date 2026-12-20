"""项目成员与细粒度权限治理 API（基于 OpenFGA 实时授/撤权 + PG17 审计日志）。"""

import hashlib
import json
import secrets
import uuid
from typing import Annotated, Any, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from shared_py.db.rls import tenant_transaction
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from api.auth.jwt import VerifiedUser
from api.auth.keycloak_admin import (
    KeycloakAdminClient,
    KeycloakAdminError,
    KeycloakAdminNotConfigured,
    KeycloakTenantMismatch,
)
from api.authz.openfga_client import OpenFGAAuthzClient

router = APIRouter(prefix="/api/v1/governance", tags=["governance"])


class MemberGrantRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_user_id: str = Field(min_length=1, max_length=128)
    relation: Literal["viewer", "editor", "admin"] = "viewer"


class TenantMemberCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: str = Field(min_length=1, max_length=128)
    display_name: str = Field(default="", max_length=200)
    email: str = Field(default="", max_length=256)
    role: Literal["admin", "member"] = "member"
    create_login_account: bool = False
    initial_password: str | None = Field(default=None, max_length=128)
    temporary_password: bool = True


class TenantMemberResetPasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    new_password: str = Field(min_length=8, max_length=128)
    temporary: bool = True


class TenantMemberUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: str | None = Field(default=None, max_length=200)
    email: str | None = Field(default=None, max_length=256)
    role: Literal["admin", "member"] | None = None
    status: Literal["active", "disabled"] | None = None


class IngestCredentialCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    allowed_source_systems: list[str] = Field(default_factory=list)
    allowed_project_ids: list[str] = Field(default_factory=list)
    max_authority_tier: Literal["reference", "curated", "official"] = "reference"


async def _require_tenant_admin(user: VerifiedUser, fga: OpenFGAAuthzClient) -> None:
    is_admin = await fga.check_relation(
        user_id=user.user_id, relation="admin", object_ref=f"tenant:{user.tenant_id}"
    )
    if not is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only tenant admin can manage workspace members or credentials",
        )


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


@router.get("/tenant-members")
async def list_tenant_members(
    user: GovUserDep,
    sf: GovSfDep,
    fga: GovFgaDep,
) -> dict[str, Any]:
    """列出当前空间成员目录（仅空间管理员可见，供授权下拉选择与账号治理）。"""
    await _require_tenant_admin(user, fga)
    async with tenant_transaction(sf, user.tenant_id) as session:
        rows = (
            await session.execute(
                text(
                    "SELECT user_id, display_name, email, role, status, created_at, updated_at "
                    "FROM public.tenant_members ORDER BY created_at ASC, user_id ASC"
                )
            )
        ).mappings().all()
    kc = KeycloakAdminClient()
    return {
        "account_management_enabled": kc.is_configured,
        "items": [
            {
                "user_id": str(r["user_id"]),
                "display_name": str(r["display_name"] or r["user_id"]),
                "email": str(r["email"] or ""),
                "role": str(r["role"]),
                "status": str(r["status"]),
                "updated_at": r["updated_at"].isoformat() if r["updated_at"] else None,
            }
            for r in rows
        ]
    }


@router.post("/tenant-members", status_code=status.HTTP_201_CREATED)
async def add_tenant_member(
    body: TenantMemberCreateRequest,
    user: GovUserDep,
    sf: GovSfDep,
    fga: GovFgaDep,
) -> dict[str, Any]:
    """登记/邀请空间成员并同步 OpenFGA 租户关系（仅空间管理员）。"""
    await _require_tenant_admin(user, fga)
    target_uid = body.user_id.strip()
    if not target_uid:
        raise HTTPException(status_code=422, detail="user_id 不能为空")
    account_created = False
    if body.create_login_account:
        if not (body.initial_password or "").strip():
            raise HTTPException(status_code=422, detail="创建登录账号时必须填写初始密码（至少 8 位）")
        kc = KeycloakAdminClient()
        try:
            await kc.create_user(
                username=target_uid,
                email=body.email.strip(),
                display_name=body.display_name.strip() or target_uid,
                password=body.initial_password.strip(),  # type: ignore[union-attr]
                tenant_id=user.tenant_id,
                temporary=body.temporary_password,
            )
            account_created = True
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except KeycloakAdminNotConfigured as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except KeycloakAdminError as exc:
            raise HTTPException(status_code=409 if "已存在" in str(exc) else 502, detail=str(exc)) from exc
    tenant_obj = f"tenant:{user.tenant_id}"
    try:
        await fga.grant_relation(user_id=target_uid, relation=body.role, object_ref=tenant_obj)
    except httpx.HTTPStatusError as exc:
        if not _is_idempotent_fga_write_error(exc, is_grant=True):
            raise HTTPException(status_code=502, detail="OpenFGA sync failed") from exc
    async with tenant_transaction(sf, user.tenant_id) as session:
        await session.execute(
            text(
                "INSERT INTO public.tenant_members (tenant_id, user_id, display_name, email, role, status) "
                "VALUES (:t, :u, :dn, :em, :r, 'active') "
                "ON CONFLICT (tenant_id, user_id) DO UPDATE SET "
                "display_name = EXCLUDED.display_name, email = EXCLUDED.email, "
                "role = EXCLUDED.role, status = 'active', updated_at = NOW()"
            ),
            {
                "t": user.tenant_id,
                "u": target_uid,
                "dn": body.display_name.strip() or target_uid,
                "em": body.email.strip(),
                "r": body.role,
            },
        )
        await session.execute(
            text(
                "INSERT INTO audit.audit_events (tenant_id, actor_id, action, resource_type, resource_id, detail) "
                "VALUES (:t, :a, 'member:add', 'tenant_member', :uid, CAST(:detail AS jsonb))"
            ),
            {
                "t": user.tenant_id,
                "a": f"user:{user.user_id}",
                "uid": target_uid,
                "detail": json.dumps(
                    {
                        "role": body.role,
                        "email": body.email.strip(),
                        "account_created": account_created,
                    },
                    ensure_ascii=False,
                ),
            },
        )
    return {
        "user_id": target_uid,
        "display_name": body.display_name.strip() or target_uid,
        "role": body.role,
        "status": "active",
        "account_created": account_created,
    }


@router.patch("/tenant-members/{target_user_id}")
async def update_tenant_member(
    target_user_id: str,
    body: TenantMemberUpdateRequest,
    user: GovUserDep,
    sf: GovSfDep,
    fga: GovFgaDep,
) -> dict[str, Any]:
    """更新空间成员显示名、角色或启停状态（仅空间管理员，禁止自我降权或禁用）。"""
    await _require_tenant_admin(user, fga)
    if target_user_id == user.user_id and (body.role == "member" or body.status == "disabled"):
        raise HTTPException(status_code=400, detail="不能降权或禁用当前登录管理员自身")
    async with tenant_transaction(sf, user.tenant_id) as session:
        existing = (
            await session.execute(
                text("SELECT user_id, display_name, email, role, status FROM public.tenant_members WHERE user_id = :u"),
                {"u": target_user_id},
            )
        ).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="成员不存在")
    new_dn = existing["display_name"] if body.display_name is None else body.display_name.strip()
    new_em = existing["email"] if body.email is None else body.email.strip()
    new_role = str(existing["role"]) if body.role is None else body.role
    new_status = str(existing["status"]) if body.status is None else body.status
    tenant_obj = f"tenant:{user.tenant_id}"

    # 先同步 Keycloak（并校验 tenant_id 归属），避免持有 DB 事务做外部 HTTP 或造成跨系统状态撕裂
    kc_synced: bool | None = None
    if body.status is not None and body.status != str(existing["status"]):
        kc = KeycloakAdminClient()
        if kc.is_configured:
            try:
                await kc.set_user_enabled(
                    username=target_user_id,
                    tenant_id=user.tenant_id,
                    enabled=(new_status == "active"),
                )
                kc_synced = True
            except KeycloakTenantMismatch as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
            except KeycloakAdminError:
                kc_synced = False

    if new_status == "disabled":
        for rel in ("admin", "member"):
            try:
                await fga.revoke_relation(user_id=target_user_id, relation=rel, object_ref=tenant_obj)
            except httpx.HTTPStatusError as exc:
                if not _is_idempotent_fga_write_error(exc, is_grant=False):
                    raise HTTPException(status_code=502, detail="OpenFGA revoke failed") from exc
    elif new_role != str(existing["role"]) or str(existing["status"]) == "disabled":
        old_rel = "admin" if new_role == "member" else "member"
        try:
            await fga.grant_relation(user_id=target_user_id, relation=new_role, object_ref=tenant_obj)
        except httpx.HTTPStatusError as exc:
            if not _is_idempotent_fga_write_error(exc, is_grant=True):
                raise HTTPException(status_code=502, detail="OpenFGA grant failed") from exc
        try:
            await fga.revoke_relation(user_id=target_user_id, relation=old_rel, object_ref=tenant_obj)
        except httpx.HTTPStatusError as exc:
            if not _is_idempotent_fga_write_error(exc, is_grant=False):
                raise HTTPException(status_code=502, detail="OpenFGA revoke failed") from exc

    async with tenant_transaction(sf, user.tenant_id) as session:
        await session.execute(
            text(
                "UPDATE public.tenant_members SET display_name=:dn, email=:em, role=:r, status=:st, updated_at=NOW() "
                "WHERE user_id=:u"
            ),
            {"dn": new_dn, "em": new_em, "r": new_role, "st": new_status, "u": target_user_id},
        )
        await session.execute(
            text(
                "INSERT INTO audit.audit_events (tenant_id, actor_id, action, resource_type, resource_id, detail) "
                "VALUES (:t, :a, 'member:update', 'tenant_member', :uid, CAST(:detail AS jsonb))"
            ),
            {
                "t": user.tenant_id,
                "a": f"user:{user.user_id}",
                "uid": target_user_id,
                "detail": json.dumps({"role": new_role, "status": new_status, "kc_synced": kc_synced}, ensure_ascii=False),
            },
        )
    return {
        "user_id": target_user_id,
        "display_name": new_dn,
        "email": new_em,
        "role": new_role,
        "status": new_status,
        "kc_synced": kc_synced,
    }


@router.get("/feedback-summary")
async def get_tenant_feedback_summary(
    user: GovUserDep,
    sf: GovSfDep,
    fga: GovFgaDep,
    vote: Literal["all", "down", "up"] = "all",
    limit: int = 30,
) -> dict[str, Any]:
    """全空间问答反馈汇总（仅空间管理员可见，便于定位点踩问题补齐知识库）。"""
    await _require_tenant_admin(user, fga)
    capped = max(1, min(limit, 100))
    where_sql = ""
    if vote == "down":
        where_sql = "WHERE score < 0.5 "
    elif vote == "up":
        where_sql = "WHERE score >= 0.5 "
    async with tenant_transaction(sf, user.tenant_id) as session:
        agg = (
            await session.execute(
                text(
                    "SELECT "
                    "  COUNT(*) FILTER (WHERE score >= 0.5) AS up_cnt, "
                    "  COUNT(*) FILTER (WHERE score < 0.5) AS down_cnt "
                    "FROM public.qa_feedback"
                )
            )
        ).mappings().one()
        rows = (
            await session.execute(
                text(
                    f"SELECT id, trace_id, user_id, score, comment, created_at "
                    f"FROM public.qa_feedback {where_sql}"
                    "ORDER BY created_at DESC LIMIT :lim"
                ),
                {"lim": capped},
            )
        ).mappings().all()
    return {
        "up_count": int(agg["up_cnt"] or 0),
        "down_count": int(agg["down_cnt"] or 0),
        "items": [
            {
                "id": str(r["id"]),
                "trace_id": str(r["trace_id"]),
                "user_id": str(r["user_id"]),
                "vote": "up" if float(r["score"]) >= 0.5 else "down",
                "comment": str(r["comment"] or ""),
                "created_at": r["created_at"].isoformat() if r["created_at"] else None,
            }
            for r in rows
        ],
    }


@router.post("/tenant-members/{target_user_id}/reset-password")
async def reset_tenant_member_password(
    target_user_id: str,
    body: TenantMemberResetPasswordRequest,
    user: GovUserDep,
    sf: GovSfDep,
    fga: GovFgaDep,
) -> dict[str, Any]:
    """重置本空间成员的 Keycloak 登录密码（严格校验 tenant_id 归属，防止跨租户操作）。"""
    await _require_tenant_admin(user, fga)
    kc = KeycloakAdminClient()
    try:
        await kc.reset_password(
            username=target_user_id,
            tenant_id=user.tenant_id,
            new_password=body.new_password,
            temporary=body.temporary,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except KeycloakAdminNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except KeycloakTenantMismatch as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except KeycloakAdminError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    async with tenant_transaction(sf, user.tenant_id) as session:
        await session.execute(
            text(
                "INSERT INTO audit.audit_events (tenant_id, actor_id, action, resource_type, resource_id, detail) "
                "VALUES (:t, :a, 'member:reset_password', 'tenant_member', :uid, CAST(:detail AS jsonb))"
            ),
            {
                "t": user.tenant_id,
                "a": f"user:{user.user_id}",
                "uid": target_user_id,
                "detail": json.dumps({"temporary": body.temporary}, ensure_ascii=False),
            },
        )
    return {"status": "password_reset", "user_id": target_user_id, "temporary": body.temporary}


@router.delete("/tenant-members/{target_user_id}")
async def remove_tenant_member(
    target_user_id: str,
    user: GovUserDep,
    sf: GovSfDep,
    fga: GovFgaDep,
) -> dict[str, Any]:
    """移出空间成员并级联撤销其在租户与本空间全部知识库上的关系（禁止移除自身）。"""
    await _require_tenant_admin(user, fga)
    if target_user_id == user.user_id:
        raise HTTPException(status_code=400, detail="不能移除当前登录管理员自身")
    tenant_obj = f"tenant:{user.tenant_id}"
    for rel in ("admin", "member"):
        try:
            await fga.revoke_relation(user_id=target_user_id, relation=rel, object_ref=tenant_obj)
        except httpx.HTTPStatusError as exc:
            if not _is_idempotent_fga_write_error(exc, is_grant=False):
                raise HTTPException(status_code=502, detail="OpenFGA revoke failed") from exc
    async with tenant_transaction(sf, user.tenant_id) as session:
        proj_ids = [
            str(r[0]) for r in (await session.execute(text("SELECT id FROM public.projects"))).all()
        ]
        folder_ids = [
            str(r[0]) for r in (await session.execute(text("SELECT id FROM public.folders"))).all()
        ]
    for pid in proj_ids:
        for rel in ("admin", "editor", "viewer"):
            try:
                await fga.revoke_relation(user_id=target_user_id, relation=rel, object_ref=f"project:{pid}")
            except httpx.HTTPStatusError as exc:
                if not _is_idempotent_fga_write_error(exc, is_grant=False):
                    raise HTTPException(status_code=502, detail="OpenFGA project revoke failed") from exc
    for fid in folder_ids:
        for rel in ("editor", "viewer"):
            try:
                await fga.revoke_relation(user_id=target_user_id, relation=rel, object_ref=f"folder:{fid}")
            except httpx.HTTPStatusError as exc:
                if not _is_idempotent_fga_write_error(exc, is_grant=False):
                    raise HTTPException(status_code=502, detail="OpenFGA folder revoke failed") from exc
    async with tenant_transaction(sf, user.tenant_id) as session:
        await session.execute(text("DELETE FROM public.tenant_members WHERE user_id = :u"), {"u": target_user_id})
        await session.execute(
            text(
                "INSERT INTO audit.audit_events (tenant_id, actor_id, action, resource_type, resource_id, detail) "
                "VALUES (:t, :a, 'member:remove', 'tenant_member', :uid, CAST(:detail AS jsonb))"
            ),
            {
                "t": user.tenant_id,
                "a": f"user:{user.user_id}",
                "uid": target_user_id,
                "detail": json.dumps(
                    {"revoked_projects_count": len(proj_ids), "revoked_folders_count": len(folder_ids)}
                ),
            },
        )
    return {"status": "removed", "user_id": target_user_id, "revoked_projects_count": len(proj_ids)}


@router.get("/credentials")
async def list_ingest_credentials(
    user: GovUserDep,
    sf: GovSfDep,
    fga: GovFgaDep,
) -> dict[str, Any]:
    """列出当前空间外部推送凭据（仅返回前缀与权限范围，绝不返回哈希或明文）。"""
    await _require_tenant_admin(user, fga)
    async with tenant_transaction(sf, user.tenant_id) as session:
        rows = (
            await session.execute(
                text(
                    "SELECT id, name, key_prefix, allowed_source_systems, allowed_project_ids, "
                    "max_authority_tier, status, created_by, created_at "
                    "FROM public.ingest_credentials ORDER BY created_at DESC"
                )
            )
        ).mappings().all()
    return {
        "items": [
            {
                "id": str(r["id"]),
                "name": str(r["name"]),
                "key_prefix": str(r["key_prefix"]),
                "allowed_source_systems": list(r["allowed_source_systems"] or []),
                "allowed_project_ids": list(r["allowed_project_ids"] or []),
                "max_authority_tier": str(r["max_authority_tier"]),
                "status": str(r["status"]),
                "created_by": str(r["created_by"]),
                "created_at": r["created_at"].isoformat() if r["created_at"] else None,
            }
            for r in rows
        ]
    }


@router.post("/credentials", status_code=status.HTTP_201_CREATED)
async def create_ingest_credential(
    body: IngestCredentialCreateRequest,
    user: GovUserDep,
    sf: GovSfDep,
    fga: GovFgaDep,
) -> dict[str, Any]:
    """生成外部推送 M2M API Key（仅本次响应返回一次明文，数据库只存 SHA-256 哈希）。"""
    await _require_tenant_admin(user, fga)
    cred_id = f"cred_{uuid.uuid4().hex[:12]}"
    raw_key = f"ak_{secrets.token_urlsafe(24)}"
    key_prefix = raw_key[:10]
    key_hash = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
    async with tenant_transaction(sf, user.tenant_id) as session:
        await session.execute(
            text(
                "INSERT INTO public.ingest_credentials "
                "(id, tenant_id, name, key_prefix, key_hash, allowed_source_systems, allowed_project_ids, "
                "max_authority_tier, status, created_by) "
                "VALUES (:id, :t, :name, :pfx, :hash, CAST(:srcs AS jsonb), CAST(:pids AS jsonb), :tier, 'active', :actor)"
            ),
            {
                "id": cred_id,
                "t": user.tenant_id,
                "name": body.name.strip(),
                "pfx": key_prefix,
                "hash": key_hash,
                "srcs": json.dumps([s.strip() for s in body.allowed_source_systems if s.strip()]),
                "pids": json.dumps([p.strip() for p in body.allowed_project_ids if p.strip()]),
                "tier": body.max_authority_tier,
                "actor": user.user_id,
            },
        )
        await session.execute(
            text(
                "INSERT INTO audit.audit_events (tenant_id, actor_id, action, resource_type, resource_id, detail) "
                "VALUES (:t, :a, 'credential:create', 'ingest_credential', :cid, CAST(:detail AS jsonb))"
            ),
            {
                "t": user.tenant_id,
                "a": f"user:{user.user_id}",
                "cid": cred_id,
                "detail": json.dumps({"name": body.name.strip(), "key_prefix": key_prefix}, ensure_ascii=False),
            },
        )
    return {"id": cred_id, "name": body.name.strip(), "key_prefix": key_prefix, "api_key": raw_key, "status": "active"}


@router.delete("/credentials/{cred_id}")
async def revoke_ingest_credential(
    cred_id: str,
    user: GovUserDep,
    sf: GovSfDep,
    fga: GovFgaDep,
) -> dict[str, Any]:
    """吊销外部推送凭据（逻辑置为 revoked 并写审计）。"""
    await _require_tenant_admin(user, fga)
    async with tenant_transaction(sf, user.tenant_id) as session:
        res = await session.execute(
            text("UPDATE public.ingest_credentials SET status = 'revoked' WHERE id = :id"),
            {"id": cred_id},
        )
        if not res.rowcount:
            raise HTTPException(status_code=404, detail="凭据不存在")
        await session.execute(
            text(
                "INSERT INTO audit.audit_events (tenant_id, actor_id, action, resource_type, resource_id, detail) "
                "VALUES (:t, :a, 'credential:revoke', 'ingest_credential', :cid, '{}'::jsonb)"
            ),
            {"t": user.tenant_id, "a": f"user:{user.user_id}", "cid": cred_id},
        )
    return {"status": "revoked", "id": cred_id}
