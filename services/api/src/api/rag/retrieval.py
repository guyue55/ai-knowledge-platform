"""两段式权限过滤、权威分级重排与低置信度拒答门控（RAG 检索核心）。"""

import re
from dataclasses import dataclass, field, replace

from api.authz.openfga_client import VisibleContainers

_TOKEN_RE = re.compile(r"[a-z0-9]+|[\u4e00-\u9fff]{1,2}")

_AUTHORITY_BOOST: dict[str, float] = {
    "official": 1.15,
    "curated": 1.05,
    "reference": 1.00,
}


@dataclass(frozen=True)
class CandidateChunk:
    chunk_id: str
    tenant_id: str
    document_id: str
    project_id: str
    folder_id: str | None
    content: str
    base_score: float
    authority_tier: str = "reference"
    status: str = "active"
    superseded_by: str | None = None
    downrank_penalty: float = 0.0
    source_url: str = ""
    document_version: int = 1


@dataclass(frozen=True)
class RetrievalOutcome:
    chunks: list[CandidateChunk]
    top_score: float
    should_refuse: bool
    needs_query_rewrite: bool
    chunk_scores: dict[str, float] = field(default_factory=dict)


def coarse_filter_candidates(
    candidates: list[CandidateChunk],
    *,
    tenant_id: str,
    visible: VisibleContainers,
) -> list[CandidateChunk]:
    """第一段：强制租户隔离 + 容器粗筛（同时覆盖可见 project 与可继承 folder 子树）+ 仅生效版本。"""
    matched: list[CandidateChunk] = []
    for c in candidates:
        if c.tenant_id != tenant_id:
            continue
        if c.status != "active" or c.superseded_by is not None:
            continue
        in_project = c.project_id in visible.project_ids
        in_folder = c.folder_id is not None and c.folder_id in visible.folder_ids
        if in_project or in_folder:
            matched.append(c)
    return matched


def rrf_fuse(
    lexical_chunks: list[CandidateChunk],
    vector_chunks: list[CandidateChunk],
    *,
    k: int = 60,
    lexical_weight: float = 0.45,
    vector_weight: float = 0.55,
    limit: int = 30,
) -> list[CandidateChunk]:
    """将词法召回与纯向量 HNSW 召回按 RRF 融合排序，并保留真实最高相关度供置信度门控使用。"""
    if not lexical_chunks and not vector_chunks:
        return []

    by_id: dict[str, CandidateChunk] = {}
    rrf_scores: dict[str, float] = {}
    max_raw: dict[str, float] = {}

    for rank, c in enumerate(lexical_chunks, start=1):
        by_id.setdefault(c.chunk_id, c)
        rrf_scores[c.chunk_id] = rrf_scores.get(c.chunk_id, 0.0) + lexical_weight / (k + rank)
        max_raw[c.chunk_id] = max(max_raw.get(c.chunk_id, 0.0), c.base_score)

    for rank, c in enumerate(vector_chunks, start=1):
        by_id.setdefault(c.chunk_id, c)
        rrf_scores[c.chunk_id] = rrf_scores.get(c.chunk_id, 0.0) + vector_weight / (k + rank)
        max_raw[c.chunk_id] = max(max_raw.get(c.chunk_id, 0.0), c.base_score)

    ordered_ids = sorted(
        by_id.keys(),
        key=lambda cid: (rrf_scores[cid], max_raw[cid]),
        reverse=True,
    )[:limit]
    return [replace(by_id[cid], base_score=max_raw[cid]) for cid in ordered_ids]


def _jaccard_similarity(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    union = len(a | b)
    return inter / union if union else 0.0


def mmr_select(
    scored_items: list[tuple[float, CandidateChunk]],
    *,
    top_k: int,
    lambda_param: float = 0.7,
) -> list[tuple[float, CandidateChunk]]:
    """最大边际相关性（MMR）去重：在保持相关度的同时抑制高度重复片段扎堆。"""
    if len(scored_items) <= 1 or top_k <= 1:
        return scored_items[:top_k]

    token_sets = [set(_TOKEN_RE.findall(c.content.lower()[:1200])) for _, c in scored_items]
    selected_indices: list[int] = [0]
    remaining = list(range(1, len(scored_items)))

    while remaining and len(selected_indices) < top_k:
        best_idx = remaining[0]
        best_mmr = -1e9
        for idx in remaining:
            rel = scored_items[idx][0]
            max_sim = max(_jaccard_similarity(token_sets[idx], token_sets[s]) for s in selected_indices)
            mmr_val = lambda_param * rel - (1.0 - lambda_param) * max_sim
            if mmr_val > best_mmr:
                best_mmr = mmr_val
                best_idx = idx
        selected_indices.append(best_idx)
        remaining.remove(best_idx)

    return [scored_items[idx] for idx in selected_indices]


def finalize_authorized_retrieval(
    coarse_candidates: list[CandidateChunk],
    *,
    batch_checked_doc_ids: set[str],
    top_k: int = 8,
    confidence_threshold: float = 0.70,
    rerank_scores: dict[str, float] | None = None,
    enable_mmr: bool = True,
) -> RetrievalOutcome:
    """第二段：BatchCheck 精确裁决 + 可选 Rerank 融合 + 权威层级加权 + MMR 去重 + 拒答/改写门控。"""
    scored: list[tuple[float, CandidateChunk]] = []
    for c in coarse_candidates:
        if c.document_id not in batch_checked_doc_ids:
            continue
        base = c.base_score
        if rerank_scores and c.chunk_id in rerank_scores:
            base = max(0.0, min(1.0, 0.6 * rerank_scores[c.chunk_id] + 0.4 * base))
        boost = _AUTHORITY_BOOST.get(c.authority_tier, 1.0)
        # official 权威条目仅通过审核台处理，不因普通点踩静默降权
        penalty = 0.0 if c.authority_tier == "official" else max(0.0, min(0.5, c.downrank_penalty))
        final_score = max(0.0, base * boost - penalty)
        scored.append((final_score, c))

    scored.sort(key=lambda item: item[0], reverse=True)
    top_items = mmr_select(scored, top_k=top_k) if enable_mmr else scored[:top_k]
    if not top_items:
        return RetrievalOutcome(
            chunks=[],
            top_score=0.0,
            should_refuse=True,
            needs_query_rewrite=True,
        )

    best_score = top_items[0][0]
    should_refuse = best_score < confidence_threshold
    # 防止单一高分命中夹带零分无关引用进入最终回答
    citation_floor = min(confidence_threshold, max(0.05, best_score * 0.2))
    filtered_chunks = (
        [item[1] for item in top_items if item[0] >= citation_floor] if not should_refuse else [item[1] for item in top_items]
    )
    chunk_scores = {item[1].chunk_id: item[0] for item in top_items}
    return RetrievalOutcome(
        chunks=filtered_chunks,
        top_score=best_score,
        should_refuse=should_refuse,
        needs_query_rewrite=should_refuse,
        chunk_scores=chunk_scores,
    )
