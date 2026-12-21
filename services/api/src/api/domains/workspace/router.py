"""已登录用户交互式入库与可见项目查询接口（复用同一套脱敏/门禁/PG17/OpenFGA 管线）。"""

import asyncio
import io
import json
import re
import uuid
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

import httpx
from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from shared_py.db.rls import tenant_transaction
from shared_py.ingestion.distill import process_ingestion_record
from shared_py.ingestion.redaction import redact_text_local
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from api.auth.jwt import VerifiedUser
from api.authz.openfga_client import OpenFGAAuthzClient
from api.db.models import AuditEvent
from api.domains.ingest.parser import (
    IMAGE_EXTS,
    SUPPORTED_EXTS,
    ScannedDocumentError,
    UnsupportedFileError,
    parse_document_bytes,
)
from api.domains.ingest.pg_repository import PgKnowledgeRepository
from api.rag.model_config import load_tenant_model_configs

router = APIRouter(prefix="/api/v1/workspace", tags=["workspace"])


class WorkspaceIngestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(min_length=1, max_length=64)
    title: str | None = Field(default=None, max_length=500)
    content: str = Field(min_length=1)
    ingest_mode: Literal["raw", "distill", "auto"] = "auto"
    ticket_status: str = Field(default="done", max_length=32)
    source_url: str = Field(default="", max_length=500)
    external_id: str | None = Field(default=None, max_length=128)


def _resolve_ingest_title(raw_title: str | None, content: str) -> str:
    """标题留空时按确定性规则提取：优先首个 Markdown 标题，其次首个非空行前 60 字。"""
    cleaned = (raw_title or "").strip()
    if cleaned:
        return cleaned[:500]
    lines = [ln.strip() for ln in content.splitlines() if ln.strip()]
    for ln in lines:
        m = re.match(r"^#{1,6}\s+(.+)$", ln)
        if m:
            heading = m.group(1).strip()
            if heading:
                return heading[:60]
    if lines:
        first = re.sub(r"^[>\-*•]+\s*", "", lines[0]).strip()
        if first:
            return first[:60]
    return f"未命名文档-{datetime.now(UTC).strftime('%Y%m%d')}"


class ProjectNameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    description: str | None = Field(default=None, max_length=500)
    is_public: bool | None = None


class DocumentUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    content: str = Field(min_length=1)
    authority_tier: Literal["reference", "curated", "official"] | None = None
    expected_version: int | None = Field(default=None, ge=1)


class DocumentMoveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_project_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
    target_folder_id: str | None = Field(default=None, max_length=64)


class FolderCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    parent_id: str | None = Field(default=None, max_length=64)


class FolderRenameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class CreateProjectRequest(ProjectNameRequest):
    request_id: uuid.UUID


def get_ws_user() -> VerifiedUser:
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing authenticated user")


def get_ws_session_factory() -> async_sessionmaker[AsyncSession]:
    raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database not configured")


def get_ws_pg_repo() -> PgKnowledgeRepository:
    raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Repository not configured")


def get_ws_fga() -> OpenFGAAuthzClient:
    raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="OpenFGA not configured")


WsUserDep = Annotated[VerifiedUser, Depends(get_ws_user)]
WsSfDep = Annotated[async_sessionmaker[AsyncSession], Depends(get_ws_session_factory)]
WsRepoDep = Annotated[PgKnowledgeRepository, Depends(get_ws_pg_repo)]
WsFgaDep = Annotated[OpenFGAAuthzClient, Depends(get_ws_fga)]


@router.get("/identity")
async def get_workspace_identity(
    user: WsUserDep, sf: WsSfDep, fga: WsFgaDep
) -> dict[str, Any]:
    """只读取登录身份所在空间，空间角色由授权服务判断。"""
    async with tenant_transaction(sf, user.tenant_id) as session:
        name = (
            await session.execute(
                text("SELECT name FROM public.tenants WHERE id = :tenant_id"),
                {"tenant_id": user.tenant_id},
            )
        ).scalar_one_or_none()
    role = None
    try:
        if await fga.check_relation(
            user_id=user.user_id, relation="admin", object_ref=f"tenant:{user.tenant_id}"
        ):
            role = "admin"
        elif await fga.check_relation(
            user_id=user.user_id, relation="member", object_ref=f"tenant:{user.tenant_id}"
        ):
            role = "member"
    except httpx.HTTPError:
        # 授权服务不可用时仍可显示空间名，但不推断角色。
        pass
    # 仅在授权服务明确确认角色后才 JIT 登记至空间成员目录，避免断连时猜写默认角色。
    if role is not None:
        try:
            async with tenant_transaction(sf, user.tenant_id) as session:
                await session.execute(
                    text(
                        "INSERT INTO public.tenant_members (tenant_id, user_id, display_name, role, status) "
                        "VALUES (:t, :u, :dn, :r, 'active') "
                        "ON CONFLICT (tenant_id, user_id) DO UPDATE SET "
                        "role = :r, updated_at = NOW()"
                    ),
                    {"t": user.tenant_id, "u": user.user_id, "dn": user.user_id, "r": role},
                )
        except Exception as exc:  # noqa: BLE001 — 单测内存桩无此表时不得阻断身份返回
            _ = exc
    return {"workspace_name": name, "role": role}


async def _list_workspace_projects(
    user: VerifiedUser,
    sf: async_sessionmaker[AsyncSession],
    fga: OpenFGAAuthzClient,
    *,
    relation: Literal["viewer", "editor"],
) -> dict[str, Any]:
    proj_ids = sorted(await fga.list_project_ids(user.user_id, relation=relation))
    if not proj_ids:
        return {"projects": []}
    async with tenant_transaction(sf, user.tenant_id) as session:
        rows = (
            await session.execute(
                text(
                    "SELECT p.id, p.name, p.description, p.is_public, "
                    "       CAST(COALESCE(COUNT(d.id), 0) AS integer) AS doc_count "
                    "FROM public.projects p "
                    "LEFT JOIN public.documents d "
                    "  ON d.tenant_id = p.tenant_id AND d.project_id = p.id AND d.status = 'active' "
                    "WHERE p.tenant_id = :tenant_id AND p.id = ANY(CAST(:ids AS text[])) "
                    "GROUP BY p.id, p.name, p.description, p.is_public, p.created_at "
                    "ORDER BY p.created_at DESC, p.id ASC"
                ),
                {"tenant_id": user.tenant_id, "ids": proj_ids},
            )
        ).mappings().all()
        return {"projects": [dict(r) for r in rows]}


@router.get("/projects")
async def list_visible_projects(
    user: WsUserDep, sf: WsSfDep, fga: WsFgaDep
) -> dict[str, Any]:
    return await _list_workspace_projects(user, sf, fga, relation="viewer")


@router.get("/writable-projects")
async def list_writable_projects(
    user: WsUserDep, sf: WsSfDep, fga: WsFgaDep
) -> dict[str, Any]:
    return await _list_workspace_projects(user, sf, fga, relation="editor")


async def _require_workspace_admin(user: VerifiedUser, fga: OpenFGAAuthzClient) -> None:
    try:
        allowed = await fga.check_relation(
            user_id=user.user_id, relation="admin", object_ref=f"tenant:{user.tenant_id}"
        )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail="暂时无法校验空间管理权限") from exc
    if not allowed:
        raise HTTPException(status_code=403, detail="仅空间管理员可以管理知识库")


@router.post("/projects", status_code=status.HTTP_201_CREATED)
async def create_private_project(
    body: CreateProjectRequest, user: WsUserDep, sf: WsSfDep, fga: WsFgaDep
) -> dict[str, Any]:
    await _require_workspace_admin(user, fga)
    project_id = f"proj_{uuid.uuid5(uuid.NAMESPACE_URL, f'ai-kb:project:{user.tenant_id}:{body.request_id}').hex}"
    desc_val = (body.description or "").strip()
    is_pub = bool(body.is_public)
    params = {"id": project_id, "t": user.tenant_id, "name": body.name, "desc": desc_val, "pub": is_pub}
    async with tenant_transaction(sf, user.tenant_id) as session:
        inserted = (
            await session.execute(
                text(
                    "INSERT INTO public.projects (id, tenant_id, name, description, is_public) "
                    "VALUES (:id, :t, :name, :desc, :pub) "
                    "ON CONFLICT (id) DO NOTHING RETURNING id, name, description, is_public"
                ),
                params,
            )
        ).mappings().first()
        if inserted:
            project = inserted
            session.add(AuditEvent(
                tenant_id=user.tenant_id,
                actor_id=f"user:{user.user_id}",
                action="project:creation_requested",
                resource_type="project",
                resource_id=project_id,
                detail={"name": body.name},
            ))
        else:
            project = (
                await session.execute(
                    text(
                        "SELECT p.id, p.name, p.description, p.is_public "
                        "FROM public.projects p WHERE p.id = :id AND p.tenant_id = :t "
                        "AND EXISTS (SELECT 1 FROM audit.audit_events a "
                        "WHERE a.tenant_id = p.tenant_id AND a.resource_id = p.id "
                        "AND a.resource_type = 'project' AND a.action = 'project:creation_requested' "
                        "AND a.detail->>'name' = :name)"
                    ),
                    params,
                )
            ).mappings().first()
            # 以原始创建审计核对请求内容，当前名称允许被之后的改名操作更新。
            if not project:
                raise HTTPException(status_code=409, detail="创建请求已使用，请刷新知识库列表")
        result = dict(project)

    # 先持久化请求。授权响应缺失时读回归属；同一请求重试不会产生第二个库或放宽可见性。
    try:
        if not await fga.project_has_tenant(project_id, user.tenant_id):
            try:
                await fga.write_project_tenant(project_id, user.tenant_id)
            except httpx.HTTPError:
                # 请求超时或重复写入均可能已经生效，以后续关系读回为准。
                pass
            if not await fga.project_has_tenant(project_id, user.tenant_id):
                raise HTTPException(status_code=503, detail="知识库已登记，权限尚未确认，请重试本次创建")
        if is_pub:
            await fga.set_project_public_viewer(
                project_id=project_id, tenant_id=user.tenant_id, is_public=True
            )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail="知识库已登记，权限尚未确认，请重试本次创建") from exc
    return result


@router.patch("/projects/{project_id}")
async def rename_project(
    project_id: str, body: ProjectNameRequest, user: WsUserDep, sf: WsSfDep, fga: WsFgaDep
) -> dict[str, Any]:
    await _require_workspace_admin(user, fga)
    async with tenant_transaction(sf, user.tenant_id) as session:
        project = (
            await session.execute(
                text(
                    "SELECT id, name, description, is_public FROM public.projects "
                    "WHERE id = :id AND tenant_id = :t FOR UPDATE"
                ),
                {"id": project_id, "t": user.tenant_id},
            )
        ).mappings().first()
        if not project:
            raise HTTPException(status_code=404, detail="知识库不存在")
        new_desc = project["description"] if body.description is None else body.description.strip()
        old_pub = bool(project["is_public"])
        new_pub = old_pub if body.is_public is None else bool(body.is_public)
        result = {"id": project["id"], "name": body.name, "description": new_desc, "is_public": new_pub}
        if new_pub != old_pub:
            try:
                await fga.set_project_public_viewer(
                    project_id=project_id, tenant_id=user.tenant_id, is_public=new_pub
                )
            except httpx.HTTPError as exc:
                raise HTTPException(status_code=503, detail="暂时无法同步知识库可见范围权限，请稍后重试") from exc
        if project["name"] != body.name or project["description"] != new_desc or old_pub != new_pub:
            await session.execute(
                text(
                    "UPDATE public.projects SET name = :name, description = :desc, is_public = :pub "
                    "WHERE id = :id AND tenant_id = :t"
                ),
                {"id": project_id, "t": user.tenant_id, "name": body.name, "desc": new_desc, "pub": new_pub},
            )
            session.add(AuditEvent(
                tenant_id=user.tenant_id,
                actor_id=f"user:{user.user_id}",
                action="project:rename",
                resource_type="project",
                resource_id=project_id,
                detail={"from": project["name"], "to": body.name, "description": new_desc, "is_public": new_pub},
            ))
        return result


@router.delete("/projects/{project_id}")
async def delete_project(
    project_id: str, user: WsUserDep, sf: WsSfDep, fga: WsFgaDep
) -> dict[str, Any]:
    """仅允许空间管理员删除无活跃文档的空知识库，避免级联误删正式知识。"""
    await _require_workspace_admin(user, fga)
    async with tenant_transaction(sf, user.tenant_id) as session:
        project = (
            await session.execute(
                text(
                    "SELECT id, name, is_public FROM public.projects "
                    "WHERE id = :id AND tenant_id = :t FOR UPDATE"
                ),
                {"id": project_id, "t": user.tenant_id},
            )
        ).mappings().first()
        if not project:
            raise HTTPException(status_code=404, detail="知识库不存在")
        active_docs = int(
            (
                await session.execute(
                    text(
                        "SELECT COUNT(*) FROM public.documents "
                        "WHERE project_id = :id AND tenant_id = :t AND status = 'active'"
                    ),
                    {"id": project_id, "t": user.tenant_id},
                )
            ).scalar_one()
        )
        if active_docs > 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"知识库内仍有 {active_docs} 篇活跃文档，请先移动或删除后再删除知识库",
            )
        await session.execute(
            text("DELETE FROM public.projects WHERE id = :id AND tenant_id = :t"),
            {"id": project_id, "t": user.tenant_id},
        )
        session.add(
            AuditEvent(
                tenant_id=user.tenant_id,
                actor_id=f"user:{user.user_id}",
                action="project:delete",
                resource_type="project",
                resource_id=project_id,
                detail={"name": project["name"], "was_public": bool(project["is_public"])},
            )
        )
    if bool(project["is_public"]):
        try:
            await fga.set_project_public_viewer(
                project_id=project_id, tenant_id=user.tenant_id, is_public=False
            )
        except httpx.HTTPError:
            pass
    return {"status": "deleted", "id": project_id}


@router.get("/projects/{project_id}/folders")
async def list_project_folders(
    project_id: str, user: WsUserDep, sf: WsSfDep, fga: WsFgaDep
) -> dict[str, Any]:
    can_view = await fga.check_relation(
        user_id=user.user_id, relation="viewer", object_ref=f"project:{project_id}"
    )
    if not can_view:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权查看该知识库的目录")
    async with tenant_transaction(sf, user.tenant_id) as session:
        rows = (
            await session.execute(
                text(
                    "SELECT id, project_id, parent_id, name, created_at "
                    "FROM public.folders WHERE project_id = :pid AND tenant_id = :t "
                    "ORDER BY created_at ASC, id ASC"
                ),
                {"pid": project_id, "t": user.tenant_id},
            )
        ).mappings().all()
    return {
        "folders": [
            {
                "id": str(r["id"]),
                "project_id": str(r["project_id"]),
                "parent_id": str(r["parent_id"]) if r["parent_id"] else None,
                "name": str(r["name"]),
                "created_at": r["created_at"].isoformat() if r["created_at"] else None,
            }
            for r in rows
        ]
    }


@router.post("/projects/{project_id}/folders", status_code=status.HTTP_201_CREATED)
async def create_project_folder(
    project_id: str, body: FolderCreateRequest, user: WsUserDep, sf: WsSfDep, fga: WsFgaDep
) -> dict[str, Any]:
    can_edit = await fga.check_relation(
        user_id=user.user_id, relation="editor", object_ref=f"project:{project_id}"
    )
    if not can_edit:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="仅编辑者或管理员可创建目录")
    parent_id = (body.parent_id or "").strip() or None
    folder_id = f"fld_{uuid.uuid4().hex[:16]}"
    async with tenant_transaction(sf, user.tenant_id) as session:
        proj = (
            await session.execute(
                text("SELECT id FROM public.projects WHERE id = :pid AND tenant_id = :t"),
                {"pid": project_id, "t": user.tenant_id},
            )
        ).first()
        if not proj:
            raise HTTPException(status_code=404, detail="知识库不存在")
        if parent_id:
            parent_row = (
                await session.execute(
                    text(
                        "SELECT id FROM public.folders "
                        "WHERE id = :fid AND project_id = :pid AND tenant_id = :t"
                    ),
                    {"fid": parent_id, "pid": project_id, "t": user.tenant_id},
                )
            ).first()
            if not parent_row:
                raise HTTPException(status_code=404, detail="父目录不存在或不属于当前知识库")
        await session.execute(
            text(
                "INSERT INTO public.folders (id, tenant_id, project_id, parent_id, name) "
                "VALUES (:id, :t, :pid, :parent, :name)"
            ),
            {"id": folder_id, "t": user.tenant_id, "pid": project_id, "parent": parent_id, "name": body.name},
        )
        session.add(
            AuditEvent(
                tenant_id=user.tenant_id,
                actor_id=f"user:{user.user_id}",
                action="folder:create",
                resource_type="folder",
                resource_id=folder_id,
                detail={"project_id": project_id, "parent_id": parent_id, "name": body.name},
            )
        )
    return {"id": folder_id, "project_id": project_id, "parent_id": parent_id, "name": body.name}


@router.patch("/folders/{folder_id}")
async def rename_folder(
    folder_id: str, body: FolderRenameRequest, user: WsUserDep, sf: WsSfDep, fga: WsFgaDep
) -> dict[str, Any]:
    async with tenant_transaction(sf, user.tenant_id) as session:
        folder = (
            await session.execute(
                text("SELECT id, project_id, name FROM public.folders WHERE id = :id AND tenant_id = :t"),
                {"id": folder_id, "t": user.tenant_id},
            )
        ).mappings().first()
        if not folder:
            raise HTTPException(status_code=404, detail="目录不存在")
        project_id = str(folder["project_id"])
    can_edit = await fga.check_relation(
        user_id=user.user_id, relation="editor", object_ref=f"project:{project_id}"
    )
    if not can_edit:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="仅编辑者或管理员可重命名目录")
    async with tenant_transaction(sf, user.tenant_id) as session:
        await session.execute(
            text("UPDATE public.folders SET name = :name WHERE id = :id AND tenant_id = :t"),
            {"id": folder_id, "t": user.tenant_id, "name": body.name},
        )
        session.add(
            AuditEvent(
                tenant_id=user.tenant_id,
                actor_id=f"user:{user.user_id}",
                action="folder:rename",
                resource_type="folder",
                resource_id=folder_id,
                detail={"from": str(folder["name"]), "to": body.name, "project_id": project_id},
            )
        )
    return {"id": folder_id, "project_id": project_id, "name": body.name}


@router.delete("/folders/{folder_id}")
async def delete_folder(
    folder_id: str, user: WsUserDep, sf: WsSfDep, fga: WsFgaDep
) -> dict[str, Any]:
    async with tenant_transaction(sf, user.tenant_id) as session:
        folder = (
            await session.execute(
                text("SELECT id, project_id, name FROM public.folders WHERE id = :id AND tenant_id = :t"),
                {"id": folder_id, "t": user.tenant_id},
            )
        ).mappings().first()
        if not folder:
            raise HTTPException(status_code=404, detail="目录不存在")
        project_id = str(folder["project_id"])
    can_edit = await fga.check_relation(
        user_id=user.user_id, relation="editor", object_ref=f"project:{project_id}"
    )
    if not can_edit:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="仅编辑者或管理员可删除目录")
    async with tenant_transaction(sf, user.tenant_id) as session:
        child_cnt = int(
            (
                await session.execute(
                    text("SELECT COUNT(*) FROM public.folders WHERE parent_id = :id AND tenant_id = :t"),
                    {"id": folder_id, "t": user.tenant_id},
                )
            ).scalar_one()
        )
        doc_cnt = int(
            (
                await session.execute(
                    text(
                        "SELECT COUNT(*) FROM public.documents "
                        "WHERE folder_id = :id AND tenant_id = :t AND status = 'active'"
                    ),
                    {"id": folder_id, "t": user.tenant_id},
                )
            ).scalar_one()
        )
        if child_cnt > 0 or doc_cnt > 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="目录非空，请先移走或删除子目录与文档",
            )
        # 复合外键 (tenant_id, project_id, folder_id) ON DELETE SET NULL 会连带清空 tenant_id，先解绑已逻辑删除文档
        await session.execute(
            text(
                "UPDATE public.document_chunks SET folder_id = NULL "
                "WHERE folder_id = :id AND tenant_id = :t"
            ),
            {"id": folder_id, "t": user.tenant_id},
        )
        await session.execute(
            text(
                "UPDATE public.documents SET folder_id = NULL "
                "WHERE folder_id = :id AND tenant_id = :t AND status <> 'active'"
            ),
            {"id": folder_id, "t": user.tenant_id},
        )
        await session.execute(
            text("DELETE FROM public.folders WHERE id = :id AND tenant_id = :t"),
            {"id": folder_id, "t": user.tenant_id},
        )
        session.add(
            AuditEvent(
                tenant_id=user.tenant_id,
                actor_id=f"user:{user.user_id}",
                action="folder:delete",
                resource_type="folder",
                resource_id=folder_id,
                detail={"name": str(folder["name"]), "project_id": project_id},
            )
        )
    return {"status": "deleted", "id": folder_id}


@router.put("/documents/{document_id}/move")
async def move_authorized_document(
    document_id: str,
    body: DocumentMoveRequest,
    user: WsUserDep,
    sf: WsSfDep,
    fga: WsFgaDep,
) -> dict[str, Any]:
    """跨知识库/目录移动文档：同时校验源文档与目标知识库的编辑权限，并同步 OpenFGA 关系。"""
    can_edit_src = await fga.check_relation(
        user_id=user.user_id, relation="editor", object_ref=f"document:{document_id}"
    )
    if not can_edit_src:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权移动该文档")
    can_edit_dst = await fga.check_relation(
        user_id=user.user_id, relation="editor", object_ref=f"project:{body.target_project_id}"
    )
    if not can_edit_dst:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权写入目标知识库")

    target_folder_id = (body.target_folder_id or "").strip() or None
    async with tenant_transaction(sf, user.tenant_id) as session:
        existing = (
            await session.execute(
                text(
                    "SELECT id, project_id, folder_id FROM public.documents "
                    "WHERE id = :id AND tenant_id = :t AND status = 'active' FOR UPDATE"
                ),
                {"id": document_id, "t": user.tenant_id},
            )
        ).mappings().first()
        if not existing:
            raise HTTPException(status_code=404, detail="文档不存在或已删除")
        dst_proj = (
            await session.execute(
                text("SELECT id FROM public.projects WHERE id = :pid AND tenant_id = :t"),
                {"pid": body.target_project_id, "t": user.tenant_id},
            )
        ).first()
        if not dst_proj:
            raise HTTPException(status_code=404, detail="目标知识库不存在")
        if target_folder_id:
            dst_fld = (
                await session.execute(
                    text(
                        "SELECT id FROM public.folders "
                        "WHERE id = :fid AND project_id = :pid AND tenant_id = :t"
                    ),
                    {"fid": target_folder_id, "pid": body.target_project_id, "t": user.tenant_id},
                )
            ).first()
            if not dst_fld:
                raise HTTPException(status_code=404, detail="目标目录不存在或不属于目标知识库")

        old_project_id = str(existing["project_id"])
        old_folder_id = str(existing["folder_id"]) if existing["folder_id"] else None
        if old_project_id == body.target_project_id and old_folder_id == target_folder_id:
            return {
                "status": "unchanged",
                "document_id": document_id,
                "project_id": old_project_id,
                "folder_id": old_folder_id,
            }
        await session.execute(
            text(
                "UPDATE public.documents "
                "SET project_id = :pid, folder_id = :fid, updated_at = NOW() "
                "WHERE id = :id AND tenant_id = :t"
            ),
            {
                "id": document_id,
                "t": user.tenant_id,
                "pid": body.target_project_id,
                "fid": target_folder_id,
            },
        )
        # 同步更新切片表的冗余容器列，避免跨库移动后检索粗筛失真
        await session.execute(
            text(
                "UPDATE public.document_chunks "
                "SET project_id = :pid, folder_id = :fid "
                "WHERE document_id = :id AND tenant_id = :t"
            ),
            {
                "id": document_id,
                "t": user.tenant_id,
                "pid": body.target_project_id,
                "fid": target_folder_id,
            },
        )
        # 先完成 DB 写入再同步 OpenFGA；若 OpenFGA 失败抛 503，外层事务自动回滚 DB
        try:
            await fga.replace_document_tuples(
                document_id=document_id,
                old_project_id=old_project_id,
                old_folder_id=old_folder_id,
                new_project_id=body.target_project_id,
                new_folder_id=target_folder_id,
            )
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=503, detail="授权关系同步失败，已回滚移动操作，请稍后重试") from exc
        session.add(
            AuditEvent(
                tenant_id=user.tenant_id,
                actor_id=f"user:{user.user_id}",
                action="document:move",
                resource_type="document",
                resource_id=document_id,
                detail={
                    "from_project_id": old_project_id,
                    "from_folder_id": old_folder_id,
                    "to_project_id": body.target_project_id,
                    "to_folder_id": target_folder_id,
                },
            )
        )
    return {
        "status": "moved",
        "document_id": document_id,
        "project_id": body.target_project_id,
        "folder_id": target_folder_id,
    }


@router.post("/ingest", status_code=status.HTTP_201_CREATED)
async def workspace_ingest(
    body: WorkspaceIngestRequest,
    user: WsUserDep,
    repo: WsRepoDep,
    fga: WsFgaDep,
) -> dict[str, Any]:
    can_edit = await fga.check_relation(
        user_id=user.user_id, relation="editor", object_ref=f"project:{body.project_id}"
    )
    if not can_edit:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only project editor or admin can write")

    title = _resolve_ingest_title(body.title, body.content)
    ext_id = (body.external_id or "").strip() or f"WEB-{uuid.uuid4().hex[:8]}"
    dec = process_ingestion_record(
        tenant_id=user.tenant_id,
        document_id=f"tmp_{ext_id}",
        document_version=1,
        title=title,
        content=body.content,
        ingest_mode=body.ingest_mode,
        provenance={"source_url": body.source_url or f"https://kb.local/items/{ext_id}", "author": user.user_id},
        metadata={"status": body.ticket_status, "product": "Web工作台手工沉淀"},
    )
    res = await repo.upsert_and_index(
        tenant_id=user.tenant_id,
        credential_id=f"user:{user.user_id}",
        project_id=body.project_id,
        folder_id=None,
        source_system="web_workspace",
        external_id=ext_id,
        source_updated_at=datetime.now(UTC),
        title=title,
        ingest_mode=dec.resolved_mode,
        authority_tier="reference",
        provenance={"source_url": body.source_url or f"https://kb.local/items/{ext_id}", "author": user.user_id},
        metadata=dec.redacted_metadata,
        prepared_status=dec.status,
        prepared_chunks=[(c.chunk_id, c.heading_path, c.content) for c in dec.chunks],
    )
    if dec.status == "indexed":
        await fga.write_document_tuples(
            document_id=res["document_id"], project_id=body.project_id, folder_id=None
        )
    return {
        **res,
        "title": title,
        "resolved_mode": dec.resolved_mode,
        "reason": dec.reason,
    }


_MAX_UPLOAD_BYTES = 10 * 1024 * 1024


@router.post("/ingest-file", status_code=status.HTTP_201_CREATED)
async def workspace_ingest_file(
    user: WsUserDep,
    repo: WsRepoDep,
    sf: WsSfDep,
    fga: WsFgaDep,
    project_id: Annotated[str, Form(min_length=1, max_length=64)],
    file: Annotated[UploadFile, File()],
    ingest_mode: Annotated[Literal["raw", "distill", "auto"], Form()] = "auto",
) -> dict[str, Any]:
    """支持上传 .md/.txt/.pdf/.docx/.html/.csv/.json 文件解析并走统一授权入库管线。"""
    can_edit = await fga.check_relation(
        user_id=user.user_id, relation="editor", object_ref=f"project:{project_id}"
    )
    if not can_edit:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only project editor or admin can upload")

    filename = Path(file.filename or "untitled.txt").name
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_EXTS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"不支持的文件类型：{suffix or 'unknown'}",
        )

    raw_bytes = await file.read(_MAX_UPLOAD_BYTES + 1)
    if not raw_bytes or len(raw_bytes) > _MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="文件不能为空且大小不能超过 10 MB",
        )

    mineru_url = ""
    mineru_token = ""
    if suffix in IMAGE_EXTS or suffix == ".pdf":
        ocr_cfg = (
            await load_tenant_model_configs(tenant_id=user.tenant_id, session_factory=sf)
        )["ocr"]
        if ocr_cfg.enabled:
            mineru_url = ocr_cfg.base_url
            mineru_token = ocr_cfg.api_key

    try:
        parsed = await asyncio.to_thread(
            parse_document_bytes,
            filename,
            raw_bytes,
            mineru_endpoint=mineru_url,
            mineru_token=mineru_token,
        )
    except ScannedDocumentError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except UnsupportedFileError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    extracted = parsed.text
    if not extracted:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="未从文件中提取到可用正文")

    title = Path(filename).stem[:200] or filename
    ext_id = f"FILE-{uuid.uuid4().hex[:8]}"
    metadata: dict[str, Any] = {
        "status": "done",
        "product": "文件上传解析",
        "filename": filename,
        "parser": parsed.parser_name,
    }
    if parsed.page_count is not None:
        metadata["page_count"] = parsed.page_count
    if parsed.scanned_pages:
        metadata["scanned_pages"] = parsed.scanned_pages

    dec = process_ingestion_record(
        tenant_id=user.tenant_id,
        document_id=f"tmp_{ext_id}",
        document_version=1,
        title=title,
        content=extracted,
        ingest_mode=ingest_mode,
        provenance={"source_url": f"https://kb.local/files/{ext_id}/{filename}", "author": user.user_id},
        metadata=metadata,
    )
    res = await repo.upsert_and_index(
        tenant_id=user.tenant_id,
        credential_id=f"user:{user.user_id}",
        project_id=project_id,
        folder_id=None,
        source_system="file_upload",
        external_id=ext_id,
        source_updated_at=datetime.now(UTC),
        title=title,
        ingest_mode=dec.resolved_mode,
        authority_tier="reference",
        provenance={"source_url": f"https://kb.local/files/{ext_id}/{filename}", "author": user.user_id},
        metadata=dec.redacted_metadata,
        prepared_status=dec.status,
        prepared_chunks=[(c.chunk_id, c.heading_path, c.content) for c in dec.chunks],
    )
    if dec.status == "indexed":
        await fga.write_document_tuples(
            document_id=res["document_id"], project_id=project_id, folder_id=None
        )
    return {
        **res,
        "filename": filename,
        "resolved_mode": dec.resolved_mode,
        "reason": dec.reason,
        "parser": parsed.parser_name,
        "page_count": parsed.page_count,
        "warnings": parsed.warnings,
    }


@router.get("/documents")
async def list_authorized_documents(
    user: WsUserDep,
    sf: WsSfDep,
    fga: WsFgaDep,
    q: str = "",
    project_id: str | None = None,
    folder_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """列出当前用户有权访问的知识文档（支持按 project_id / folder_id 筛选与分页）。"""
    visible = await fga.list_visible_containers(user.user_id)
    proj_ids = sorted(visible.project_ids)
    folder_ids = sorted(visible.folder_ids)
    if project_id:
        if project_id not in visible.project_ids:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="No permission to view this project")
        proj_ids = [project_id]
        folder_ids = []
    if not proj_ids and not folder_ids:
        return {"documents": [], "total": 0}

    capped = max(1, min(limit, 100))
    safe_offset = max(0, offset)
    clean_folder_id = (folder_id or "").strip()
    params = {
        "project_ids": proj_ids,
        "folder_ids": folder_ids,
        "folder_id": clean_folder_id,
        "q": q.strip(),
        "lim": capped,
        "off": safe_offset,
    }
    folder_clause = ""
    if clean_folder_id == "__root__":
        folder_clause = "AND d.folder_id IS NULL"
    elif clean_folder_id:
        folder_clause = "AND d.folder_id = :folder_id"
    where_sql = f"""
        WHERE d.status = 'active'
          AND NOT EXISTS (
                SELECT 1 FROM public.knowledge_reviews kr
                WHERE kr.tenant_id = d.tenant_id
                  AND kr.document_id = d.id
                  AND kr.status IN ('pending', 'rejected')
                  AND kr.candidate_generation = d.current_version
          )
          AND (
                (cardinality(CAST(:project_ids AS text[])) > 0 AND d.project_id = ANY(CAST(:project_ids AS text[])))
             OR (cardinality(CAST(:folder_ids AS text[])) > 0 AND d.folder_id = ANY(CAST(:folder_ids AS text[])))
          )
          {folder_clause}
          AND (:q = '' OR d.title ILIKE ('%' || :q || '%'))
    """
    async with tenant_transaction(sf, user.tenant_id) as session:
        total = int(
            (
                await session.execute(
                    text(f"SELECT COUNT(*) FROM public.documents d {where_sql}"),
                    params,
                )
            ).scalar_one()
        )
        rows = (
            await session.execute(
                text(
                    f"""
                    SELECT
                        d.id,
                        d.title,
                        d.project_id,
                        d.folder_id,
                        d.status,
                        d.authority_tier,
                        d.current_version,
                        COALESCE(ds.source_system, 'unknown') AS source_system,
                        COALESCE(ds.external_id, '') AS external_id,
                        COALESCE(ds.ingest_mode, 'raw') AS ingest_mode,
                        COALESCE(ds.provenance->>'source_url', '') AS source_url,
                        d.updated_at
                    FROM public.documents d
                    LEFT JOIN public.document_state ds
                      ON ds.tenant_id = d.tenant_id AND ds.document_id = d.id
                    {where_sql}
                    ORDER BY d.updated_at DESC
                    LIMIT :lim OFFSET :off
                    """
                ),
                params,
            )
        ).mappings().all()
        return {
            "total": total,
            "offset": safe_offset,
            "limit": capped,
            "documents": [
                {
                    **dict(r),
                    "updated_at": r["updated_at"].isoformat() if r["updated_at"] else None,
                }
                for r in rows
            ],
        }


@router.get("/ingest-jobs")
async def list_ingest_jobs(
    user: WsUserDep,
    sf: WsSfDep,
    fga: WsFgaDep,
    status_filter: str = "",
    limit: int = 20,
    offset: int = 0,
) -> dict[str, Any]:
    """分页查询当前租户的入库同步任务记录（仅空间管理员可见）。"""
    await _require_workspace_admin(user, fga)
    capped = max(1, min(limit, 100))
    safe_offset = max(0, offset)
    st = status_filter.strip()
    async with tenant_transaction(sf, user.tenant_id) as session:
        counts_rows = (
            await session.execute(
                text("SELECT status, COUNT(*) AS cnt FROM public.ingest_jobs GROUP BY status")
            )
        ).mappings().all()
        counts = {str(r["status"]): int(r["cnt"]) for r in counts_rows}
        total = int(
            (
                await session.execute(
                    text(
                        "SELECT COUNT(*) FROM public.ingest_jobs "
                        "WHERE (:st = '' OR status = :st)"
                    ),
                    {"st": st},
                )
            ).scalar_one()
        )
        rows = (
            await session.execute(
                text(
                    "SELECT j.id, j.source_system, j.external_id, j.generation, j.status, "
                    "       j.error_message, j.created_at, j.updated_at, "
                    "       d.id AS document_id, d.title AS document_title, "
                    "       p.id AS project_id, p.name AS project_name "
                    "FROM public.ingest_jobs j "
                    "LEFT JOIN public.document_state ds "
                    "  ON ds.tenant_id = j.tenant_id "
                    " AND ds.source_system = j.source_system "
                    " AND ds.external_id = j.external_id "
                    "LEFT JOIN public.documents d "
                    "  ON d.tenant_id = ds.tenant_id AND d.id = ds.document_id "
                    "LEFT JOIN public.projects p "
                    "  ON p.tenant_id = d.tenant_id AND p.id = d.project_id "
                    "WHERE (:st = '' OR j.status = :st) "
                    "ORDER BY j.created_at DESC LIMIT :lim OFFSET :off"
                ),
                {"st": st, "lim": capped, "off": safe_offset},
            )
        ).mappings().all()
    return {
        "total": total,
        "offset": safe_offset,
        "limit": capped,
        "counts": counts,
        "items": [
            {
                "id": str(r["id"]),
                "source_system": str(r["source_system"]),
                "external_id": str(r["external_id"]),
                "generation": int(r["generation"]),
                "status": str(r["status"]),
                "error_message": str(r["error_message"]) if r["error_message"] else None,
                "document_id": str(r["document_id"]) if r["document_id"] else None,
                "document_title": str(r["document_title"]) if r["document_title"] else None,
                "project_id": str(r["project_id"]) if r["project_id"] else None,
                "project_name": str(r["project_name"]) if r["project_name"] else None,
                "created_at": r["created_at"].isoformat() if r["created_at"] else None,
                "updated_at": r["updated_at"].isoformat() if r["updated_at"] else None,
            }
            for r in rows
        ],
    }


@router.get("/documents/{document_id}")
async def get_authorized_document(
    document_id: str,
    user: WsUserDep,
    sf: WsSfDep,
    fga: WsFgaDep,
    chunk_id: str | None = None,
) -> dict[str, Any]:
    """读取已授权文档当前正文，可附带当前版本的引用片段。"""
    allowed = await fga.batch_check_documents(user.user_id, [document_id])
    if document_id not in allowed:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="No permission to view this document")

    async with tenant_transaction(sf, user.tenant_id) as session:
        doc = (
            await session.execute(
                text(
                    """
                    SELECT d.id, d.title, d.project_id, d.authority_tier, d.current_version,
                           d.abstract_l0, d.overview_l1,
                           COALESCE(ds.external_id, '') AS external_id,
                           COALESCE(ds.ingest_mode, 'raw') AS ingest_mode
                    FROM public.documents d
                    LEFT JOIN public.document_state ds
                      ON ds.tenant_id = d.tenant_id AND ds.document_id = d.id
                    WHERE d.id = :id AND d.status = 'active'
                    """
                ),
                {"id": document_id},
            )
        ).mappings().first()
        if not doc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
        blocked_review = (
            await session.execute(
                text(
                    "SELECT 1 FROM public.knowledge_reviews "
                    "WHERE tenant_id = :t AND document_id = :id "
                    "  AND status IN ('pending', 'rejected') "
                    "  AND candidate_generation = :ver "
                    "LIMIT 1"
                ),
                {"t": user.tenant_id, "id": document_id, "ver": int(doc["current_version"])},
            )
        ).first()
    if blocked_review is not None:
        # 待审/驳回候选版本仅允许文档编辑者预览，普通只读者与 RAG/MCP 保持一致不可见
        can_edit = await fga.check_relation(
            user_id=user.user_id, relation="editor", object_ref=f"document:{document_id}"
        )
        if not can_edit:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    async with tenant_transaction(sf, user.tenant_id) as session:
        chunks = (
            await session.execute(
                text(
                    "SELECT id, heading_path, content FROM public.document_chunks "
                    "WHERE document_id = :id AND document_version = :version AND status = 'active' "
                    "ORDER BY ordinal ASC, created_at ASC, id ASC"
                ),
                {"id": document_id, "version": doc["current_version"]},
            )
        ).mappings().all()
        result = {**dict(doc), "content": "\n\n".join(chunk["content"] for chunk in chunks)}
        if chunk_id:
            # 只在已授权文档的当前版本中定位，旧版或外部切片不会被单独读取。
            match = next((chunk for chunk in chunks if chunk["id"] == chunk_id), None)
            result["focused_chunk"] = dict(match) if match else None
        return result


@router.get("/documents/{document_id}/versions")
async def list_document_versions(
    document_id: str,
    user: WsUserDep,
    sf: WsSfDep,
    fga: WsFgaDep,
) -> dict[str, Any]:
    """返回指定已授权文档的版本历史摘要（仅允许 viewer 查看）。"""
    can_view = await fga.check_relation(
        user_id=user.user_id, relation="viewer", object_ref=f"document:{document_id}"
    )
    if not can_view:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权查看该文档版本")
    async with tenant_transaction(sf, user.tenant_id) as session:
        rows = (
            await session.execute(
                text(
                    "SELECT document_version, status, COUNT(*) AS chunk_count, MIN(created_at) AS created_at "
                    "FROM public.document_chunks "
                    "WHERE document_id = :id AND tenant_id = :t "
                    "GROUP BY document_version, status "
                    "ORDER BY document_version DESC"
                ),
                {"id": document_id, "t": user.tenant_id},
            )
        ).mappings().all()
    return {
        "document_id": document_id,
        "versions": [
            {
                "version": int(r["document_version"]),
                "status": str(r["status"]),
                "chunk_count": int(r["chunk_count"]),
                "created_at": r["created_at"].isoformat() if r["created_at"] else None,
            }
            for r in rows
        ],
    }


@router.patch("/documents/{document_id}")
async def update_authorized_document(
    document_id: str,
    body: DocumentUpdateRequest,
    user: WsUserDep,
    sf: WsSfDep,
    repo: WsRepoDep,
    fga: WsFgaDep,
) -> dict[str, Any]:
    """在线编辑已授权文档：递增版本号、重建保序知识片段与语义向量并写审计日志。"""
    can_edit = await fga.check_relation(
        user_id=user.user_id, relation="editor", object_ref=f"document:{document_id}"
    )
    if not can_edit:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Only editor or admin can edit this document"
        )

    async with tenant_transaction(sf, user.tenant_id) as session:
        existing = (
            await session.execute(
                text(
                    """
                    SELECT d.id, d.project_id, d.folder_id, d.authority_tier, d.current_version,
                           ds.source_system, ds.external_id, ds.provenance, ds.metadata
                    FROM public.documents d
                    JOIN public.document_state ds
                      ON ds.tenant_id = d.tenant_id AND ds.document_id = d.id
                    WHERE d.id = :id AND d.status = 'active'
                    """
                ),
                {"id": document_id},
            )
        ).mappings().first()
        if not existing:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
        if body.expected_version is not None and int(existing["current_version"]) != body.expected_version:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"文档已被他人更新为 v{existing['current_version']}，请刷新核对后再保存。",
            )

    current_tier = str(existing["authority_tier"])
    next_tier = body.authority_tier or current_tier
    tier_rank = {"reference": 0, "curated": 1, "official": 2}
    if tier_rank.get(next_tier, 0) > tier_rank.get(current_tier, 0):
        # 禁止普通编辑者绕过审核直接升格权威层级（需租户管理员或审核批准流程）
        is_tenant_admin = await fga.check_relation(
            user_id=user.user_id, relation="admin", object_ref=f"tenant:{user.tenant_id}"
        )
        if not is_tenant_admin:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="普通编辑者不能直接升格权威层级，请通过审核批准流程或联系空间管理员。",
            )

    next_ver = int(existing["current_version"]) + 1
    dec = process_ingestion_record(
        tenant_id=user.tenant_id,
        document_id=document_id,
        document_version=next_ver,
        title=body.title,
        content=body.content,
        ingest_mode="raw",
        provenance=dict(existing["provenance"] or {}),
        metadata=dict(existing["metadata"] or {}),
    )
    try:
        res = await repo.upsert_and_index(
            tenant_id=user.tenant_id,
            credential_id=f"user:{user.user_id}",
            project_id=str(existing["project_id"]),
            folder_id=existing["folder_id"],
            source_system=str(existing["source_system"]),
            external_id=str(existing["external_id"]),
            source_updated_at=datetime.now(UTC),
            title=body.title,
            ingest_mode="raw",
            authority_tier=next_tier,
            provenance=dict(existing["provenance"] or {}),
            metadata=dec.redacted_metadata,
            prepared_status=dec.status,
            prepared_chunks=[(c.chunk_id, c.heading_path, c.content) for c in dec.chunks],
            preserve_source_clock=True,
            expected_version=body.expected_version,
        )
    except FileExistsError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="文档已被他人更新，请刷新核对后再保存。",
        ) from exc
    return {**res, "title": body.title, "authority_tier": next_tier}


@router.post("/documents/{document_id}/versions/{version}/restore")
async def restore_document_version(
    document_id: str,
    version: int,
    user: WsUserDep,
    sf: WsSfDep,
    repo: WsRepoDep,
    fga: WsFgaDep,
) -> dict[str, Any]:
    """将历史版本正文恢复为新的生效版本（保留全部版本审计历史，不删除旧记录）。"""
    can_edit = await fga.check_relation(
        user_id=user.user_id, relation="editor", object_ref=f"document:{document_id}"
    )
    if not can_edit:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Only editor or admin can restore this document"
        )
    async with tenant_transaction(sf, user.tenant_id) as session:
        existing = (
            await session.execute(
                text(
                    """
                    SELECT d.id, d.title, d.project_id, d.folder_id, d.authority_tier, d.current_version,
                           ds.source_system, ds.external_id, ds.provenance, ds.metadata
                    FROM public.documents d
                    JOIN public.document_state ds
                      ON ds.tenant_id = d.tenant_id AND ds.document_id = d.id
                    WHERE d.id = :id AND d.status = 'active'
                    """
                ),
                {"id": document_id},
            )
        ).mappings().first()
        if not existing:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
        chunks = (
            await session.execute(
                text(
                    "SELECT content FROM public.document_chunks "
                    "WHERE document_id = :id AND tenant_id = :t AND document_version = :ver "
                    "ORDER BY ordinal ASC, created_at ASC, id ASC"
                ),
                {"id": document_id, "t": user.tenant_id, "ver": version},
            )
        ).all()
        if not chunks:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="指定历史版本不存在或无内容")
    restored_content = "\n\n".join(str(r[0]) for r in chunks if r[0]).strip()
    next_ver = int(existing["current_version"]) + 1
    dec = process_ingestion_record(
        tenant_id=user.tenant_id,
        document_id=document_id,
        document_version=next_ver,
        title=str(existing["title"]),
        content=restored_content,
        ingest_mode="raw",
        provenance=dict(existing["provenance"] or {}),
        metadata={**dict(existing["metadata"] or {}), "restored_from_version": version},
    )
    res = await repo.upsert_and_index(
        tenant_id=user.tenant_id,
        credential_id=f"user:{user.user_id}",
        project_id=str(existing["project_id"]),
        folder_id=existing["folder_id"],
        source_system=str(existing["source_system"]),
        external_id=str(existing["external_id"]),
        source_updated_at=datetime.now(UTC),
        title=str(existing["title"]),
        ingest_mode="raw",
        authority_tier=str(existing["authority_tier"]),
        provenance=dict(existing["provenance"] or {}),
        metadata=dec.redacted_metadata,
        prepared_status=dec.status,
        prepared_chunks=[(c.chunk_id, c.heading_path, c.content) for c in dec.chunks],
        preserve_source_clock=True,
    )
    return {**res, "restored_from": version}


@router.delete("/documents/{document_id}")
async def delete_authorized_document(
    document_id: str,
    user: WsUserDep,
    sf: WsSfDep,
    fga: WsFgaDep,
) -> dict[str, Any]:
    """墓碑删除已授权文档：即时在 PG17 阻断检索并写审计日志。"""
    can_delete = await fga.check_relation(
        user_id=user.user_id, relation="editor", object_ref=f"document:{document_id}"
    )
    if not can_delete:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only editor or admin can delete this document")

    async with tenant_transaction(sf, user.tenant_id) as session:
        await session.execute(
            text("UPDATE public.documents SET status = 'deleted' WHERE id = :id"),
            {"id": document_id},
        )
        await session.execute(
            text("UPDATE public.document_chunks SET status = 'deleted' WHERE document_id = :id"),
            {"id": document_id},
        )
        await session.execute(
            text("UPDATE public.document_state SET status = 'deleted' WHERE document_id = :id"),
            {"id": document_id},
        )
        await session.execute(
            text(
                "INSERT INTO audit.audit_events (tenant_id, actor_id, action, resource_type, resource_id, detail) "
                "VALUES (:t, :a, 'workspace:delete', 'document', :id, '{}'::jsonb)"
            ),
            {"t": user.tenant_id, "a": f"user:{user.user_id}", "id": document_id},
        )
    return {"status": "deleted", "document_id": document_id}


def _safe_slug(raw: str, fallback: str = "kb") -> str:
    """将知识库或文档标识消毒为安全的 ASCII 文件/Skill 名称片段，防止 Zip Slip 与非法 YAML。"""
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "-", raw.strip().lower()).strip("-_")
    return (cleaned[:48] or fallback)


def _build_skill_bundle_zip(
    *,
    project_id: str,
    project_name: str,
    authority_tier: str,
    documents: list[dict[str, Any]],
) -> tuple[str, bytes]:
    """按 agentskills.io 规范打包只读知识胶囊 zip（不含 allowed-tools，且对全部标题与正文执行二次本地脱敏）。"""
    safe_proj = _safe_slug(project_id, "kb")
    skill_name = f"kb-{safe_proj}"
    safe_proj_name = redact_text_local(project_name).replace("\n", " ").strip()
    exported_at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    index_lines: list[str] = []
    ref_files: list[tuple[str, str]] = []
    used_paths: set[str] = set()
    for doc in documents:
        base_slug = _safe_slug(str(doc["id"]), "doc")
        rel_path = f"references/{base_slug}.md"
        suffix = 2
        while rel_path in used_paths:
            rel_path = f"references/{base_slug}-{suffix}.md"
            suffix += 1
        used_paths.add(rel_path)
        safe_title = redact_text_local(str(doc["title"])).replace("\n", " ").strip() or base_slug
        safe_body = redact_text_local(str(doc["content"])).strip()
        tier = str(doc.get("authority_tier") or "reference")
        ver = int(doc.get("current_version") or 1)
        index_lines.append(f"- [{safe_title}](./{rel_path})（`{tier}` · `v{ver}`）")
        ref_md = (
            f"# {safe_title}\n\n"
            f"- 文档 ID：`{doc['id']}`\n"
            f"- 权威等级：`{tier}`\n"
            f"- 版本：`v{ver}`\n\n"
            f"{safe_body}\n"
        )
        ref_files.append((rel_path, ref_md))

    skill_md = (
        "---\n"
        f"name: {json.dumps(skill_name, ensure_ascii=False)}\n"
        f"description: {json.dumps(f'已审核脱敏知识胶囊（{safe_proj_name}，共 {len(documents)} 篇文档，authority={authority_tier}）。', ensure_ascii=False)}\n"
        "metadata:\n"
        f"  project_id: {json.dumps(project_id, ensure_ascii=False)}\n"
        f"  authority_tier: {json.dumps(authority_tier, ensure_ascii=False)}\n"
        f"  exported_at: {json.dumps(exported_at, ensure_ascii=False)}\n"
        f"  doc_count: {len(documents)}\n"
        "---\n\n"
        f"# {safe_proj_name}（知识胶囊）\n\n"
        "本 Skill 由 AI知识库导出，仅包含当前导出时刻**已发布、未被替代且经二次本地脱敏**的参考资料。\n"
        "回答问题时请严格基于 `references/` 内证据作答，并注明文档 ID 与版本号；如无直接依据请明确说明。\n\n"
        "## 收录文档索引\n\n"
        + "\n".join(index_lines)
        + "\n"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("SKILL.md", skill_md.encode("utf-8"))
        for rel_path, content in ref_files:
            zf.writestr(rel_path, content.encode("utf-8"))
    return f"{skill_name}.zip", buf.getvalue()


@router.get("/projects/{project_id}/export-skill")
async def export_project_skill_bundle(
    project_id: str,
    user: WsUserDep,
    sf: WsSfDep,
    fga: WsFgaDep,
    authority_tier: Literal["all", "curated", "official", "reference"] = Query(default="all"),
) -> Response:
    """将知识库中当前用户有权访问的已发布脱敏文档打包导出为标准 SKILL.md zip 知识胶囊。"""
    can_view = await fga.check_relation(
        user_id=user.user_id, relation="viewer", object_ref=f"project:{project_id}"
    )
    if not can_view:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权导出该知识库")

    tier_clause = ""
    params: dict[str, Any] = {"t": user.tenant_id, "pid": project_id}
    if authority_tier == "curated":
        tier_clause = "AND d.authority_tier IN ('curated', 'official')"
    elif authority_tier in ("official", "reference"):
        tier_clause = "AND d.authority_tier = :tier"
        params["tier"] = authority_tier

    async with tenant_transaction(sf, user.tenant_id) as session:
        proj = (
            await session.execute(
                text("SELECT id, name FROM public.projects WHERE tenant_id = :t AND id = :pid"),
                {"t": user.tenant_id, "pid": project_id},
            )
        ).mappings().first()
        if not proj:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="知识库不存在")

        candidates = (
            await session.execute(
                text(
                    f"""
                    SELECT d.id, d.title, d.authority_tier, d.current_version
                    FROM public.documents d
                    WHERE d.tenant_id = :t
                      AND d.project_id = :pid
                      AND d.status = 'active'
                      AND d.superseded_by IS NULL
                      AND NOT EXISTS (
                            SELECT 1 FROM public.knowledge_reviews kr
                            WHERE kr.tenant_id = d.tenant_id
                              AND kr.document_id = d.id
                              AND kr.status IN ('pending', 'rejected')
                              AND kr.candidate_generation = d.current_version
                      )
                      {tier_clause}
                    ORDER BY
                        CASE d.authority_tier
                            WHEN 'official' THEN 0
                            WHEN 'curated' THEN 1
                            ELSE 2
                        END,
                        d.updated_at DESC
                    LIMIT 100
                    """
                ),
                params,
            )
        ).mappings().all()

    allowed_ids = await fga.batch_check_documents(
        user_id=user.user_id,
        document_ids=[str(r["id"]) for r in candidates],
    )
    allowed_docs = [r for r in candidates if str(r["id"]) in allowed_ids]
    if not allowed_docs:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="当前筛选条件下无可导出的已发布授权文档",
        )

    doc_ids = [str(r["id"]) for r in allowed_docs]
    async with tenant_transaction(sf, user.tenant_id) as session:
        chunk_rows = (
            await session.execute(
                text(
                    """
                    SELECT c.document_id, c.document_version, c.ordinal, c.content
                    FROM public.document_chunks c
                    WHERE c.tenant_id = :t
                      AND c.status = 'active'
                      AND c.document_id = ANY(CAST(:doc_ids AS text[]))
                    ORDER BY c.document_id, c.ordinal ASC
                    """
                ),
                {"t": user.tenant_id, "doc_ids": doc_ids},
            )
        ).mappings().all()

        await session.execute(
            text(
                "INSERT INTO audit.audit_events (tenant_id, actor_id, action, resource_type, resource_id, detail) "
                "VALUES (:t, :a, 'workspace:export_skill', 'project', :pid, CAST(:detail AS jsonb))"
            ),
            {
                "t": user.tenant_id,
                "a": f"user:{user.user_id}",
                "pid": project_id,
                "detail": json.dumps(
                    {"doc_count": len(allowed_docs), "authority_tier": authority_tier},
                    ensure_ascii=False,
                ),
            },
        )

    chunks_by_doc: dict[tuple[str, int], list[str]] = {}
    for ch in chunk_rows:
        key = (str(ch["document_id"]), int(ch["document_version"]))
        chunks_by_doc.setdefault(key, []).append(str(ch["content"]))

    bundle_docs = [
        {
            "id": str(r["id"]),
            "title": str(r["title"]),
            "authority_tier": str(r["authority_tier"]),
            "current_version": int(r["current_version"]),
            "content": "\n\n".join(chunks_by_doc.get((str(r["id"]), int(r["current_version"])), [])),
        }
        for r in allowed_docs
    ]
    filename, zip_bytes = _build_skill_bundle_zip(
        project_id=project_id,
        project_name=str(proj["name"]),
        authority_tier=authority_tier,
        documents=bundle_docs,
    )
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
