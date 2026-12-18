"""两段式权限过滤、权威分级重排与低置信度拒答门控（RAG 检索核心）。"""

from dataclasses import dataclass

from api.authz.openfga_client import VisibleContainers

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


@dataclass(frozen=True)
class RetrievalOutcome:
    chunks: list[CandidateChunk]
    top_score: float
    should_refuse: bool
    needs_query_rewrite: bool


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


def finalize_authorized_retrieval(
    coarse_candidates: list[CandidateChunk],
    *,
    batch_checked_doc_ids: set[str],
    top_k: int = 8,
    confidence_threshold: float = 0.70,
) -> RetrievalOutcome:
    """第二段：BatchCheck 精确裁决 + 权威层级加权（official 不静默降权）+ 拒答/改写门控。"""
    scored: list[tuple[float, CandidateChunk]] = []
    for c in coarse_candidates:
        if c.document_id not in batch_checked_doc_ids:
            continue
        boost = _AUTHORITY_BOOST.get(c.authority_tier, 1.0)
        # official 权威条目仅通过审核台处理，不因普通点踩静默降权
        penalty = 0.0 if c.authority_tier == "official" else max(0.0, min(0.5, c.downrank_penalty))
        final_score = max(0.0, c.base_score * boost - penalty)
        scored.append((final_score, c))

    scored.sort(key=lambda item: item[0], reverse=True)
    top_items = scored[:top_k]
    if not top_items:
        return RetrievalOutcome(
            chunks=[],
            top_score=0.0,
            should_refuse=True,
            needs_query_rewrite=True,
        )

    best_score = top_items[0][0]
    return RetrievalOutcome(
        chunks=[item[1] for item in top_items],
        top_score=best_score,
        should_refuse=best_score < confidence_threshold,
        needs_query_rewrite=best_score < confidence_threshold,
    )
