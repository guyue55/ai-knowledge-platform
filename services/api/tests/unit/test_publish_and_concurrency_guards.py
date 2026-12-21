"""P0/P1 发布规则、并发编辑乐观锁与历史会话撤权脱敏单元测试。"""

from __future__ import annotations

import pathlib
from typing import Any, Self

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.auth.jwt import VerifiedUser
from api.domains.reviews.router import (
    get_review_fga,
    get_review_session_factory,
    get_review_user,
)
from api.domains.reviews.router import router as reviews_router
from api.domains.workspace.router import (
    get_ws_fga,
    get_ws_pg_repo,
    get_ws_session_factory,
    get_ws_user,
)
from api.domains.workspace.router import router as workspace_router


class _FakeFGA:
    def __init__(self, *, editor_docs: set[str] | None = None, is_admin: bool = False) -> None:
        self.editor_docs = editor_docs or set()
        self.is_admin = is_admin

    async def check_relation(self, *, user_id: str, relation: str, object_ref: str) -> bool:
        if relation == "admin" and object_ref.startswith("tenant:"):
            return self.is_admin
        if relation == "editor" and object_ref.startswith("document:"):
            return object_ref.removeprefix("document:") in self.editor_docs
        return False


class _FakeReview:
    def __init__(self) -> None:
        self.id = "rev_1"
        self.tenant_id = "tenant_demo"
        self.document_id = "doc_1"
        self.candidate_generation = 2
        self.status = "pending"
        self.reviewer_id = None
        self.reviewed_at = None


class _NoopBegin:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *args: object) -> None:
        return None


class _FakeReviewSession:
    def __init__(self, rev: _FakeReview) -> None:
        self.rev = rev
        self.added: list[Any] = []

    def begin(self) -> _NoopBegin:
        return _NoopBegin()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    async def execute(self, *args: object, **kwargs: object) -> None:
        return None

    async def get(self, model: Any, key: str, with_for_update: bool = False) -> Any:
        return self.rev if key == self.rev.id else None

    def add(self, obj: Any) -> None:
        self.added.append(obj)


class _FakeSessionFactory:
    def __init__(self, session: Any) -> None:
        self.session = session

    def __call__(self) -> Any:
        return self.session


class _FakeDocResult:
    def __init__(self, row: dict[str, Any] | None) -> None:
        self._row = row

    def mappings(self) -> _FakeDocResult:
        return self

    def first(self) -> dict[str, Any] | None:
        return self._row


class _FakeWsSession:
    def __init__(self, row: dict[str, Any] | None) -> None:
        self.row = row

    def begin(self) -> _NoopBegin:
        return _NoopBegin()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    async def execute(self, stmt: Any, params: Any = None) -> _FakeDocResult:
        sql = str(stmt)
        if "set_config" in sql:
            return _FakeDocResult(None)
        return _FakeDocResult(self.row)


class _FakeRepo:
    def __init__(self) -> None:
        self.calls = 0

    async def upsert_and_index(self, **kwargs: Any) -> dict[str, Any]:
        self.calls += 1
        return {"document_id": "doc_1", "version": 2, "status": "indexed"}


def test_pg_repository_recall_blocks_pending_and_rejected_current_version() -> None:
    src = pathlib.Path("src/api/domains/ingest/pg_repository.py").read_text(encoding="utf-8")
    assert src.count("kr.status IN ('pending', 'rejected')") == 2
    assert src.count("kr.candidate_generation = d.current_version") == 2


def test_reject_review_returns_blocked_version_and_audits_generation() -> None:
    rev = _FakeReview()
    sess = _FakeReviewSession(rev)
    app = FastAPI()
    app.include_router(reviews_router)
    app.dependency_overrides[get_review_user] = lambda: VerifiedUser(
        user_id="alice", tenant_id="tenant_demo", subject="sub-alice"
    )
    app.dependency_overrides[get_review_fga] = lambda: _FakeFGA(editor_docs={"doc_1"})
    app.dependency_overrides[get_review_session_factory] = lambda: _FakeSessionFactory(sess)

    client = TestClient(app)
    resp = client.post("/api/v1/reviews/rev_1/reject")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "rejected"
    assert body["blocked_version"] == 2
    assert rev.status == "rejected"
    assert sess.added[0].detail["candidate_generation"] == 2


def test_non_admin_editor_cannot_escalate_authority_tier() -> None:
    row = {
        "id": "doc_1",
        "project_id": "proj_1",
        "folder_id": None,
        "authority_tier": "reference",
        "current_version": 1,
        "source_system": "web_workspace",
        "external_id": "ext_1",
        "provenance": {},
        "metadata": {},
    }
    repo = _FakeRepo()
    app = FastAPI()
    app.include_router(workspace_router)
    app.dependency_overrides[get_ws_user] = lambda: VerifiedUser(
        user_id="bob", tenant_id="tenant_demo", subject="sub-bob"
    )
    app.dependency_overrides[get_ws_fga] = lambda: _FakeFGA(editor_docs={"doc_1"}, is_admin=False)
    app.dependency_overrides[get_ws_session_factory] = lambda: _FakeSessionFactory(_FakeWsSession(row))
    app.dependency_overrides[get_ws_pg_repo] = lambda: repo

    client = TestClient(app)
    resp = client.patch(
        "/api/v1/workspace/documents/doc_1",
        json={"title": "标题", "content": "正文内容", "authority_tier": "official"},
    )
    assert resp.status_code == 403
    assert repo.calls == 0


def test_update_document_rejects_stale_expected_version_with_409() -> None:
    row = {
        "id": "doc_1",
        "project_id": "proj_1",
        "folder_id": None,
        "authority_tier": "reference",
        "current_version": 3,
        "source_system": "web_workspace",
        "external_id": "ext_1",
        "provenance": {},
        "metadata": {},
    }
    repo = _FakeRepo()
    app = FastAPI()
    app.include_router(workspace_router)
    app.dependency_overrides[get_ws_user] = lambda: VerifiedUser(
        user_id="alice", tenant_id="tenant_demo", subject="sub-alice"
    )
    app.dependency_overrides[get_ws_fga] = lambda: _FakeFGA(editor_docs={"doc_1"}, is_admin=True)
    app.dependency_overrides[get_ws_session_factory] = lambda: _FakeSessionFactory(_FakeWsSession(row))
    app.dependency_overrides[get_ws_pg_repo] = lambda: repo

    client = TestClient(app)
    resp = client.patch(
        "/api/v1/workspace/documents/doc_1",
        json={"title": "标题", "content": "旧稿内容", "expected_version": 2},
    )
    assert resp.status_code == 409
    assert "v3" in resp.json()["detail"]
    assert repo.calls == 0


def test_list_chat_messages_redacts_revoked_citations_and_content() -> None:
    from datetime import UTC, datetime

    from api.domains.qa.router import get_openfga_client, get_pg_repo, get_qa_user
    from api.domains.qa.router import router as qa_router

    class _FakeQaResult:
        def __init__(self, rows: list[dict[str, Any]] | None = None, owner: Any = None) -> None:
            self._rows = rows or []
            self._owner = owner

        def first(self) -> Any:
            return self._owner

        def mappings(self) -> Self:
            return self

        def all(self) -> list[dict[str, Any]]:
            return self._rows

    class _FakeQaSession:
        def begin(self) -> _NoopBegin:
            return _NoopBegin()

        async def __aenter__(self) -> Self:
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def execute(self, stmt: Any, params: Any = None) -> _FakeQaResult:
            sql = str(stmt)
            if "set_config" in sql:
                return _FakeQaResult()
            if "FROM public.chat_sessions" in sql:
                return _FakeQaResult(owner=("cs_1",))
            if "FROM public.documents d" in sql:
                assert "d.superseded_by IS NULL" in sql
                ids = list((params or {}).get("ids") or [])
                return _FakeQaResult(
                    rows=[
                        (doc_id, 2)
                        for doc_id in ids
                        if doc_id != "doc_deleted"
                    ]
                )
            if "FROM public.document_chunks" in sql:
                cids = list((params or {}).get("cids") or [])
                return _FakeQaResult(
                    rows=[
                        (cid, "doc_other" if cid == "chk_other_v2" else "doc_ok", 2 if cid in ("chk_v2", "chk_other_v2") else 1)
                        for cid in cids
                    ]
                )
            now = datetime.now(UTC)
            return _FakeQaResult(
                rows=[
                    {
                        "id": "m1",
                        "role": "assistant",
                        "content": "绝密方案正文",
                        "citations": [{"document_id": "doc_secret", "snippet": "secret"}],
                        "trace_id": "tr_1",
                        "meta": {"refused": False, "reasoning": "secret reasoning", "steps": [{"stage": "done", "label": "doc_secret"}]},
                        "created_at": now,
                    },
                    {
                        "id": "m2",
                        "role": "assistant",
                        "content": "混合引用正文",
                        "citations": [
                            {"document_id": "doc_ok", "document_version": 2, "chunk_id": "chk_v2", "snippet": "ok"},
                            {"document_id": "doc_secret", "snippet": "secret"},
                        ],
                        "trace_id": "tr_2",
                        "created_at": now,
                    },
                    {
                        "id": "m3",
                        "role": "assistant",
                        "content": "全授权正文",
                        "citations": [{"document_id": "doc_ok", "document_version": 2, "chunk_id": "chk_v2", "snippet": "ok"}],
                        "trace_id": "tr_3",
                        "meta": {"refused": False, "retrieval_ms": 5400, "elapsed_ms": 9400, "steps": [{"stage": "done", "label": "ok"}], "reasoning": "ok reasoning"},
                        "created_at": now,
                    },
                    {
                        "id": "m4",
                        "role": "assistant",
                        "content": "已下线文档正文",
                        "citations": [{"document_id": "doc_deleted", "snippet": "old"}],
                        "trace_id": "tr_4",
                        "created_at": now,
                    },
                    {
                        "id": "m5",
                        "role": "assistant",
                        "content": "旧版本被替代正文",
                        "citations": [
                            {"document_id": "doc_ok", "document_version": 1, "snippet": "v1"}
                        ],
                        "trace_id": "tr_5",
                        "created_at": now,
                    },
                    {
                        "id": "m6",
                        "role": "assistant",
                        "content": "当前版本匹配正文",
                        "citations": [
                            {"document_id": "doc_ok", "document_version": 2, "chunk_id": "chk_v2", "snippet": "v2"}
                        ],
                        "trace_id": "tr_6",
                        "created_at": now,
                    },
                    {
                        "id": "m7",
                        "role": "assistant",
                        "content": "旧引用经切片回溯有效正文",
                        "citations": [{"document_id": "doc_ok", "chunk_id": "chk_v2", "snippet": "v2"}],
                        "trace_id": "tr_7",
                        "created_at": now,
                    },
                    {
                        "id": "m8",
                        "role": "assistant",
                        "content": "无法确定版本的旧引用正文",
                        "citations": [{"document_id": "doc_ok", "snippet": "unknown"}],
                        "trace_id": "tr_8",
                        "created_at": now,
                    },
                    {
                        "id": "m9",
                        "role": "assistant",
                        "content": "跨文档伪造切片正文",
                        "citations": [{"document_id": "doc_ok", "chunk_id": "chk_other_v2", "snippet": "forged"}],
                        "trace_id": "tr_9",
                        "created_at": now,
                    },
                    {
                        "id": "m10",
                        "role": "assistant",
                        "content": "带当前版本但跨文档伪造切片正文",
                        "citations": [
                            {
                                "document_id": "doc_ok",
                                "document_version": 2,
                                "chunk_id": "chk_other_v2",
                                "snippet": "forged-with-ver",
                            }
                        ],
                        "trace_id": "tr_10",
                        "created_at": now,
                    },
                    {
                        "id": "m11",
                        "role": "assistant",
                        "content": "缺切片 ID 的正文",
                        "citations": [{"document_id": "doc_ok", "document_version": 2, "snippet": "no-chunk"}],
                        "trace_id": "tr_11",
                        "created_at": now,
                    },
                    {
                        "id": "m12",
                        "role": "assistant",
                        "content": "通用建议正文",
                        "citations": [],
                        "trace_id": "tr_12",
                        "meta": {
                            "answer_source": "general_fallback",
                            "suggested_docs": [
                                {"document_id": "doc_ok", "authority_tier": "reference", "snippet": "ok"},
                                {"document_id": "doc_secret", "authority_tier": "reference", "snippet": "secret"},
                            ],
                        },
                        "created_at": now,
                    },
                ]
            )

    class _FakeQaFGA:
        async def batch_check_documents(self, user_id: str, document_ids: list[str]) -> set[str]:
            return {d for d in document_ids if d in ("doc_ok", "doc_deleted")}

    class _FakeQaRepo:
        _session_factory = _FakeSessionFactory(_FakeQaSession())

    app = FastAPI()
    app.include_router(qa_router)
    app.dependency_overrides[get_qa_user] = lambda: VerifiedUser(
        user_id="bob", tenant_id="tenant_demo", subject="sub-bob"
    )
    app.dependency_overrides[get_pg_repo] = lambda: _FakeQaRepo()
    app.dependency_overrides[get_openfga_client] = lambda: _FakeQaFGA()

    client = TestClient(app)
    resp = client.get("/api/v1/qa/sessions/cs_1/messages")
    assert resp.status_code == 200
    msgs = resp.json()["messages"]
    assert msgs[0]["redacted"] is True
    assert msgs[0]["citations"] == []
    assert msgs[0]["meta"] == {}
    assert "绝密方案正文" not in msgs[0]["content"]
    # 部分引用被撤权也须整条遮蔽正文，避免已撤权内容经混合答案泄露
    assert msgs[1]["redacted"] is True
    assert "混合引用正文" not in msgs[1]["content"]
    assert [c["document_id"] for c in msgs[1]["citations"]] == ["doc_ok"]
    assert msgs[2]["redacted"] is False
    assert msgs[2]["content"] == "全授权正文"
    assert msgs[2]["meta"]["retrieval_ms"] == 5400
    assert msgs[2]["meta"]["reasoning"] == "ok reasoning"
    # 通用建议中的弱相关参考文档也必须过滤掉已撤权/下线文档
    assert msgs[11]["redacted"] is False
    assert [sd["document_id"] for sd in msgs[11]["meta"]["suggested_docs"]] == ["doc_ok"]
    # OpenFGA 仍允许但文档已下线/未发布时也必须整条遮蔽
    assert msgs[3]["redacted"] is True
    assert msgs[3]["citations"] == []
    assert "已下线文档正文" not in msgs[3]["content"]
    # 引用携带旧版本号且文档已升至 v2 时须整条遮蔽；版本匹配时正常回显
    assert msgs[4]["redacted"] is True
    assert "旧版本被替代正文" not in msgs[4]["content"]
    assert msgs[5]["redacted"] is False
    assert msgs[5]["content"] == "当前版本匹配正文"
    # 缺 document_version 的旧引用：可经 chunk_id 回溯到当前版本时保留，否则 fail-closed 遮蔽
    assert msgs[6]["redacted"] is False
    assert msgs[6]["content"] == "旧引用经切片回溯有效正文"
    assert msgs[7]["redacted"] is True
    assert "无法确定版本的旧引用正文" not in msgs[7]["content"]
    # chunk_id 属于其他文档时须 fail-closed 遮蔽，防止跨文档切片 ID 绕过版本校验
    assert msgs[8]["redacted"] is True
    assert "跨文档伪造切片正文" not in msgs[8]["content"]
    # 即使同时携带匹配的 document_version，只要 chunk_id 归属不符也必须遮蔽
    assert msgs[9]["redacted"] is True
    assert "带当前版本但跨文档伪造切片正文" not in msgs[9]["content"]
    # 缺少 chunk_id 时即使带当前版本号也必须 fail-closed 遮蔽
    assert msgs[10]["redacted"] is True
    assert "缺切片 ID 的正文" not in msgs[10]["content"]


def test_ready_endpoint_distinguishes_ok_and_degraded(monkeypatch: Any) -> None:
    from api.main import app as main_app

    # 缺数据库与 OpenFGA 配置时必须 fail-closed 返回 503
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("OPENFGA_API_URL", raising=False)
    monkeypatch.delenv("OPENFGA_STORE_ID", raising=False)
    monkeypatch.delenv("OPENFGA_MODEL_ID", raising=False)
    client = TestClient(main_app)
    r_unconf = client.get("/api/v1/ready")
    assert r_unconf.status_code == 503
    assert r_unconf.json()["status"] == "degraded"
    assert r_unconf.json()["checks"]["postgres"]["error"] == "unconfigured"
    assert r_unconf.json()["checks"]["openfga"]["error"] == "unconfigured"

    # 缺模型 ID、缺 PSK 或不可达时也必须返回 503
    monkeypatch.setenv("OPENFGA_API_URL", "http://127.0.0.1:1")
    monkeypatch.setenv("OPENFGA_STORE_ID", "store_test")
    monkeypatch.setenv("OPENFGA_MODEL_ID", "model_test")
    monkeypatch.delenv("OPENFGA_PRESHARED_KEYS", raising=False)
    r_no_psk = client.get("/api/v1/ready")
    assert r_no_psk.status_code == 503
    assert r_no_psk.json()["checks"]["openfga"]["error"] == "unconfigured"

    monkeypatch.setenv("OPENFGA_PRESHARED_KEYS", "k1,k2")
    r_deg = client.get("/api/v1/ready")
    assert r_deg.status_code == 503
    assert r_deg.json()["status"] == "degraded"
    assert r_deg.json()["checks"]["openfga"]["ok"] is False


def test_openfga_write_document_tuples_is_idempotent() -> None:
    import asyncio
    import json

    import httpx

    from api.authz.openfga_client import OpenFGAAuthzClient

    captured: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={})

    client = OpenFGAAuthzClient(
        api_url="http://fga.test",
        store_id="store_1",
        authorization_model_id="model_1",
        preshared_key="secret",
        transport=httpx.MockTransport(handler),
    )
    asyncio.run(
        client.write_document_tuples(
            document_id="doc_1", project_id="proj_1", folder_id="fld_1"
        )
    )
    assert len(captured) == 1
    assert captured[0]["writes"]["on_duplicate"] == "ignore"
    assert len(captured[0]["writes"]["tuple_keys"]) == 2


def test_openfga_sync_document_tuples_reconciles_stale_folder() -> None:
    import asyncio
    import json

    import httpx

    from api.authz.openfga_client import OpenFGAAuthzClient

    calls: list[tuple[str, dict[str, Any]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        calls.append((request.url.path, body))
        if request.url.path.endswith("/read"):
            rel = body["tuple_key"]["relation"]
            if rel == "project":
                return httpx.Response(
                    200,
                    json={"tuples": [{"key": {"user": "project:proj_1", "relation": "project", "object": "document:doc_1"}}]},
                )
            return httpx.Response(
                200,
                json={"tuples": [{"key": {"user": "folder:fld_old", "relation": "folder", "object": "document:doc_1"}}]},
            )
        return httpx.Response(200, json={})

    client = OpenFGAAuthzClient(
        api_url="http://fga.test",
        store_id="store_1",
        authorization_model_id="model_1",
        preshared_key="secret",
        transport=httpx.MockTransport(handler),
    )
    asyncio.run(
        client.sync_document_tuples(
            document_id="doc_1", project_id="proj_1", folder_id="fld_new"
        )
    )
    write_body = next(b for p, b in calls if p.endswith("/write"))
    assert write_body["deletes"]["tuple_keys"] == [
        {"user": "folder:fld_old", "relation": "folder", "object": "document:doc_1"}
    ]
    assert write_body["deletes"]["on_missing"] == "ignore"
    assert write_body["writes"]["tuple_keys"] == [
        {"user": "folder:fld_new", "relation": "folder", "object": "document:doc_1"}
    ]
    assert write_body["writes"]["on_duplicate"] == "ignore"


def test_acl_migration_rejects_stale_concurrent_caller_and_syncs_latest() -> None:
    from api.auth.credentials import IngestCredential
    from api.domains.ingest.router import (
        get_ingest_credential,
        get_optional_live_fga,
        get_optional_live_repo,
    )
    from api.domains.ingest.router import router as ingest_router

    synced: list[tuple[str, str, str | None]] = []

    class _FakeAclRepo:
        async def update_document_acl(self, **kwargs: Any) -> dict[str, Any]:
            return {
                "document_id": "doc_1",
                "old_project_id": "proj_1",
                "old_folder_id": "fld_init",
                "project_id": kwargs["project_id"],
                "folder_id": kwargs["folder_id"],
            }

        async def get_document_location(self, *, tenant_id: str, document_id: str) -> tuple[str, str | None]:
            # 模拟并发迁移 B 已在 PG 提交到 fld_b
            return ("proj_1", "fld_b")

    class _FakeAclFga:
        async def sync_document_tuples(
            self, *, document_id: str, project_id: str, folder_id: str | None
        ) -> None:
            synced.append((document_id, project_id, folder_id))

    app = FastAPI()
    app.include_router(ingest_router)
    app.dependency_overrides[get_ingest_credential] = lambda: IngestCredential(
        credential_id="cred_1",
        tenant_id="tenant_demo",
        allowed_source_systems=frozenset({"src"}),
        allowed_project_ids=frozenset({"proj_1"}),
        allowed_actions=frozenset({"upsert", "delete", "update_acl"}),
    )
    app.dependency_overrides[get_optional_live_repo] = lambda: _FakeAclRepo()
    app.dependency_overrides[get_optional_live_fga] = lambda: _FakeAclFga()

    client = TestClient(app)
    resp = client.put(
        "/api/v1/ingest/src/ext_1/acl",
        json={"project_id": "proj_1", "folder_id": "fld_a"},
    )
    assert resp.status_code == 409
    # 已被更新迁移超车的旧请求绝不能执行任何迟到 OpenFGA 补偿写回（避免三请求并发时把 C 覆盖回 B）
    assert synced == []


def test_model_client_responses_history_and_terminal_states(monkeypatch: Any) -> None:
    import asyncio

    import httpx

    from api.rag.model_client import stream_grounded_events
    from api.rag.model_config import ResolvedModelConfig

    captured_payloads: list[dict[str, Any]] = []

    class _MockAsyncClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> Self:
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def post(self, url: str, headers: Any = None, json: Any = None) -> httpx.Response:
            captured_payloads.append({"url": url, "json": json})
            req = httpx.Request("POST", url)
            if url.endswith("/responses"):
                return httpx.Response(200, json={"status": "incomplete", "output_text": "半截响应"}, request=req)
            if url.endswith("/messages"):
                return httpx.Response(
                    200,
                    json={"stop_reason": "max_tokens", "content": [{"type": "text", "text": "半截Claude"}]},
                    request=req,
                )
            return httpx.Response(500, request=req)

        def stream(self, method: str, url: str, headers: Any = None, json: Any = None) -> Any:
            return _MockStreamResp(url)

    class _MockStreamResp:
        def __init__(self, url: str) -> None:
            self._url = url

        async def __aenter__(self) -> Self:
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        def raise_for_status(self) -> None:
            return None

        async def aiter_lines(self) -> Any:
            if "reasoning-only" in self._url:
                yield 'data: {"choices":[{"delta":{"reasoning_content":"思考中"},"finish_reason":null}]}'
                yield "data: [DONE]"
            else:
                # 模拟输出部分正文后无终止帧直接 EOF
                yield 'data: {"choices":[{"delta":{"content":"半截正文"},"finish_reason":null}]}'

    monkeypatch.setattr(httpx, "AsyncClient", _MockAsyncClient)
    cits = [{"authority_tier": "official", "snippet": "证据内容"}]
    hist = [{"role": "user", "content": "上一问"}, {"role": "assistant", "content": "上一答"}]

    async def _collect(cfg: ResolvedModelConfig) -> list[tuple[str, str, str]]:
        return [e async for e in stream_grounded_events(question="继续", citations=cits, history=hist, config=cfg)]

    ev_resp = asyncio.run(
        _collect(
            ResolvedModelConfig(
                model_type="llm",
                provider="openai_responses",
                base_url="http://m.test",
                model_name="gpt-x",
                api_key="k",
                dimensions=None,
                enabled=True,
                source="db",
            )
        )
    )
    assert any(e[0] == "truncated" for e in ev_resp)
    resp_input = captured_payloads[0]["json"]["input"]
    assert isinstance(resp_input, list) and len(resp_input) == 3
    assert resp_input[0]["content"] == "上一问" and resp_input[1]["content"] == "上一答"

    ev_anth = asyncio.run(
        _collect(
            ResolvedModelConfig(
                model_type="llm",
                provider="anthropic",
                base_url="http://m.test",
                model_name="claude-x",
                api_key="k",
                dimensions=None,
                enabled=True,
                source="db",
            )
        )
    )
    assert any(e[0] == "truncated" for e in ev_anth)

    ev_eof = asyncio.run(
        _collect(
            ResolvedModelConfig(
                model_type="llm",
                provider="openai_compat",
                base_url="http://eof.test",
                model_name="gpt-x",
                api_key="k",
                dimensions=None,
                enabled=True,
                source="db",
            )
        )
    )
    assert any(e[0] == "truncated" and e[1] == "eof" for e in ev_eof)

    ev_reason = asyncio.run(
        _collect(
            ResolvedModelConfig(
                model_type="llm",
                provider="openai_compat",
                base_url="http://reasoning-only.test",
                model_name="r1",
                api_key="k",
                dimensions=None,
                enabled=True,
                source="db",
            )
        )
    )
    assert any(e[0] == "empty" and e[1] == "no_content" for e in ev_reason)
