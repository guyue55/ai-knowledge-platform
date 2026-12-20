#!/usr/bin/env python3
"""基于真实工单基准 real_ab_25.jsonl 的三组检索 A/B 对照评测脚本。

对比组：
  A. lexical_only   ：仅 pg_bigm 词法召回，无语义向量，无 Rerank
  B. hybrid_jina    ：生产 search_chunks_pg_bigm（pg_bigm + Jina ZH 混合召回），无 Rerank
  C. hybrid_jina_bge：hybrid_jina + BAAI/bge-reranker-base 重排
"""

import asyncio
import json
import os
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages/shared-py/src"))
sys.path.insert(0, str(ROOT / "services/api/src"))

from api.authz.openfga_client import OpenFGAAuthzClient
from api.domains.ingest.pg_repository import PgKnowledgeRepository
from api.rag.model_client import rerank_documents
from api.rag.model_config import load_tenant_model_configs
from api.rag.retrieval import CandidateChunk, finalize_authorized_retrieval
from shared_py.db.rls import tenant_transaction
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


def _dedupe_doc_ids(chunks: list[CandidateChunk]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for c in chunks:
        if c.document_id not in seen:
            seen.add(c.document_id)
            out.append(c.document_id)
    return out


def _hit_at_k(ranked_docs: list[str], expected: set[str], k: int) -> float:
    return 1.0 if any(d in expected for d in ranked_docs[:k]) else 0.0


def _metrics(ranked_docs: list[str], expected: set[str]) -> tuple[float, float, float, float]:
    """返回真正的 (Recall@1, Recall@3, Recall@5, MRR@5)；单证据样本下与 Hit@K 等价。"""
    denom = len(expected) or 1
    r1 = len(set(ranked_docs[:1]) & expected) / denom
    r3 = len(set(ranked_docs[:3]) & expected) / denom
    r5 = len(set(ranked_docs[:5]) & expected) / denom
    mrr = 0.0
    for idx, d in enumerate(ranked_docs[:5], start=1):
        if d in expected:
            mrr = 1.0 / idx
            break
    return r1, r3, r5, mrr


async def _lexical_only_search(
    sf: async_sessionmaker[AsyncSession],
    *,
    tenant_id: str,
    query: str,
    project_ids: list[str],
    limit: int = 20,
) -> list[CandidateChunk]:
    async with tenant_transaction(sf, tenant_id) as session:
        rows = (
            await session.execute(
                text(
                    """
                    SELECT
                        c.id, c.tenant_id, c.document_id, d.project_id, d.folder_id,
                        c.content, d.authority_tier, d.superseded_by,
                        COALESCE(ds.provenance->>'source_url', '') AS source_url,
                        bigm_similarity(c.content, :q) AS score
                    FROM public.document_chunks c
                    JOIN public.documents d ON d.id = c.document_id AND d.tenant_id = c.tenant_id
                    LEFT JOIN public.document_state ds ON ds.tenant_id = d.tenant_id AND ds.document_id = d.id
                    WHERE c.status = 'active'
                      AND d.status = 'active'
                      AND d.project_id = ANY(CAST(:pids AS text[]))
                      AND NOT EXISTS (
                        SELECT 1 FROM public.knowledge_reviews kr
                        WHERE kr.tenant_id = d.tenant_id
                          AND kr.document_id = d.id
                          AND kr.status = 'pending'
                      )
                    ORDER BY bigm_similarity(c.content, :q) DESC
                    LIMIT :lim
                    """
                ),
                {"q": query, "pids": project_ids, "lim": limit},
            )
        ).mappings().all()
    return [
        CandidateChunk(
            chunk_id=r["id"],
            tenant_id=r["tenant_id"],
            document_id=r["document_id"],
            project_id=r["project_id"],
            folder_id=r["folder_id"],
            content=r["content"],
            base_score=float(r["score"] or 0.0),
            authority_tier=r["authority_tier"],
            status="active",
            superseded_by=r["superseded_by"],
            source_url=r["source_url"],
        )
        for r in rows
    ]


async def main() -> None:
    dataset_path = ROOT / "evals/golden/real_ab_25.jsonl"
    cases = [json.loads(line) for line in dataset_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    tenant_id = os.environ.get("EVAL_TENANT_ID", "tenant_demo")
    user_id = os.environ.get("EVAL_USER_ID", "alice")

    db_url = os.environ.get(
        "DATABASE_URL",
        "postgresql+asyncpg://app_runtime:rt_dev%27pass_2026@127.0.0.1:6432/app_db",
    )
    engine = create_async_engine(db_url, connect_args={"statement_cache_size": 0}, pool_pre_ping=True)
    sf = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    repo = PgKnowledgeRepository(sf)
    fga = OpenFGAAuthzClient(
        api_url=os.environ.get("OPENFGA_API_URL", "http://127.0.0.1:8082"),
        store_id=os.environ["OPENFGA_STORE_ID"],
        authorization_model_id=os.environ["OPENFGA_MODEL_ID"],
        preshared_key=os.environ.get("OPENFGA_PRESHARED_KEYS", "change_me_openfga_preshared_key"),
    )

    modes = ("lexical_only", "hybrid_jina", "hybrid_bge_top10", "hybrid_bge_top20")
    stats = {m: {"r1": [], "r3": [], "r5": [], "mrr": [], "ms": []} for m in modes}
    misses: dict[str, list[str]] = {m: [] for m in modes}

    try:
        model_cfgs = await load_tenant_model_configs(tenant_id=tenant_id, session_factory=sf, bypass_cache=True)
        visible = await fga.list_visible_containers(user_id)
        proj_list = sorted(visible.project_ids)
        for case in cases:
            q = case["question"]
            expected = set(case["expected_doc_ids"])

            # A: lexical_only
            t0 = time.perf_counter()
            coarse_lex = await _lexical_only_search(
                sf, tenant_id=tenant_id, query=q, project_ids=proj_list, limit=20
            )
            allowed_lex = await fga.batch_check_documents(user_id, list({c.document_id for c in coarse_lex}))
            out_lex = finalize_authorized_retrieval(
                coarse_lex, batch_checked_doc_ids=allowed_lex, top_k=5, confidence_threshold=0.0
            )
            ms_lex = (time.perf_counter() - t0) * 1000
            docs_lex = _dedupe_doc_ids(out_lex.chunks)
            r1, r3, r5, mrr = _metrics(docs_lex, expected)
            for k, v in (("r1", r1), ("r3", r3), ("r5", r5), ("mrr", mrr), ("ms", ms_lex)):
                stats["lexical_only"][k].append(v)
            if r5 == 0.0:
                misses["lexical_only"].append(f"{case['id']} ({case['expected_doc_ids'][0]})")

            # B: hybrid_jina (生产默认混合召回)
            t1 = time.perf_counter()
            coarse_hyb = await repo.search_chunks_pg_bigm(
                tenant_id=tenant_id, query=q, visible=visible, limit=20
            )
            allowed_hyb = await fga.batch_check_documents(user_id, list({c.document_id for c in coarse_hyb}))
            out_hyb = finalize_authorized_retrieval(
                coarse_hyb, batch_checked_doc_ids=allowed_hyb, top_k=5, confidence_threshold=0.0
            )
            ms_hyb = (time.perf_counter() - t1) * 1000
            docs_hyb = _dedupe_doc_ids(out_hyb.chunks)
            r1, r3, r5, mrr = _metrics(docs_hyb, expected)
            for k, v in (("r1", r1), ("r3", r3), ("r5", r5), ("mrr", mrr), ("ms", ms_hyb)):
                stats["hybrid_jina"][k].append(v)
            if r5 == 0.0:
                misses["hybrid_jina"].append(f"{case['id']} ({case['expected_doc_ids'][0]})")

            # C1: hybrid_bge_top10（与生产默认 RERANK_TOP_N=10 一致，仅在已重排池内终排）
            allowed_chunks = sorted(
                [c for c in coarse_hyb if c.document_id in allowed_hyb],
                key=lambda c: c.base_score,
                reverse=True,
            )
            pool_10 = allowed_chunks[:10]
            t2 = time.perf_counter()
            rr10_list = await rerank_documents(
                query=q,
                documents=[c.content for c in pool_10],
                config=model_cfgs["rerank"],
            )
            rr10_map = (
                {c.chunk_id: s for c, s in zip(pool_10, rr10_list, strict=True)}
                if rr10_list is not None
                else None
            )
            out_rr10 = finalize_authorized_retrieval(
                pool_10 if rr10_map is not None else coarse_hyb,
                batch_checked_doc_ids=allowed_hyb,
                rerank_scores=rr10_map,
                top_k=5,
                confidence_threshold=0.0,
            )
            ms_rr10 = ms_hyb + (time.perf_counter() - t2) * 1000
            docs_rr10 = _dedupe_doc_ids(out_rr10.chunks)
            r1, r3, r5, mrr = _metrics(docs_rr10, expected)
            for k, v in (("r1", r1), ("r3", r3), ("r5", r5), ("mrr", mrr), ("ms", ms_rr10)):
                stats["hybrid_bge_top10"][k].append(v)
            if r5 == 0.0:
                misses["hybrid_bge_top10"].append(f"{case['id']} ({case['expected_doc_ids'][0]})")

            # C2: hybrid_bge_top20（对照基线：前 20 条全部送重排）
            t3 = time.perf_counter()
            rr20_list = await rerank_documents(
                query=q,
                documents=[c.content for c in allowed_chunks],
                config=model_cfgs["rerank"],
            )
            rr20_map = (
                {c.chunk_id: s for c, s in zip(allowed_chunks, rr20_list, strict=True)}
                if rr20_list is not None
                else None
            )
            out_rr20 = finalize_authorized_retrieval(
                allowed_chunks if rr20_map is not None else coarse_hyb,
                batch_checked_doc_ids=allowed_hyb,
                rerank_scores=rr20_map,
                top_k=5,
                confidence_threshold=0.0,
            )
            ms_rr20 = ms_hyb + (time.perf_counter() - t3) * 1000
            docs_rr20 = _dedupe_doc_ids(out_rr20.chunks)
            r1, r3, r5, mrr = _metrics(docs_rr20, expected)
            for k, v in (("r1", r1), ("r3", r3), ("r5", r5), ("mrr", mrr), ("ms", ms_rr20)):
                stats["hybrid_bge_top20"][k].append(v)
            if r5 == 0.0:
                misses["hybrid_bge_top20"].append(f"{case['id']} ({case['expected_doc_ids'][0]})")

        print(
            f"EMBEDDING_MODEL={model_cfgs['embedding'].model_name} "
            f"RERANK_MODEL={model_cfgs['rerank'].model_name} CASES={len(cases)}"
        )
        print(f"{'mode':<18} {'R@1':>7} {'R@3':>7} {'R@5':>7} {'MRR@5':>7} {'P50ms':>8} {'P95ms':>8}")
        for m in modes:
            s = stats[m]
            ms_sorted = sorted(s["ms"])
            p50 = statistics.median(ms_sorted)
            p95 = ms_sorted[min(len(ms_sorted) - 1, int(len(ms_sorted) * 0.95))]
            print(
                f"{m:<18} "
                f"{sum(s['r1'])/len(cases):>7.3f} "
                f"{sum(s['r3'])/len(cases):>7.3f} "
                f"{sum(s['r5'])/len(cases):>7.3f} "
                f"{sum(s['mrr'])/len(cases):>7.3f} "
                f"{p50:>8.1f} "
                f"{p95:>8.1f}"
            )
        for m in modes:
            print(f"MISS@5 [{m}]: {misses[m]}")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
