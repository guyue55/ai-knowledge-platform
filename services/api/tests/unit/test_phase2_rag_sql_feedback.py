"""Phase 2 两段式授权检索、权威分级、SQLGlot 只读租户门禁与反馈防刷单测。"""

import pytest
from fastapi.testclient import TestClient

from api.analytics.sql_guard import SQLSecurityError, validate_readonly_tenant_sql
from api.authz.openfga_client import VisibleContainers
from api.domains.feedback.router import (
    FeedbackService,
    FeedbackUser,
    get_feedback_service,
    get_feedback_user,
)
from api.main import app
from api.rag.retrieval import (
    CandidateChunk,
    coarse_filter_candidates,
    finalize_authorized_retrieval,
)


def test_two_stage_retrieval_covers_folder_subtree_and_authority_precedence() -> None:
    candidates = [
        # 其他租户 -> 必须剔除
        CandidateChunk("c0", "tenant_b", "doc_0", "proj_a", None, "跨租户", 0.99, "official"),
        # 父文件夹子树下的子文件夹文档 -> 粗筛必须覆盖
        CandidateChunk("c1", "tenant_a", "doc_child", "proj_priv", "fld_child", "子目录参考", 0.82, "reference"),
        # 正式制度文档（即使被误踩也不静默降权，且应排在同分参考卡前）
        CandidateChunk("c2", "tenant_a", "doc_sop", "proj_a", None, "官方制度", 0.80, "official", downrank_penalty=0.4),
        # 已作废版本 -> 必须剔除
        CandidateChunk("c3", "tenant_a", "doc_old", "proj_a", None, "旧版本", 0.95, "official", superseded_by="doc_sop"),
        # 粗筛命中但 BatchCheck 拒绝 -> 第二段必须拦截
        CandidateChunk("c4", "tenant_a", "doc_revoked", "proj_a", None, "已撤权", 0.96, "curated"),
    ]
    visible = VisibleContainers(
        project_ids=frozenset({"proj_a"}),
        folder_ids=frozenset({"fld_parent", "fld_child"}),
    )
    coarse = coarse_filter_candidates(candidates, tenant_id="tenant_a", visible=visible)
    assert {c.document_id for c in coarse} == {"doc_child", "doc_sop", "doc_revoked"}

    outcome = finalize_authorized_retrieval(
        coarse,
        batch_checked_doc_ids={"doc_child", "doc_sop"},
        confidence_threshold=0.70,
    )
    assert not outcome.should_refuse
    assert [c.document_id for c in outcome.chunks] == ["doc_sop", "doc_child"]


def test_retrieval_low_confidence_triggers_refusal_and_rewrite() -> None:
    c = CandidateChunk("c1", "tenant_a", "doc_1", "proj_a", None, "弱相关", 0.45, "reference")
    outcome = finalize_authorized_retrieval([c], batch_checked_doc_ids={"doc_1"}, confidence_threshold=0.70)
    assert outcome.should_refuse
    assert outcome.needs_query_rewrite


def test_sqlglot_guard_blocks_writes_or_bypass_and_dangerous_functions() -> None:
    allowed = {"analytics.ticket_metrics"}

    # 合法单租户只读统计通过
    ok = validate_readonly_tenant_sql(
        "SELECT category, COUNT(*) FROM analytics.ticket_metrics WHERE tenant_id = 't1' AND status = 'done' GROUP BY category",
        tenant_id="t1",
        allowed_tables=allowed,
    )
    assert "ticket_metrics" in ok

    # 1. 写操作拦截
    with pytest.raises(SQLSecurityError, match="only SELECT"):
        validate_readonly_tenant_sql("DELETE FROM analytics.ticket_metrics WHERE tenant_id = 't1'", tenant_id="t1")

    # 2. 多语句注入拦截
    with pytest.raises(SQLSecurityError, match="exactly one"):
        validate_readonly_tenant_sql(
            "SELECT 1 FROM analytics.ticket_metrics WHERE tenant_id = 't1'; DROP TABLE users;",
            tenant_id="t1",
        )

    # 3. OR 1=1 绕过租户隔离拦截
    with pytest.raises(SQLSecurityError, match="tenant_id isolation"):
        validate_readonly_tenant_sql(
            "SELECT * FROM analytics.ticket_metrics WHERE tenant_id = 't1' OR 1 = 1",
            tenant_id="t1",
            allowed_tables=allowed,
        )

    # 4. DuckDB 文件读取函数拦截
    with pytest.raises(SQLSecurityError, match="Forbidden SQL function"):
        validate_readonly_tenant_sql(
            "SELECT * FROM read_parquet('/etc/passwd') WHERE tenant_id = 't1'",
            tenant_id="t1",
        )

    # 5. 非白名单表拦截
    with pytest.raises(SQLSecurityError, match="Forbidden table"):
        validate_readonly_tenant_sql(
            "SELECT * FROM public.documents WHERE tenant_id = 't1'",
            tenant_id="t1",
            allowed_tables=allowed,
        )


def test_feedback_endpoint_enforces_trace_ownership_and_dedup() -> None:
    svc = FeedbackService()
    svc.register_trace("trace_1", "tenant_a", "alice")
    active = {"user": FeedbackUser("alice", "tenant_a")}

    app.dependency_overrides[get_feedback_service] = lambda: svc
    app.dependency_overrides[get_feedback_user] = lambda: active["user"]
    try:
        client = TestClient(app)
        # 本人首次投票成功
        assert client.post("/api/v1/feedback", json={"trace_id": "trace_1", "vote": "down"}).status_code == 201
        # 本人重复刷票 -> 409 拒绝
        assert client.post("/api/v1/feedback", json={"trace_id": "trace_1", "vote": "down"}).status_code == 409
        # 其他用户评价他人 Trace -> 403 拒绝
        active["user"] = FeedbackUser("bob", "tenant_a")
        assert client.post("/api/v1/feedback", json={"trace_id": "trace_1", "vote": "down"}).status_code == 403
    finally:
        app.dependency_overrides.clear()
