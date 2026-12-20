"""MCP 受控只读工具集（严格 extra=forbid + 服务端强钉死 tenant_id/user_id）。"""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from shared_py.db.rls import tenant_transaction
from sqlalchemy import text

from api.auth.jwt import VerifiedUser
from api.authz.openfga_client import OpenFGAAuthzClient, VisibleContainers
from api.domains.ingest.pg_repository import PgKnowledgeRepository
from api.rag.retrieval import finalize_authorized_retrieval


class MCPSearchInput(BaseModel):
    """对外暴露给 MCP 客户端的检索参数：禁止传入 tenant_id/user_id 等未声明字段。"""

    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=2, max_length=1000)
    top_k: int = Field(default=5, ge=1, le=10)
    project_id: str | None = Field(default=None, max_length=64)


class MCPListProjectsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MCPGetDocumentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str = Field(min_length=1, max_length=64)


class MCPAnalyticsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metric: Literal["by_status", "by_product", "by_authority"] = "by_product"
    project_id: str | None = Field(default=None, max_length=64)


async def execute_mcp_search(
    raw_args: dict[str, Any],
    *,
    pinned_user: VerifiedUser,
    repo: PgKnowledgeRepository,
    fga: OpenFGAAuthzClient,
) -> dict[str, Any]:
    """执行 MCP 检索：先用 extra=forbid 校验输入，再用已鉴权服务端身份强制覆盖租户与用户。"""
    args = MCPSearchInput.model_validate(raw_args)
    visible = await fga.list_visible_containers(pinned_user.user_id)
    if args.project_id:
        if args.project_id not in visible.project_ids:
            return {"refused": True, "reason": "No permission to search this project", "citations": []}
        visible = VisibleContainers(project_ids=frozenset([args.project_id]), folder_ids=frozenset())
    coarse = await repo.search_chunks_pg_bigm(
        tenant_id=pinned_user.tenant_id,
        query=args.question,
        visible=visible,
        limit=20,
    )
    allowed_docs = await fga.batch_check_documents(
        pinned_user.user_id, list({c.document_id for c in coarse})
    )
    outcome = finalize_authorized_retrieval(
        coarse,
        batch_checked_doc_ids=allowed_docs,
        top_k=args.top_k,
        confidence_threshold=0.15,
    )
    return {
        "refused": outcome.should_refuse,
        "citations": [
            {
                "document_id": c.document_id,
                "authority_tier": c.authority_tier,
                "source_url": c.source_url,
                "snippet": c.content[:240],
            }
            for c in outcome.chunks
        ],
    }


async def execute_mcp_list_projects(
    raw_args: dict[str, Any],
    *,
    pinned_user: VerifiedUser,
    repo: PgKnowledgeRepository,
    fga: OpenFGAAuthzClient,
) -> dict[str, Any]:
    """列出当前身份有权访问的知识库列表。"""
    MCPListProjectsInput.model_validate(raw_args)
    proj_ids = sorted(await fga.list_project_ids(pinned_user.user_id, relation="viewer"))
    sf = getattr(repo, "_session_factory", None)
    if not proj_ids or sf is None:
        return {"projects": []}
    async with tenant_transaction(sf, pinned_user.tenant_id) as session:
        rows = (
            await session.execute(
                text(
                    "SELECT id, name, description, is_public FROM public.projects "
                    "WHERE id = ANY(CAST(:pids AS text[])) ORDER BY created_at DESC"
                ),
                {"pids": proj_ids},
            )
        ).mappings().all()
    return {
        "projects": [
            {
                "id": str(r["id"]),
                "name": str(r["name"]),
                "description": str(r["description"] or ""),
                "is_public": bool(r["is_public"]),
            }
            for r in rows
        ]
    }


async def execute_mcp_get_document(
    raw_args: dict[str, Any],
    *,
    pinned_user: VerifiedUser,
    repo: PgKnowledgeRepository,
    fga: OpenFGAAuthzClient,
) -> dict[str, Any]:
    """读取单篇已授权活跃文档的正文（严格经由 OpenFGA viewer 校验 + PG17 RLS）。"""
    args = MCPGetDocumentInput.model_validate(raw_args)
    can_view = await fga.check_relation(
        user_id=pinned_user.user_id,
        relation="viewer",
        object_ref=f"document:{args.document_id}",
    )
    if not can_view:
        return {"found": False, "reason": "Permission denied or document not found"}
    sf = getattr(repo, "_session_factory", None)
    if sf is None:
        return {"found": False, "reason": "Database not configured"}
    async with tenant_transaction(sf, pinned_user.tenant_id) as session:
        doc = (
            await session.execute(
                text(
                    "SELECT d.id, d.title, d.project_id, d.authority_tier, d.current_version "
                    "FROM public.documents d WHERE d.id = :id AND d.status = 'active' "
                    "AND NOT EXISTS ("
                    "  SELECT 1 FROM public.knowledge_reviews kr "
                    "  WHERE kr.tenant_id = d.tenant_id AND kr.document_id = d.id "
                    "    AND kr.status IN ('pending', 'rejected') "
                    "    AND kr.candidate_generation = d.current_version"
                    ")"
                ),
                {"id": args.document_id},
            )
        ).mappings().first()
        if not doc:
            return {"found": False, "reason": "Document not found"}
        chunks = (
            await session.execute(
                text(
                    "SELECT content FROM public.document_chunks "
                    "WHERE document_id = :id AND document_version = :ver AND status = 'active' "
                    "ORDER BY ordinal ASC, created_at ASC, id ASC"
                ),
                {"id": args.document_id, "ver": int(doc["current_version"])},
            )
        ).scalars().all()
    return {
        "found": True,
        "id": str(doc["id"]),
        "title": str(doc["title"]),
        "project_id": str(doc["project_id"]),
        "authority_tier": str(doc["authority_tier"]),
        "version": int(doc["current_version"]),
        "content": "\n\n".join(str(c) for c in chunks),
    }


async def execute_mcp_analytics(
    raw_args: dict[str, Any],
    *,
    pinned_user: VerifiedUser,
    repo: PgKnowledgeRepository,
    fga: OpenFGAAuthzClient,
) -> dict[str, Any]:
    """执行确定性知识统计（严格限定在当前身份可见容器范围内）。"""
    args = MCPAnalyticsInput.model_validate(raw_args)
    visible = await fga.list_visible_containers(pinned_user.user_id)
    proj_ids = sorted(visible.project_ids)
    folder_ids = sorted(visible.folder_ids)
    if args.project_id:
        if args.project_id not in visible.project_ids:
            return {"metric": args.metric, "total_records": 0, "series": []}
        proj_ids = [args.project_id]
        folder_ids = []
    sf = getattr(repo, "_session_factory", None)
    if (not proj_ids and not folder_ids) or sf is None:
        return {"metric": args.metric, "total_records": 0, "series": []}
    group_expr = {
        "by_status": "d.status",
        "by_authority": "d.authority_tier",
        "by_product": "COALESCE(NULLIF(ds.metadata->>'product', ''), '(未分类)')",
    }[args.metric]
    async with tenant_transaction(sf, pinned_user.tenant_id) as session:
        rows = (
            await session.execute(
                text(
                    f"SELECT {group_expr} AS label, COUNT(*) AS cnt "
                    "FROM public.documents d "
                    "LEFT JOIN public.document_state ds "
                    "  ON ds.tenant_id = d.tenant_id AND ds.document_id = d.id "
                    "WHERE d.status = 'active' AND ("
                    "  (cardinality(CAST(:pids AS text[])) > 0 AND d.project_id = ANY(CAST(:pids AS text[]))) "
                    "  OR (cardinality(CAST(:fids AS text[])) > 0 AND d.folder_id = ANY(CAST(:fids AS text[]))) "
                    ") "
                    f"GROUP BY {group_expr} ORDER BY cnt DESC LIMIT 20"
                ),
                {"pids": proj_ids, "fids": folder_ids},
            )
        ).mappings().all()
        total_records = int(
            (
                await session.execute(
                    text(
                        "SELECT COUNT(*) FROM public.documents d "
                        "WHERE d.status = 'active' AND ("
                        "  (cardinality(CAST(:pids AS text[])) > 0 AND d.project_id = ANY(CAST(:pids AS text[]))) "
                        "  OR (cardinality(CAST(:fids AS text[])) > 0 AND d.folder_id = ANY(CAST(:fids AS text[]))) "
                        ")"
                    ),
                    {"pids": proj_ids, "fids": folder_ids},
                )
            ).scalar_one()
        )
    series = [{"label": str(r["label"]), "count": int(r["cnt"])} for r in rows]
    return {"metric": args.metric, "total_records": total_records, "series": series}
