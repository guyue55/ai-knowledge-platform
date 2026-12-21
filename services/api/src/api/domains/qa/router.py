"""受控问答检索端点（OpenFGA 容器子树粗筛 + pg_bigm + BatchCheck + 引用溯源 + 拒答门控）。"""

import json
import os
import re
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated, Any, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from shared_py.db.rls import tenant_transaction
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from api.authz.openfga_client import OpenFGAAuthzClient, VisibleContainers
from api.domains.ingest.pg_repository import PgKnowledgeRepository
from api.rag.model_client import (
    rerank_documents,
    stream_general_fallback_events,
    stream_grounded_events,
    synthesize_grounded_answer,
)
from api.rag.model_config import load_tenant_model_configs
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
    project_id: str | None = None
    session_id: str | None = Field(default=None, max_length=64)
    history: list[dict[str, str]] = Field(default_factory=list, max_length=8)
    answer_mode: Literal["strict", "hybrid"] = "strict"


_SUGGESTED_DOC_MIN_SCORE = max(0.0, min(float(os.environ.get("SUGGESTED_DOC_MIN_SCORE", "0.15")), 1.0))
_MEANINGFUL_TEXT_RE = re.compile(r"[a-zA-Z\u4e00-\u9fff]")


def _is_noise_query(question: str) -> bool:
    """识别纯数字、纯标点、单字或重复无意义输入，避免浪费向量检索与 LLM 耗时。"""
    stripped = question.strip()
    if len(stripped) < 2:
        return True
    meaningful = _MEANINGFUL_TEXT_RE.findall(stripped)
    if len(meaningful) < 2:
        return True
    # 全部为同一字符重复（如 "aaaa" / "哈哈哈哈"）
    return len({ch.lower() for ch in meaningful}) == 1 and len(meaningful) >= 3


_NOISE_QUERY_MESSAGE = (
    "未能识别有效问题，请补充具体诉求：\n"
    "- 需解释的概念或术语（如系统名称、业务规则）\n"
    "- 待排查的故障现象（报错信息、发生环节、影响范围）\n"
    "- 需对比的方案或具体操作目标"
)


def _build_suggested_docs(
    chunks: list[Any],
    *,
    top_score: float = 0.0,
    chunk_scores: dict[str, float] | None = None,
    limit: int = 3,
) -> list[dict[str, Any]]:
    """仅在弱命中相关度达到下限时，从已通过 OpenFGA 鉴权的片段提取参考文档线索，支持逐切片分数过滤。"""
    if top_score < _SUGGESTED_DOC_MIN_SCORE:
        return []
    seen: set[str] = set()
    items: list[dict[str, Any]] = []
    for c in chunks:
        chunk_id = str(getattr(c, "chunk_id", "") or "")
        if chunk_scores and chunk_id in chunk_scores and chunk_scores[chunk_id] < _SUGGESTED_DOC_MIN_SCORE:
            continue
        doc_id = str(getattr(c, "document_id", "") or "")
        if not doc_id or doc_id in seen:
            continue
        seen.add(doc_id)
        items.append(
            {
                "document_id": doc_id,
                "document_version": getattr(c, "document_version", None),
                "authority_tier": str(getattr(c, "authority_tier", "reference") or "reference"),
                "snippet": str(getattr(c, "content", "") or "")[:140],
            }
        )
        if len(items) >= limit:
            break
    return items


async def _attach_suggested_doc_titles(
    session_factory: Any, tenant_id: str, suggested_docs: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """为已通过 OpenFGA 鉴权的弱相关文档补充可读标题（失败时平滑回退为仅 document_id）。"""
    if not session_factory or not suggested_docs:
        return suggested_docs
    ids = [str(d["document_id"]) for d in suggested_docs if d.get("document_id")]
    if not ids:
        return suggested_docs
    try:
        async with tenant_transaction(session_factory, tenant_id) as session:
            rows = (
                await session.execute(
                    text(
                        "SELECT id, title FROM public.documents "
                        "WHERE id = ANY(:ids)"
                    ),
                    {"ids": ids},
                )
            ).all()
        title_map = {str(r[0]): str(r[1]) for r in rows if r[1]}
        return [
            {**d, "title": title_map[str(d["document_id"])]}
            if str(d.get("document_id", "")) in title_map
            else d
            for d in suggested_docs
        ]
    except (SQLAlchemyError, OSError, RuntimeError):
        return suggested_docs


def _build_refusal_message(suggested_docs: list[dict[str, Any]]) -> str:
    if suggested_docs:
        return (
            f"未在企业知识库命中足够直接的依据（避免编造已停止作答），"
            f"但检测到 {len(suggested_docs)} 篇可能相关的授权文档供您核查。"
            "您也可以补充报错码或服务名重试，或点击下方按钮，让 AI 给出参考建议（会注明仅供参考）。"
        )
    return (
        "未检索到您有权限访问的相关依据，已安全拒答以避免编造。"
        "您可以尝试补充关键词、切换为「全部可见知识库」，或点击下方按钮，让 AI 给出参考建议（会注明仅供参考）。"
    )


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


_QUESTION_NOISE_RE = re.compile(
    r"(该如何定位|怎么排查|怎么解决|如何处理|如何排查|是什么原因|是什么|为什么|请问|帮我|一下|[？?！!。，,：:])"
)


def rewrite_query_for_recall(question: str) -> str:
    """剥离疑问虚词与标点，提取高信息密度核心实体与关键词用于空召回二次检索。"""
    cleaned = _QUESTION_NOISE_RE.sub(" ", question)
    tokens = [tok for tok in cleaned.split() if len(tok) >= 2]
    return " ".join(tokens).strip()


async def _retrieve_authorized(
    *,
    body: QAQueryRequest,
    user: QAUser,
    repo: PgKnowledgeRepository,
    fga: OpenFGAAuthzClient,
):
    visible = await fga.list_visible_containers(user.user_id)
    if body.project_id:
        if body.project_id not in visible.project_ids:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="No permission to query this project")
        visible = VisibleContainers(project_ids=frozenset([body.project_id]), folder_ids=frozenset())
    model_cfgs = await load_tenant_model_configs(
        tenant_id=user.tenant_id,
        session_factory=getattr(repo, "_session_factory", None),
    )

    async def _run_once(q: str):
        coarse = await repo.search_chunks_pg_bigm(
            tenant_id=user.tenant_id,
            query=q,
            visible=visible,
            limit=30,
        )
        candidate_doc_ids = list({c.document_id for c in coarse})
        allowed_docs = await fga.batch_check_documents(user.user_id, candidate_doc_ids)
        # 安全红线：仅对通过 OpenFGA BatchCheck 裁决的授权正文执行可选外部 Rerank
        authorized_chunks = [c for c in coarse if c.document_id in allowed_docs]
        try:
            rerank_top_n = max(1, int(os.environ.get("RERANK_TOP_N", "10")))
        except ValueError:
            rerank_top_n = 10
        rerank_pool = sorted(authorized_chunks, key=lambda c: c.base_score, reverse=True)[:rerank_top_n]
        rerank_map: dict[str, float] | None = None
        if rerank_pool:
            scores = await rerank_documents(
                query=q,
                documents=[c.content for c in rerank_pool],
                config=model_cfgs["rerank"],
            )
            if scores is not None:
                rerank_map = {c.chunk_id: scores[i] for i, c in enumerate(rerank_pool)}
        # 若重排成功，仅在已重排候选池内排序，避免未重排尾部候选凭原始分反超
        final_candidates = rerank_pool if rerank_map is not None else coarse
        return finalize_authorized_retrieval(
            final_candidates,
            batch_checked_doc_ids=allowed_docs,
            top_k=body.top_k,
            confidence_threshold=body.confidence_threshold,
            rerank_scores=rerank_map,
        )

    outcome = await _run_once(body.question)
    if outcome.should_refuse or not outcome.chunks:
        rewritten = rewrite_query_for_recall(body.question)
        if rewritten and rewritten != body.question.strip():
            second = await _run_once(rewritten)
            if not second.should_refuse and second.chunks:
                return second
    return outcome


async def _filter_published_documents(
    sf: Any,
    tenant_id: str,
    doc_ids: list[str],
) -> dict[str, int]:
    """返回仍处于 active、未被替代且当前版本未被 pending/rejected 审核拦截的文档 ID -> current_version 映射。"""
    if sf is None or not doc_ids:
        return {}
    async with tenant_transaction(sf, tenant_id) as session:
        rows = (
            await session.execute(
                text(
                    "SELECT d.id, d.current_version FROM public.documents d "
                    "WHERE d.tenant_id = :t "
                    "  AND d.id = ANY(CAST(:ids AS text[])) "
                    "  AND d.status = 'active' "
                    "  AND d.superseded_by IS NULL "
                    "  AND NOT EXISTS ("
                    "    SELECT 1 FROM public.knowledge_reviews kr "
                    "    WHERE kr.tenant_id = d.tenant_id "
                    "      AND kr.document_id = d.id "
                    "      AND kr.status IN ('pending', 'rejected') "
                    "      AND kr.candidate_generation = d.current_version"
                    "  )"
                ),
                {"t": tenant_id, "ids": doc_ids},
            )
        ).all()
    return {str(r[0]): int(r[1]) if len(r) > 1 and r[1] is not None else 1 for r in rows}


async def _load_chunk_versions(
    sf: Any,
    tenant_id: str,
    chunk_ids: list[str],
) -> dict[str, tuple[str, int]]:
    """查询旧引用中 chunk_id 对应的 (document_id, document_version)，防止跨文档伪造切片 ID 绕过版本校验。"""
    if sf is None or not chunk_ids:
        return {}
    async with tenant_transaction(sf, tenant_id) as session:
        rows = (
            await session.execute(
                text(
                    "SELECT id, document_id, document_version FROM public.document_chunks "
                    "WHERE tenant_id = :t "
                    "  AND id = ANY(CAST(:cids AS text[])) "
                    "  AND status = 'active'"
                ),
                {"t": tenant_id, "cids": chunk_ids},
            )
        ).all()
    return {str(r[0]): (str(r[1]), int(r[2])) for r in rows if r[2] is not None}


def _is_citation_valid(
    citation: dict[str, Any],
    valid_doc_versions: dict[str, int],
    chunk_versions: dict[str, tuple[str, int]] | None = None,
) -> bool:
    """校验引用文档仍可读、仍发布且未被替代；段落级引用必须具备 chunk_id 并核对归属与版本，否则 fail-closed。"""
    doc_id = str(citation.get("document_id", ""))
    if doc_id not in valid_doc_versions:
        return False
    expected_ver = valid_doc_versions[doc_id]
    chunk_id = citation.get("chunk_id")
    if not chunk_id or chunk_versions is None:
        return False
    resolved = chunk_versions.get(str(chunk_id))
    if resolved is None or resolved != (doc_id, expected_ver):
        return False
    cit_ver = citation.get("document_version")
    if cit_ver is not None:
        try:
            if int(cit_ver) != expected_ver:
                return False
        except (TypeError, ValueError):
            return False
    return True


async def _load_authorized_history(
    sf: Any,
    user: QAUser,
    fga: OpenFGAAuthzClient,
    session_id: str,
) -> list[dict[str, str]]:
    """从服务端会话记录重建最近对话历史，并按当前 OpenFGA 权限与文档发布状态过滤失效回答。"""
    if sf is None:
        return []
    async with tenant_transaction(sf, user.tenant_id) as session:
        owner = (
            await session.execute(
                text("SELECT id FROM public.chat_sessions WHERE id = :sid AND user_id = :u"),
                {"sid": session_id, "u": user.user_id},
            )
        ).first()
        if not owner:
            return []
        rows = (
            await session.execute(
                text(
                    "SELECT role, content, citations FROM public.chat_messages "
                    "WHERE session_id = :sid AND user_id = :u "
                    "ORDER BY created_at DESC, id DESC LIMIT 8"
                ),
                {"sid": session_id, "u": user.user_id},
            )
        ).mappings().all()
    rows = list(reversed(rows))
    doc_ids = sorted(
        {
            str(c["document_id"])
            for r in rows
            if str(r["role"]) == "assistant"
            for c in (r["citations"] or [])
            if isinstance(c, dict) and c.get("document_id")
        }
    )
    allowed_docs = await fga.batch_check_documents(user.user_id, doc_ids) if doc_ids else set()
    published_versions = (
        await _filter_published_documents(sf, user.tenant_id, sorted(allowed_docs))
        if allowed_docs
        else {}
    )
    legacy_chunk_ids = sorted(
        {
            str(c["chunk_id"])
            for r in rows
            if str(r["role"]) == "assistant"
            for c in (r["citations"] or [])
            if isinstance(c, dict)
            and c.get("chunk_id")
            and str(c.get("document_id", "")) in published_versions
        }
    )
    chunk_versions = (
        await _load_chunk_versions(sf, user.tenant_id, legacy_chunk_ids)
        if legacy_chunk_ids
        else {}
    )
    safe_history: list[dict[str, str]] = []
    for r in rows:
        role = str(r["role"])
        if role == "assistant":
            raw_cits = [c for c in (r["citations"] or []) if isinstance(c, dict)]
            if raw_cits and any(
                not _is_citation_valid(c, published_versions, chunk_versions) for c in raw_cits
            ):
                # 只要任一引用来源已撤权、下线、被替代或版本无法确认，整轮历史不进入模型上下文
                continue
        safe_history.append({"role": role, "content": str(r["content"])})
    return safe_history


@router.post("/query")
async def query_knowledge(
    body: QAQueryRequest,
    user: QAUserDep,
    repo: PgRepoDep,
    fga: OpenFGADep,
) -> dict[str, Any]:
    trace_id = f"tr_{uuid.uuid4().hex[:12]}"
    if _is_noise_query(body.question):
        return {
            "trace_id": trace_id,
            "refused": True,
            "answer_source": "none",
            "model_used": "input-guard",
            "answer": _NOISE_QUERY_MESSAGE,
            "citations": [],
            "suggested_docs": [],
            "top_score": 0.0,
        }
    outcome = await _retrieve_authorized(body=body, user=user, repo=repo, fga=fga)
    if outcome.should_refuse or not outcome.chunks:
        suggested_docs = await _attach_suggested_doc_titles(
            getattr(repo, "_session_factory", None),
            user.tenant_id,
            _build_suggested_docs(
                outcome.chunks or [],
                top_score=outcome.top_score,
                chunk_scores=getattr(outcome, "chunk_scores", None) or None,
            ),
        )
        if body.answer_mode == "hybrid":
            model_cfgs = await load_tenant_model_configs(
                tenant_id=user.tenant_id,
                session_factory=getattr(repo, "_session_factory", None),
            )
            effective_history = (
                await _load_authorized_history(
                    getattr(repo, "_session_factory", None),
                    user,
                    fga,
                    body.session_id,
                )
                if body.session_id
                else [h for h in body.history if h.get("role") == "user"]
            )
            parts: list[str] = []
            final_model = "general-fallback-unavailable"
            async for event_type, text_chunk, model_used in stream_general_fallback_events(
                question=body.question,
                hints=suggested_docs,
                history=effective_history,
                config=model_cfgs["llm"],
            ):
                final_model = model_used
                if event_type == "delta":
                    parts.append(text_chunk)
            return {
                "trace_id": trace_id,
                "refused": False,
                "answer_source": "general_fallback",
                "model_used": final_model,
                "answer": "".join(parts),
                "citations": [],
                "suggested_docs": suggested_docs,
                "top_score": outcome.top_score,
            }
        return {
            "trace_id": trace_id,
            "refused": True,
            "answer_source": "none",
            "model_used": "policy-refusal",
            "answer": _build_refusal_message(suggested_docs),
            "citations": [],
            "suggested_docs": suggested_docs,
            "top_score": outcome.top_score,
        }

    citations = [
        {
            "document_id": c.document_id,
            "document_version": c.document_version,
            "chunk_id": c.chunk_id,
            "authority_tier": c.authority_tier,
            "source_url": c.source_url,
            "snippet": c.content[:600],
        }
        for c in outcome.chunks
    ]
    model_cfgs = await load_tenant_model_configs(
        tenant_id=user.tenant_id,
        session_factory=getattr(repo, "_session_factory", None),
    )
    effective_history = (
        await _load_authorized_history(
            getattr(repo, "_session_factory", None),
            user,
            fga,
            body.session_id,
        )
        if body.session_id
        else [h for h in body.history if h.get("role") == "user"]
    )
    answer, model_used = await synthesize_grounded_answer(
        question=body.question,
        citations=citations,
        history=effective_history,
        config=model_cfgs["llm"],
    )
    from api.domains.feedback.router import record_qa_trace

    await record_qa_trace(
        getattr(repo, "_session_factory", None),
        trace_id=trace_id,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
    )
    return {
        "trace_id": trace_id,
        "refused": False,
        "answer_source": "knowledge_base",
        "model_used": model_used,
        "answer": answer,
        "citations": citations,
        "suggested_docs": [],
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
    """AG-UI 兼容 SSE 流式问答：先下发真实检索阶段 status，再推授权引用 meta、增量 delta 与 done。"""
    trace_id = f"tr_{uuid.uuid4().hex[:12]}"

    async def event_generator() -> AsyncIterator[str]:
        import time

        t0 = time.perf_counter()
        if _is_noise_query(body.question):
            yield _sse(
                "status",
                {
                    "stage": "refused",
                    "label": "未识别有效问题，已跳过检索",
                    "citation_count": 0,
                    "top_score": 0.0,
                    "duration_ms": round((time.perf_counter() - t0) * 1000),
                },
            )
            yield _sse(
                "meta",
                {
                    "trace_id": trace_id,
                    "refused": True,
                    "answer_source": "none",
                    "model_used": "input-guard",
                    "top_score": 0.0,
                    "citations": [],
                    "suggested_docs": [],
                },
            )
            yield _sse("delta", {"content": _NOISE_QUERY_MESSAGE})
            yield _sse(
                "done",
                {
                    "trace_id": trace_id,
                    "refused": True,
                    "answer_source": "none",
                    "model_used": "input-guard",
                    "retrieval_ms": 0,
                    "total_ms": round((time.perf_counter() - t0) * 1000),
                },
            )
            return
        yield _sse(
            "status",
            {"stage": "retrieving", "label": "正在检索授权知识库并执行权限校验…"},
        )
        outcome = await _retrieve_authorized(body=body, user=user, repo=repo, fga=fga)
        retrieval_ms = round((time.perf_counter() - t0) * 1000)
        if outcome.should_refuse or not outcome.chunks:
            suggested_docs = await _attach_suggested_doc_titles(
                getattr(repo, "_session_factory", None),
                user.tenant_id,
                _build_suggested_docs(
                    outcome.chunks or [],
                    top_score=outcome.top_score,
                    chunk_scores=getattr(outcome, "chunk_scores", None) or None,
                ),
            )
            if body.answer_mode == "hybrid":
                yield _sse(
                    "status",
                    {
                        "stage": "general_fallback",
                        "label": (
                            f"未命中充分依据（最高相关度 {outcome.top_score:.2f}），"
                            "知识库未命中，正在整理 AI 参考建议…"
                        ),
                        "citation_count": 0,
                        "top_score": outcome.top_score,
                        "duration_ms": retrieval_ms,
                    },
                )
                yield _sse(
                    "meta",
                    {
                        "trace_id": trace_id,
                        "refused": False,
                        "answer_source": "general_fallback",
                        "model_used": "",
                        "top_score": outcome.top_score,
                        "citations": [],
                        "suggested_docs": suggested_docs,
                    },
                )
                model_cfgs = await load_tenant_model_configs(
                    tenant_id=user.tenant_id,
                    session_factory=getattr(repo, "_session_factory", None),
                )
                effective_history = (
                    await _load_authorized_history(
                        getattr(repo, "_session_factory", None),
                        user,
                        fga,
                        body.session_id,
                    )
                    if body.session_id
                    else [h for h in body.history if h.get("role") == "user"]
                )
                final_model = "general-fallback-unavailable"
                truncated = False
                has_delta = False
                try:
                    async for event_type, text_chunk, model_used in stream_general_fallback_events(
                        question=body.question,
                        hints=suggested_docs,
                        history=effective_history,
                        config=model_cfgs["llm"],
                    ):
                        final_model = model_used
                        if event_type == "reasoning":
                            yield _sse("reasoning", {"content": text_chunk})
                        elif event_type in {"truncated", "empty"}:
                            truncated = True
                        else:
                            has_delta = True
                            yield _sse("delta", {"content": text_chunk})
                except httpx.HTTPError:
                    yield _sse("error", {"trace_id": trace_id, "message": "模型流式输出中断，请重试"})
                    return
                yield _sse(
                    "done",
                    {
                        "trace_id": trace_id,
                        "refused": False,
                        "answer_source": "general_fallback",
                        "model_used": final_model,
                        "truncated": truncated or (not has_delta),
                        "retrieval_ms": retrieval_ms,
                        "total_ms": round((time.perf_counter() - t0) * 1000),
                    },
                )
                return

            refusal_msg = _build_refusal_message(suggested_docs)
            yield _sse(
                "status",
                {
                    "stage": "refused",
                    "label": f"未命中充分依据（最高相关度 {outcome.top_score:.2f}），已安全拒答",
                    "citation_count": 0,
                    "top_score": outcome.top_score,
                    "duration_ms": retrieval_ms,
                },
            )
            yield _sse(
                "meta",
                {
                    "trace_id": trace_id,
                    "refused": True,
                    "answer_source": "none",
                    "model_used": "policy-refusal",
                    "top_score": outcome.top_score,
                    "citations": [],
                    "suggested_docs": suggested_docs,
                },
            )
            yield _sse("delta", {"content": refusal_msg})
            yield _sse(
                "done",
                {
                    "trace_id": trace_id,
                    "refused": True,
                    "answer_source": "none",
                    "model_used": "policy-refusal",
                    "retrieval_ms": retrieval_ms,
                    "total_ms": round((time.perf_counter() - t0) * 1000),
                },
            )
            return

        citations = [
            {
                "document_id": c.document_id,
                "document_version": c.document_version,
                "chunk_id": c.chunk_id,
                "authority_tier": c.authority_tier,
                "source_url": c.source_url,
                "snippet": c.content[:600],
            }
            for c in outcome.chunks
        ]
        seen_docs: set[str] = set()
        sources: list[dict[str, str]] = []
        for c in outcome.chunks:
            if c.document_id not in seen_docs:
                seen_docs.add(c.document_id)
                sources.append({"document_id": c.document_id, "authority_tier": c.authority_tier})
        yield _sse(
            "status",
            {
                "stage": "generating",
                "label": f"已命中 {len(citations)} 条授权依据（最高相关度 {outcome.top_score:.2f}），正在生成回答…",
                "citation_count": len(citations),
                "top_score": outcome.top_score,
                "duration_ms": retrieval_ms,
                "sources": sources,
            },
        )
        from api.domains.feedback.router import record_qa_trace

        await record_qa_trace(
            getattr(repo, "_session_factory", None),
            trace_id=trace_id,
            tenant_id=user.tenant_id,
            user_id=user.user_id,
        )
        yield _sse(
            "meta",
            {
                "trace_id": trace_id,
                "refused": False,
                "answer_source": "knowledge_base",
                "model_used": "",
                "top_score": outcome.top_score,
                "citations": citations,
                "suggested_docs": [],
            },
        )
        model_cfgs = await load_tenant_model_configs(
            tenant_id=user.tenant_id,
            session_factory=getattr(repo, "_session_factory", None),
        )
        final_model = "grounded-excerpt-fallback"
        # 传 session_id 时一律由服务端按当前权限重建历史，杜绝浏览器持续打开时回传已撤权上下文
        effective_history = (
            await _load_authorized_history(
                getattr(repo, "_session_factory", None),
                user,
                fga,
                body.session_id,
            )
            if body.session_id
            else [h for h in body.history if h.get("role") == "user"]
        )
        truncated = False
        has_delta = False
        try:
            async for event_type, text_chunk, model_used in stream_grounded_events(
                question=body.question,
                citations=citations,
                history=effective_history,
                config=model_cfgs["llm"],
            ):
                final_model = model_used
                if event_type == "reasoning":
                    yield _sse("reasoning", {"content": text_chunk})
                elif event_type in {"truncated", "empty"}:
                    truncated = True
                else:
                    has_delta = True
                    yield _sse("delta", {"content": text_chunk})
        except httpx.HTTPError:
            yield _sse("error", {"trace_id": trace_id, "message": "模型流式输出中断，请重试"})
            return
        yield _sse(
            "done",
            {
                "trace_id": trace_id,
                "refused": False,
                "answer_source": "knowledge_base",
                "model_used": final_model,
                "truncated": truncated or (not has_delta),
                "retrieval_ms": retrieval_ms,
                "total_ms": round((time.perf_counter() - t0) * 1000),
            },
        )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


class ChatSessionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(default="新对话", min_length=1, max_length=200)


class ChatMessageCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(min_length=1, max_length=20000)
    citations: list[dict[str, Any]] = Field(default_factory=list)
    trace_id: str | None = Field(default=None, max_length=128)
    meta: dict[str, Any] = Field(default_factory=dict)


def _qa_sf(repo: PgKnowledgeRepository):
    sf = getattr(repo, "_session_factory", None)
    if sf is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database not configured")
    return sf


@router.get("/sessions")
async def list_chat_sessions(user: QAUserDep, repo: PgRepoDep, limit: int = 30) -> dict[str, Any]:
    """列出当前用户的持久化对话会话。"""
    from shared_py.db.rls import tenant_transaction
    from sqlalchemy import text

    sf = _qa_sf(repo)
    capped = max(1, min(limit, 100))
    async with tenant_transaction(sf, user.tenant_id) as session:
        rows = (
            await session.execute(
                text(
                    "SELECT id, title, created_at, updated_at FROM public.chat_sessions "
                    "WHERE user_id = :u ORDER BY updated_at DESC LIMIT :lim"
                ),
                {"u": user.user_id, "lim": capped},
            )
        ).mappings().all()
    return {
        "sessions": [
            {
                "id": str(r["id"]),
                "title": str(r["title"]),
                "created_at": r["created_at"].isoformat() if r["created_at"] else None,
                "updated_at": r["updated_at"].isoformat() if r["updated_at"] else None,
            }
            for r in rows
        ]
    }


@router.post("/sessions", status_code=status.HTTP_201_CREATED)
async def create_chat_session(body: ChatSessionCreateRequest, user: QAUserDep, repo: PgRepoDep) -> dict[str, Any]:
    from shared_py.db.rls import tenant_transaction
    from sqlalchemy import text

    sf = _qa_sf(repo)
    sid = f"cs_{uuid.uuid4().hex[:14]}"
    title = body.title.strip() or "新对话"
    async with tenant_transaction(sf, user.tenant_id) as session:
        await session.execute(
            text(
                "INSERT INTO public.chat_sessions (id, tenant_id, user_id, title) "
                "VALUES (:id, :t, :u, :title)"
            ),
            {"id": sid, "t": user.tenant_id, "u": user.user_id, "title": title},
        )
    return {"id": sid, "title": title}


@router.patch("/sessions/{session_id}")
async def rename_chat_session(
    session_id: str, body: ChatSessionCreateRequest, user: QAUserDep, repo: PgRepoDep
) -> dict[str, Any]:
    from shared_py.db.rls import tenant_transaction
    from sqlalchemy import text

    sf = _qa_sf(repo)
    async with tenant_transaction(sf, user.tenant_id) as session:
        res = await session.execute(
            text(
                "UPDATE public.chat_sessions SET title = :title, updated_at = NOW() "
                "WHERE id = :id AND user_id = :u"
            ),
            {"id": session_id, "u": user.user_id, "title": body.title.strip()},
        )
        if not res.rowcount:
            raise HTTPException(status_code=404, detail="会话不存在")
    return {"id": session_id, "title": body.title.strip()}


@router.delete("/sessions/{session_id}")
async def delete_chat_session(session_id: str, user: QAUserDep, repo: PgRepoDep) -> dict[str, Any]:
    from shared_py.db.rls import tenant_transaction
    from sqlalchemy import text

    sf = _qa_sf(repo)
    async with tenant_transaction(sf, user.tenant_id) as session:
        res = await session.execute(
            text("DELETE FROM public.chat_sessions WHERE id = :id AND user_id = :u"),
            {"id": session_id, "u": user.user_id},
        )
        if not res.rowcount:
            raise HTTPException(status_code=404, detail="会话不存在")
    return {"status": "deleted", "id": session_id}


@router.get("/sessions/{session_id}/messages")
async def list_chat_messages(
    session_id: str, user: QAUserDep, repo: PgRepoDep, fga: OpenFGADep
) -> dict[str, Any]:
    from shared_py.db.rls import tenant_transaction
    from sqlalchemy import text

    sf = _qa_sf(repo)
    async with tenant_transaction(sf, user.tenant_id) as session:
        owner = (
            await session.execute(
                text("SELECT id FROM public.chat_sessions WHERE id = :id AND user_id = :u"),
                {"id": session_id, "u": user.user_id},
            )
        ).first()
        if not owner:
            raise HTTPException(status_code=404, detail="会话不存在")
        rows = (
            await session.execute(
                text(
                    "SELECT id, role, content, citations, trace_id, meta, created_at "
                    "FROM public.chat_messages WHERE session_id = :sid AND user_id = :u "
                    "ORDER BY created_at ASC, id ASC"
                ),
                {"sid": session_id, "u": user.user_id},
            )
        ).mappings().all()

    # 读回历史消息时对引用文档及弱相关参考文档执行撤权再校验，防止已撤权内容经会话历史回传泄露
    all_doc_ids_set: set[str] = set()
    for r in rows:
        if str(r["role"]) != "assistant":
            continue
        for c in (r["citations"] or []):
            if isinstance(c, dict) and c.get("document_id"):
                all_doc_ids_set.add(str(c["document_id"]))
        m = r.get("meta")
        if isinstance(m, dict):
            for sd in (m.get("suggested_docs") or []):
                if isinstance(sd, dict) and sd.get("document_id"):
                    all_doc_ids_set.add(str(sd["document_id"]))
    all_doc_ids = sorted(all_doc_ids_set)
    allowed_docs = await fga.batch_check_documents(user.user_id, all_doc_ids) if all_doc_ids else set()
    valid_versions = (
        await _filter_published_documents(sf, user.tenant_id, sorted(allowed_docs))
        if allowed_docs
        else {}
    )
    legacy_chunk_ids = sorted(
        {
            str(c["chunk_id"])
            for r in rows
            if str(r["role"]) == "assistant"
            for c in (r["citations"] or [])
            if isinstance(c, dict)
            and c.get("chunk_id")
            and str(c.get("document_id", "")) in valid_versions
        }
    )
    chunk_versions = (
        await _load_chunk_versions(sf, user.tenant_id, legacy_chunk_ids)
        if legacy_chunk_ids
        else {}
    )

    messages: list[dict[str, Any]] = []
    for r in rows:
        role = str(r["role"])
        raw_cits = [c for c in (r["citations"] or []) if isinstance(c, dict)]
        if role == "assistant" and raw_cits:
            visible_cits = [
                c for c in raw_cits if _is_citation_valid(c, valid_versions, chunk_versions)
            ]
            # 任一引用文档被撤权、下线、被替代或来源版本待确认即整条遮蔽，避免剩余正文泄露失效来源信息
            redacted = len(visible_cits) < len(raw_cits)
            content = (
                "该历史回答引用的知识文档当前无访问权限、已下线或来源版本待确认，内容已隐藏。"
                if redacted
                else str(r["content"])
            )
        else:
            visible_cits = raw_cits
            redacted = False
            content = str(r["content"])
        raw_meta = dict(r.get("meta")) if isinstance(r.get("meta"), dict) else {}
        if not redacted and isinstance(raw_meta.get("suggested_docs"), list):
            raw_meta["suggested_docs"] = [
                sd
                for sd in raw_meta["suggested_docs"]
                if isinstance(sd, dict) and str(sd.get("document_id", "")) in valid_versions
            ]
        messages.append(
            {
                "id": str(r["id"]),
                "role": role,
                "content": content,
                "citations": visible_cits,
                "redacted": redacted,
                "trace_id": str(r["trace_id"]) if r["trace_id"] else None,
                # 引用被撤权/下线遮蔽时一并清空 meta，防止步骤或思考过程泄露失效文档信息
                "meta": {} if redacted else raw_meta,
                "created_at": r["created_at"].isoformat() if r["created_at"] else None,
            }
        )
    return {"session_id": session_id, "messages": messages}


@router.post("/sessions/{session_id}/messages", status_code=status.HTTP_201_CREATED)
async def append_chat_message(
    session_id: str, body: ChatMessageCreateRequest, user: QAUserDep, repo: PgRepoDep
) -> dict[str, Any]:
    from shared_py.db.rls import tenant_transaction
    from sqlalchemy import text

    sf = _qa_sf(repo)
    mid = f"cm_{uuid.uuid4().hex[:14]}"
    async with tenant_transaction(sf, user.tenant_id) as session:
        owner = (
            await session.execute(
                text("SELECT id FROM public.chat_sessions WHERE id = :id AND user_id = :u"),
                {"id": session_id, "u": user.user_id},
            )
        ).first()
        if not owner:
            raise HTTPException(status_code=404, detail="会话不存在")
        await session.execute(
            text(
                "INSERT INTO public.chat_messages (id, tenant_id, session_id, user_id, role, content, citations, trace_id, meta) "
                "VALUES (:id, :t, :sid, :u, :role, :content, CAST(:cits AS jsonb), :tr, CAST(:meta AS jsonb))"
            ),
            {
                "id": mid,
                "t": user.tenant_id,
                "sid": session_id,
                "u": user.user_id,
                "role": body.role,
                "content": body.content,
                "cits": json.dumps(body.citations, ensure_ascii=False),
                "tr": body.trace_id,
                "meta": json.dumps(body.meta if body.role == "assistant" else {}, ensure_ascii=False),
            },
        )
        await session.execute(
            text("UPDATE public.chat_sessions SET updated_at = NOW() WHERE id = :id AND user_id = :u"),
            {"id": session_id, "u": user.user_id},
        )
    return {"id": mid, "session_id": session_id, "role": body.role}
