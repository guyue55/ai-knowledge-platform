"""已登录用户交互式入库与可见项目查询接口（复用同一套脱敏/门禁/PG17/OpenFGA 管线）。"""

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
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


@router.get("/projects")
async def list_visible_projects(
    user: WsUserDep,
    sf: WsSfDep,
    fga: WsFgaDep,
) -> dict[str, Any]:
    visible = await fga.list_visible_containers(user.user_id)
    proj_ids = sorted(visible.project_ids)
    if not proj_ids:
        return {"projects": []}
    async with tenant_transaction(sf, user.tenant_id) as session:
        rows = (
            await session.execute(
                text(
                    "SELECT id, name, is_public FROM public.projects WHERE id = ANY(CAST(:ids AS text[])) ORDER BY created_at DESC"
                ),
                {"ids": proj_ids},
            )
        ).mappings().all()
        return {"projects": [dict(r) for r in rows]}


@router.post("/ingest", status_code=status.HTTP_201_CREATED)
async def workspace_ingest(
    body: WorkspaceIngestRequest,
    user: WsUserDep,
    repo: WsRepoDep,
    fga: WsFgaDep,
) -> dict[str, Any]:
    visible = await fga.list_visible_containers(user.user_id)
    if body.project_id not in visible.project_ids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="No permission to write to this project")

    ext_id = f"WEB-{uuid.uuid4().hex[:8]}"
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
