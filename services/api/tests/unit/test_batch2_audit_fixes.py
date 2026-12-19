"""Batch 2 权限、引用下限与脱敏回归测试。"""

from api.rag.retrieval import CandidateChunk, finalize_authorized_retrieval


def test_retrieval_filters_out_zero_score_unrelated_citations() -> None:
    high = CandidateChunk(
        chunk_id="c1",
        tenant_id="t1",
        document_id="d1",
        project_id="p1",
        folder_id=None,
        content="PgBouncer 连接池耗尽排查指南",
        base_score=0.9,
        authority_tier="official",
        status="active",
        superseded_by=None,
    )
    zero = CandidateChunk(
        chunk_id="c2",
        tenant_id="t1",
        document_id="d2",
        project_id="p1",
        folder_id=None,
        content="无关噪声文本",
        base_score=0.0,
        authority_tier="reference",
        status="active",
        superseded_by=None,
    )
    out = finalize_authorized_retrieval(
        [high, zero],
        batch_checked_doc_ids={"d1", "d2"},
        top_k=5,
        confidence_threshold=0.25,
    )
    assert not out.should_refuse
    assert [c.chunk_id for c in out.chunks] == ["c1"]
