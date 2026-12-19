"""已登录用户交互式入库与可见项目查询接口（复用同一套脱敏/门禁/PG17/OpenFGA 管线）。"""

import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel, ConfigDict, Field
from shared_py.db.rls import tenant_transaction
from shared_py.ingestion.distill import process_ingestion_record
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from api.auth.jwt import VerifiedUser
from api.authz.openfga_client import OpenFGAAuthzClient
from api.domains.ingest.pg_repository import PgKnowledgeRepository

router = APIRouter(prefix="/api/v1/workspace", tags=["workspace"])


class WorkspaceIngestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=500)
    content: str = Field(min_length=1)
    ingest_mode: Literal["raw", "distill", "auto"] = "distill"
    ticket_status: str = Field(default="done", max_length=32)
    source_url: str = Field(default="", max_length=500)
    external_id: str | None = Field(default=None, max_length=128)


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
                    "SELECT id, name, is_public FROM public.projects "
                    "WHERE tenant_id = :tenant_id AND id = ANY(CAST(:ids AS text[])) "
                    "ORDER BY created_at DESC, id ASC"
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

    ext_id = (body.external_id or "").strip() or f"WEB-{uuid.uuid4().hex[:8]}"
    dec = process_ingestion_record(
        tenant_id=user.tenant_id,
        document_id=f"tmp_{ext_id}",
        document_version=1,
        title=body.title,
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
        title=body.title,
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
        "resolved_mode": dec.resolved_mode,
        "reason": dec.reason,
    }


_ALLOWED_EXTS = {".md", ".markdown", ".txt", ".csv", ".json", ".html", ".pdf", ".docx"}
_MAX_UPLOAD_BYTES = 10 * 1024 * 1024


def _extract_uploaded_text(filename: str, raw_bytes: bytes) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix in {".md", ".markdown", ".txt", ".csv", ".json", ".html"}:
        return raw_bytes.decode("utf-8", errors="ignore").strip()
    try:
        from markitdown import MarkItDown
    except ImportError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="PDF/DOCX 解析组件未安装，请上传 Markdown/TXT 或在 Worker 环境启用 markitdown",
        ) from exc
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=True) as tmp:
        tmp.write(raw_bytes)
        tmp.flush()
        converted = MarkItDown().convert(tmp.name)
        return (converted.text_content or "").strip()


@router.post("/ingest-file", status_code=status.HTTP_201_CREATED)
async def workspace_ingest_file(
    user: WsUserDep,
    repo: WsRepoDep,
    fga: WsFgaDep,
    project_id: Annotated[str, Form(min_length=1, max_length=64)],
    file: Annotated[UploadFile, File()],
    ingest_mode: Annotated[Literal["raw", "distill", "auto"], Form()] = "raw",
) -> dict[str, Any]:
    """支持上传 .md/.txt/.pdf/.docx/.html/.csv 文件解析并走统一授权入库管线。"""
    can_edit = await fga.check_relation(
        user_id=user.user_id, relation="editor", object_ref=f"project:{project_id}"
    )
    if not can_edit:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only project editor or admin can upload")

    filename = Path(file.filename or "untitled.txt").name
    suffix = Path(filename).suffix.lower()
    if suffix not in _ALLOWED_EXTS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file type: {suffix or 'unknown'}",
        )

    raw_bytes = await file.read(_MAX_UPLOAD_BYTES + 1)
    if not raw_bytes or len(raw_bytes) > _MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="File must be non-empty and <= 10MB",
        )

    extracted = _extract_uploaded_text(filename, raw_bytes)
    if not extracted:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Extracted text is empty")

    title = Path(filename).stem[:200] or filename
    ext_id = f"FILE-{uuid.uuid4().hex[:8]}"
    dec = process_ingestion_record(
        tenant_id=user.tenant_id,
        document_id=f"tmp_{ext_id}",
        document_version=1,
        title=title,
        content=extracted,
        ingest_mode=ingest_mode,
        provenance={"source_url": f"https://kb.local/files/{ext_id}/{filename}", "author": user.user_id},
        metadata={"status": "done", "product": "文件上传解析", "filename": filename},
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
    }


@router.get("/documents")
async def list_authorized_documents(
    user: WsUserDep,
    sf: WsSfDep,
    fga: WsFgaDep,
    q: str = "",
    limit: int = 50,
) -> dict[str, Any]:
    """列出当前用户有权访问的知识文档（OpenFGA 容器粗筛 + PG17 RLS）。"""
    visible = await fga.list_visible_containers(user.user_id)
    proj_ids = sorted(visible.project_ids)
    folder_ids = sorted(visible.folder_ids)
    if not proj_ids and not folder_ids:
        return {"documents": []}

    capped = max(1, min(limit, 100))
    async with tenant_transaction(sf, user.tenant_id) as session:
        rows = (
            await session.execute(
                text(
                    """
                    SELECT
                        d.id,
                        d.title,
                        d.project_id,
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
                    WHERE d.status = 'active'
                      AND (
                            (cardinality(CAST(:project_ids AS text[])) > 0 AND d.project_id = ANY(CAST(:project_ids AS text[])))
                         OR (cardinality(CAST(:folder_ids AS text[])) > 0 AND d.folder_id = ANY(CAST(:folder_ids AS text[])))
                      )
                      AND (:q = '' OR d.title ILIKE ('%' || :q || '%'))
                    ORDER BY d.updated_at DESC
                    LIMIT :lim
                    """
                ),
                {"project_ids": proj_ids, "folder_ids": folder_ids, "q": q.strip(), "lim": capped},
            )
        ).mappings().all()
        return {
            "documents": [
                {
                    **dict(r),
                    "updated_at": r["updated_at"].isoformat() if r["updated_at"] else None,
                }
                for r in rows
            ]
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
