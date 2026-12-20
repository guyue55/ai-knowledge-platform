"""批次 A 单元测试：SSE 流式问答协议、拒答流、项目成员权限治理边界。"""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.auth.jwt import VerifiedUser
from api.domains.governance.router import (
    get_gov_fga,
    get_gov_session_factory,
    get_gov_user,
)
from api.domains.governance.router import router as governance_router
from api.domains.qa.router import (
    QAUser,
    get_openfga_client,
    get_pg_repo,
    get_qa_user,
)
from api.domains.qa.router import router as qa_router
from api.rag.retrieval import CandidateChunk


class _FakeVisible:
    project_ids = frozenset({"proj_1"})
    folder_ids = frozenset()


class _FakeFGA:
    def __init__(self, *, is_owner: bool = True, allowed_docs: set[str] | None = None) -> None:
        self._is_owner = is_owner
        self._allowed = allowed_docs if allowed_docs is not None else {"doc_1"}
        self.granted: list[tuple[str, str, str]] = []
        self.revoked: list[tuple[str, str, str]] = []

    async def list_visible_containers(self, user_id: str) -> _FakeVisible:
        return _FakeVisible()

    async def batch_check_documents(self, user_id: str, doc_ids: list[str]) -> set[str]:
        return set(doc_ids) & self._allowed

    async def check_relation(self, *, user_id: str, relation: str, object_ref: str) -> bool:
        if relation == "admin":
            return self._is_owner
        return True

    async def read_object_tuples(self, object_ref: str) -> list[dict[str, str]]:
        return [{"user_id": "alice", "relation": "admin"}]

    async def grant_relation(self, *, user_id: str, relation: str, object_ref: str) -> None:
        self.granted.append((user_id, relation, object_ref))

    async def revoke_relation(self, *, user_id: str, relation: str, object_ref: str) -> None:
        self.revoked.append((user_id, relation, object_ref))


class _FakeRepo:
    def __init__(self, chunks: list[CandidateChunk]) -> None:
        self._chunks = chunks

    async def search_chunks_pg_bigm(self, **kwargs) -> list[CandidateChunk]:
        return self._chunks


class _DummySession:
    async def execute(self, *args, **kwargs):
        return None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    def begin(self):
        return self


def test_qa_sse_stream_emits_meta_delta_done_and_refusal(monkeypatch) -> None:
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    app = FastAPI()
    app.include_router(qa_router)
    app.dependency_overrides[get_qa_user] = lambda: QAUser(user_id="alice", tenant_id="tenant_demo")
    app.dependency_overrides[get_openfga_client] = lambda: _FakeFGA()
    app.dependency_overrides[get_pg_repo] = lambda: _FakeRepo(
        [
            CandidateChunk(
                chunk_id="ck_1",
                tenant_id="tenant_demo",
                document_id="doc_1",
                project_id="proj_1",
                folder_id=None,
                content="排查 GKE 节点池次要 IP 范围不可见，先检查共享 VPC 子网权限。",
                authority_tier="curated",
                base_score=0.88,
                source_url="https://kb.local/doc_1",
            )
        ]
    )
    client = TestClient(app)
    resp = client.post("/api/v1/qa/stream", json={"question": "GKE 次要 IP 范围"})
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    body = resp.text
    assert "event: status" in body
    assert '"stage": "retrieving"' in body
    assert '"stage": "generating"' in body
    assert '"duration_ms"' in body
    assert '"sources"' in body
    assert "doc_1" in body
    assert '"retrieval_ms"' in body
    assert "event: meta" in body
    assert "event: delta" in body
    assert "event: done" in body
    assert "grounded-excerpt-fallback" in body

    # 无授权文档命中时走安全拒答流
    app.dependency_overrides[get_openfga_client] = lambda: _FakeFGA(allowed_docs=set())
    refusal = client.post("/api/v1/qa/stream", json={"question": "任意问题"})
    assert refusal.status_code == 200
    assert '"stage": "refused"' in refusal.text
    assert '"refused": true' in refusal.text
    assert "policy-refusal" in refusal.text


def test_governance_only_owner_can_grant_and_cannot_self_revoke_owner() -> None:
    app = FastAPI()
    app.include_router(governance_router)
    app.dependency_overrides[get_gov_user] = lambda: VerifiedUser(
        user_id="alice", tenant_id="tenant_demo", subject="sub-alice"
    )
    app.dependency_overrides[get_gov_session_factory] = lambda: (lambda: _DummySession())

    # 非 owner 禁止授权
    app.dependency_overrides[get_gov_fga] = lambda: _FakeFGA(is_owner=False)
    client = TestClient(app)
    forbidden = client.post(
        "/api/v1/governance/projects/proj_1/members",
        json={"target_user_id": "bob", "relation": "viewer"},
    )
    assert forbidden.status_code == 403

    # owner 可以授权，但禁止撤销自己的 owner 身份
    fga = _FakeFGA(is_owner=True)
    app.dependency_overrides[get_gov_fga] = lambda: fga
    ok = client.post(
        "/api/v1/governance/projects/proj_1/members",
        json={"target_user_id": "bob", "relation": "viewer"},
    )
    assert ok.status_code == 201
    assert fga.granted == [("bob", "viewer", "project:proj_1")]

    self_revoke = client.delete(
        "/api/v1/governance/projects/proj_1/members",
        params={"target_user_id": "alice", "relation": "admin"},
    )
    assert self_revoke.status_code == 400


def test_query_rewrite_strips_chinese_question_noise() -> None:
    from api.domains.qa.router import rewrite_query_for_recall

    rewritten = rewrite_query_for_recall("Compute Engine 两台 VM 无法登录该如何定位？")
    assert "Compute" in rewritten
    assert "VM" in rewritten
    assert "该如何定位" not in rewritten


def test_workspace_ingest_file_rejects_disallowed_extension_and_accepts_markdown() -> None:
    from api.domains.workspace.router import (
        get_ws_fga,
        get_ws_pg_repo,
        get_ws_session_factory,
        get_ws_user,
    )
    from api.domains.workspace.router import router as workspace_router

    class _StubWriteRepo:
        async def upsert_and_index(self, **kwargs):
            return {
                "status": kwargs["prepared_status"],
                "job_id": "job_file_1",
                "document_id": "doc_file_1",
                "generation": 1,
                "chunk_count": len(kwargs["prepared_chunks"]),
            }

    class _StubWriteFGA(_FakeFGA):
        async def write_document_tuples(self, **kwargs):
            return None

    app = FastAPI()
    app.include_router(workspace_router)
    app.dependency_overrides[get_ws_user] = lambda: VerifiedUser(
        user_id="alice", tenant_id="tenant_demo", subject="sub-alice"
    )
    app.dependency_overrides[get_ws_pg_repo] = lambda: _StubWriteRepo()
    app.dependency_overrides[get_ws_fga] = lambda: _StubWriteFGA()
    app.dependency_overrides[get_ws_session_factory] = lambda: object()
    client = TestClient(app)

    bad = client.post(
        "/api/v1/workspace/ingest-file",
        data={"project_id": "proj_1", "ingest_mode": "raw"},
        files={"file": ("malware.exe", b"MZ...", "application/octet-stream")},
    )
    assert bad.status_code == 400

    good = client.post(
        "/api/v1/workspace/ingest-file",
        data={"project_id": "proj_1", "ingest_mode": "raw"},
        files={"file": ("runbook.md", "# 排障手册\n检查连接池状态。".encode(), "text/markdown")},
    )
    assert good.status_code == 201
    assert good.json()["status"] == "indexed"
    assert good.json()["filename"] == "runbook.md"


def test_openfga_replace_document_tuples_deletes_old_and_writes_new() -> None:
    import asyncio
    import json

    import httpx

    from api.authz.openfga_client import OpenFGAAuthzClient

    captured: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content.decode()))
        return httpx.Response(200, json={})

    client = OpenFGAAuthzClient(
        api_url="http://openfga.test",
        store_id="store_1",
        authorization_model_id="model_1",
        preshared_key="secret",
        transport=httpx.MockTransport(handler),
    )
    asyncio.run(
        client.replace_document_tuples(
            document_id="doc_9",
            old_project_id="proj_old",
            old_folder_id="fld_old",
            new_project_id="proj_new",
            new_folder_id="fld_new",
        )
    )
    assert len(captured) == 1
    body = captured[0]
    assert body["authorization_model_id"] == "model_1"
    assert {"user": "project:proj_old", "relation": "project", "object": "document:doc_9"} in body["deletes"]["tuple_keys"]
    assert {"user": "folder:fld_old", "relation": "folder", "object": "document:doc_9"} in body["deletes"]["tuple_keys"]
    assert {"user": "project:proj_new", "relation": "project", "object": "document:doc_9"} in body["writes"]["tuple_keys"]
    assert {"user": "folder:fld_new", "relation": "folder", "object": "document:doc_9"} in body["writes"]["tuple_keys"]


def test_rrf_fuse_and_mmr_diversity_and_rerank_fusion() -> None:
    from api.rag.retrieval import (
        CandidateChunk,
        finalize_authorized_retrieval,
        rrf_fuse,
    )

    c1 = CandidateChunk("c1", "t1", "d1", "p1", None, "GKE 节点池次要 IP 范围排障步骤", 0.65)
    c2 = CandidateChunk("c2", "t1", "d2", "p1", None, "GKE 节点池次要 IP 范围排障步骤 重复版本", 0.64)
    c3 = CandidateChunk("c3", "t1", "d3", "p1", None, "Cloud SQL 导出权限与角色配置手册", 0.62)

    fused = rrf_fuse([c1, c3], [c3, c2], limit=5)
    assert fused[0].chunk_id == "c3"

    outcome = finalize_authorized_retrieval(
        [c1, c2, c3],
        batch_checked_doc_ids={"d1", "d2", "d3"},
        top_k=2,
        confidence_threshold=0.5,
        rerank_scores={"c1": 0.90, "c2": 0.88, "c3": 0.85},
        enable_mmr=True,
    )
    assert not outcome.should_refuse
    assert [c.chunk_id for c in outcome.chunks] == ["c1", "c3"]


def test_storage_uri_enforces_tenant_prefix_and_extracts_object() -> None:
    import asyncio

    import httpx
    import pytest

    from api.domains.ingest.object_reader import (
        fetch_and_extract_storage_uri,
        validate_tenant_storage_uri,
    )

    with pytest.raises(PermissionError):
        validate_tenant_storage_uri("tenant_demo", "s3://documents/other_tenant/secret.md")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("Authorization", "").startswith("AWS4-HMAC-SHA256")
        return httpx.Response(200, content="# 远端对象\n从 RustFS 正常拉取。".encode())

    text = asyncio.run(
        fetch_and_extract_storage_uri(
            tenant_id="tenant_demo",
            storage_uri="s3://documents/tenant_demo/runbook.md",
            transport=httpx.MockTransport(handler),
        )
    )
    assert "从 RustFS 正常拉取" in text


def test_build_l0_l1_layers_produces_compact_abstract_and_outline() -> None:
    from api.rag.layer_summary import build_l0_l1_layers

    l0, l1 = build_l0_l1_layers(
        "PgBouncer 排障手册",
        [
            ("c1", "连接池配置", "设置 pool_mode=transaction 并开启 pool_pre_ping=True。"),
            ("c2", "预备语句", "asyncpg 必须关闭 statement_cache_size=0。"),
        ],
    )
    assert "PgBouncer 排障手册" in l0 and len(l0) <= 180
    assert "## 章节概览 (L1)" in l1 and "连接池配置" in l1 and "预备语句" in l1
