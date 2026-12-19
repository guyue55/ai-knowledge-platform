"""受控问答检索端点（OpenFGA 容器子树粗筛 + pg_bigm + BatchCheck + 引用溯源 + 拒答门控）。"""

import json
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from api.authz.openfga_client import OpenFGAAuthzClient
from api.domains.ingest.pg_repository import PgKnowledgeRepository
from api.rag.model_client import stream_grounded_answer, synthesize_grounded_answer
from api.rag.retrieval import finalize_authorized_retrieval

router = APIRouter(prefix="/api/v1/qa", tags=["qa"])


@dataclass(frozen=True)
class QAUser:
    user_id: str
    tenant_id: str


class QAQueryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=2, max_length=1000)
    top_k: int = Field(default=5, ge=1, le=20)
    confidence_threshold: float = Field(default=0.25, ge=0.0, le=1.0)
    history: list[dict[str, str]] = Field(default_factory=list, max_length=8)


def get_qa_user() -> QAUser:
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Missing authenticated user session",
    )


def get_pg_repo() -> PgKnowledgeRepository:
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Knowledge repository not configured",
    )


def get_openfga_client() -> OpenFGAAuthzClient:
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="OpenFGA client not configured",
    )


QAUserDep = Annotated[QAUser, Depends(get_qa_user)]
PgRepoDep = Annotated[PgKnowledgeRepository, Depends(get_pg_repo)]
OpenFGADep = Annotated[OpenFGAAuthzClient, Depends(get_openfga_client)]


@router.post("/query")
async def query_knowledge(
    body: QAQueryRequest,
    user: QAUserDep,
    repo: PgRepoDep,
    fga: OpenFGADep,
) -> dict[str, Any]:
    trace_id = f"tr_{uuid.uuid4().hex[:12]}"
    visible = await fga.list_visible_containers(user.user_id)
    coarse = await repo.search_chunks_pg_bigm(
        tenant_id=user.tenant_id,
        query=body.question,
        visible=visible,
        limit=30,
    )
    candidate_doc_ids = list({c.document_id for c in coarse})
    allowed_docs = await fga.batch_check_documents(user.user_id, candidate_doc_ids)
    outcome = finalize_authorized_retrieval(
        coarse,
        batch_checked_doc_ids=allowed_docs,
        top_k=body.top_k,
        confidence_threshold=body.confidence_threshold,
    )
    if outcome.should_refuse or not outcome.chunks:
        return {
            "trace_id": trace_id,
            "refused": True,
            "model_used": "policy-refusal",
            "answer": "未检索到您有权限访问的充分依据，已拒绝编造回答。请确认权限或补充关键词后重试。",
            "citations": [],
            "top_score": outcome.top_score,
        }

    citations = [
        {
            "document_id": c.document_id,
            "chunk_id": c.chunk_id,
            "authority_tier": c.authority_tier,
            "source_url": c.source_url,
            "snippet": c.content[:600],
        }
        for c in outcome.chunks
    ]
    answer, model_used = await synthesize_grounded_answer(
        question=body.question, citations=citations, history=body.history
    )
    from api.domains.feedback.router import get_feedback_service

    get_feedback_service().register_trace(trace_id, user.tenant_id, user.user_id)
    return {
        "trace_id": trace_id,
        "refused": False,
        "model_used": model_used,
        "answer": answer,
        "citations": citations,
        "top_score": outcome.top_score,
    }


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.post("/stream")
async def stream_knowledge(
    body: QAQueryRequest,
    user: QAUserDep,
    repo: PgRepoDep,
    fga: OpenFGADep,
) -> StreamingResponse:
    """AG-UI 兼容 SSE 流式问答：先下发授权引用元数据，再逐分片流式推送回答，最后发 done。"""
    trace_id = f"tr_{uuid.uuid4().hex[:12]}"
    visible = await fga.list_visible_containers(user.user_id)
    coarse = await repo.search_chunks_pg_bigm(
        tenant_id=user.tenant_id,
        query=body.question,
        visible=visible,
        limit=30,
    )
    candidate_doc_ids = list({c.document_id for c in coarse})
    allowed_docs = await fga.batch_check_documents(user.user_id, candidate_doc_ids)
    outcome = finalize_authorized_retrieval(
        coarse,
        batch_checked_doc_ids=allowed_docs,
        top_k=body.top_k,
        confidence_threshold=body.confidence_threshold,
    )

    async def event_generator() -> AsyncIterator[str]:
        if outcome.should_refuse or not outcome.chunks:
            refusal_msg = "未检索到您有权限访问的充分依据，已拒绝编造回答。请确认权限或补充关键词后重试。"
            yield _sse(
                "meta",
                {
                    "trace_id": trace_id,
                    "refused": True,
                    "model_used": "policy-refusal",
                    "top_score": outcome.top_score,
                    "citations": [],
                },
            )
            yield _sse("delta", {"content": refusal_msg})
            yield _sse("done", {"trace_id": trace_id, "refused": True, "model_used": "policy-refusal"})
            return

        citations = [
            {
                "document_id": c.document_id,
                "chunk_id": c.chunk_id,
                "authority_tier": c.authority_tier,
                "source_url": c.source_url,
                "snippet": c.content[:600],
            }
            for c in outcome.chunks
        ]
        from api.domains.feedback.router import get_feedback_service

        get_feedback_service().register_trace(trace_id, user.tenant_id, user.user_id)
        yield _sse(
            "meta",
            {
                "trace_id": trace_id,
                "refused": False,
                "model_used": "",
                "top_score": outcome.top_score,
                "citations": citations,
            },
        )
        final_model = "grounded-excerpt-fallback"
        async for delta, model_used in stream_grounded_answer(
            question=body.question, citations=citations, history=body.history
        ):
            final_model = model_used
            yield _sse("delta", {"content": delta})
        yield _sse("done", {"trace_id": trace_id, "refused": False, "model_used": final_model})

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
