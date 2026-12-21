"""双模式问答（strict / hybrid）与弱命中授权文档引导单测。"""

import json
from types import SimpleNamespace
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.domains.qa import router as qa_router_mod
from api.domains.qa.router import (
    QAUser,
    get_openfga_client,
    get_pg_repo,
    get_qa_user,
    router,
)


def _chunk(doc_id: str, ver: int = 1, tier: str = "reference", content: str = "片段内容") -> Any:
    return SimpleNamespace(
        document_id=doc_id,
        document_version=ver,
        chunk_id=f"chk_{doc_id}_{ver}",
        authority_tier=tier,
        source_url="",
        content=content,
    )


def _make_app() -> FastAPI:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_qa_user] = lambda: QAUser(user_id="alice", tenant_id="tenant_demo")
    app.dependency_overrides[get_pg_repo] = lambda: SimpleNamespace(_session_factory=None)
    app.dependency_overrides[get_openfga_client] = lambda: SimpleNamespace()
    return app


def test_strict_mode_zero_hits_refuses_cleanly(monkeypatch: Any) -> None:
    async def fake_retrieve(**_: Any) -> Any:
        return SimpleNamespace(should_refuse=True, chunks=[], top_score=0.05)

    monkeypatch.setattr(qa_router_mod, "_retrieve_authorized", fake_retrieve)
    client = TestClient(_make_app())
    resp = client.post("/api/v1/qa/query", json={"question": "预测明年 Q4 股价"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["refused"] is True
    assert data["answer_source"] == "none"
    assert data["citations"] == []
    assert data["suggested_docs"] == []
    assert "AI 给出参考建议" in data["answer"]


def test_strict_mode_weak_hits_return_deduped_suggested_docs(monkeypatch: Any) -> None:
    async def fake_retrieve(**_: Any) -> Any:
        return SimpleNamespace(
            should_refuse=True,
            chunks=[
                _chunk("doc_a", 2, "curated", "文档 A 第一段"),
                _chunk("doc_a", 2, "curated", "文档 A 第二段"),
                _chunk("doc_b", 1, "reference", "文档 B 片段"),
            ],
            top_score=0.18,
        )

    monkeypatch.setattr(qa_router_mod, "_retrieve_authorized", fake_retrieve)
    client = TestClient(_make_app())
    resp = client.post("/api/v1/qa/query", json={"question": "模糊故障描述"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["refused"] is True
    assert data["answer_source"] == "none"
    assert data["citations"] == []
    assert [d["document_id"] for d in data["suggested_docs"]] == ["doc_a", "doc_b"]
    assert "2 篇可能相关的授权文档" in data["answer"]


def test_noise_query_skips_retrieval_immediately(monkeypatch: Any) -> None:
    """纯数字/无意义输入（如 6666）应直接跳过耗时检索，毫秒级返回引导提示。"""

    async def fail_if_called(**_: Any) -> Any:
        raise AssertionError("噪声输入不应触发检索")

    monkeypatch.setattr(qa_router_mod, "_retrieve_authorized", fail_if_called)
    client = TestClient(_make_app())
    resp = client.post("/api/v1/qa/query", json={"question": "6666", "answer_mode": "hybrid"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["refused"] is True
    assert data["answer_source"] == "none"
    assert data["model_used"] == "input-guard"
    assert data["suggested_docs"] == []


def test_per_chunk_score_filtering_drops_low_score_tail(monkeypatch: Any) -> None:
    """top_score 达标时，低于 0.15 的尾部切片也必须逐条剔除。"""

    async def fake_retrieve(**_: Any) -> Any:
        c1 = _chunk("doc_high", 1, "reference", "相关线索")
        c2 = _chunk("doc_low", 1, "reference", "无关尾噪声")
        return SimpleNamespace(
            should_refuse=True,
            chunks=[c1, c2],
            top_score=0.20,
            chunk_scores={c1.chunk_id: 0.20, c2.chunk_id: 0.03},
        )

    monkeypatch.setattr(qa_router_mod, "_retrieve_authorized", fake_retrieve)
    client = TestClient(_make_app())
    resp = client.post("/api/v1/qa/query", json={"question": "某业务异常"})
    assert resp.status_code == 200
    assert [d["document_id"] for d in resp.json()["suggested_docs"]] == ["doc_high"]


def test_strict_mode_low_noise_score_suppresses_suggested_docs(monkeypatch: Any) -> None:
    """即使绕过输入守卫，低分噪声（0.08）也不得硬塞无关授权文档。"""

    async def fake_retrieve(**_: Any) -> Any:
        return SimpleNamespace(
            should_refuse=True,
            chunks=[_chunk("doc_noise", 1, "reference", "无关噪声文档")],
            top_score=0.08,
        )

    monkeypatch.setattr(qa_router_mod, "_retrieve_authorized", fake_retrieve)
    client = TestClient(_make_app())
    resp = client.post("/api/v1/qa/query", json={"question": "完全无关词汇"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["refused"] is True
    assert data["suggested_docs"] == []


def test_hybrid_mode_uses_general_fallback_with_honest_source(monkeypatch: Any) -> None:
    async def fake_retrieve(**_: Any) -> Any:
        return SimpleNamespace(
            should_refuse=True,
            chunks=[_chunk("doc_hint", 1, "reference", "弱相关背景线索")],
            top_score=0.18,
        )

    async def fake_cfgs(**_: Any) -> dict[str, Any]:
        return {"llm": SimpleNamespace(enabled=True, base_url="http://mock")}

    async def fake_fallback(**kwargs: Any):
        assert kwargs["hints"][0]["document_id"] == "doc_hint"
        yield "delta", "以下内容来自通用模型知识，未经本企业知识库依据核实。", "mock-llm"

    monkeypatch.setattr(qa_router_mod, "_retrieve_authorized", fake_retrieve)
    monkeypatch.setattr(qa_router_mod, "load_tenant_model_configs", fake_cfgs)
    monkeypatch.setattr(qa_router_mod, "stream_general_fallback_events", fake_fallback)

    client = TestClient(_make_app())
    resp = client.post(
        "/api/v1/qa/query",
        json={"question": "Kubernetes Pending 常见排查思路", "answer_mode": "hybrid"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["refused"] is False
    assert data["answer_source"] == "general_fallback"
    assert data["citations"] == []
    assert [d["document_id"] for d in data["suggested_docs"]] == ["doc_hint"]
    assert data["model_used"] == "mock-llm"


def test_stream_hybrid_mode_emits_general_fallback_events(monkeypatch: Any) -> None:
    async def fake_retrieve(**_: Any) -> Any:
        return SimpleNamespace(should_refuse=True, chunks=[], top_score=0.05)

    async def fake_cfgs(**_: Any) -> dict[str, Any]:
        return {"llm": SimpleNamespace(enabled=True, base_url="http://mock")}

    async def fake_fallback(**_: Any):
        yield "delta", "通用排查建议正文", "mock-llm"

    monkeypatch.setattr(qa_router_mod, "_retrieve_authorized", fake_retrieve)
    monkeypatch.setattr(qa_router_mod, "load_tenant_model_configs", fake_cfgs)
    monkeypatch.setattr(qa_router_mod, "stream_general_fallback_events", fake_fallback)

    client = TestClient(_make_app())
    resp = client.post(
        "/api/v1/qa/stream",
        json={"question": "Pod CrashLoopBackOff 怎么查", "answer_mode": "hybrid"},
    )
    assert resp.status_code == 200
    events: list[tuple[str, dict[str, Any]]] = []
    for block in resp.text.strip().split("\n\n"):
        name = ""
        payload = ""
        for line in block.splitlines():
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                payload = line[5:].strip()
        if name and payload:
            events.append((name, json.loads(payload)))
    names = [n for n, _ in events]
    assert "status" in names and "meta" in names and "delta" in names and "done" in names
    meta = dict(events)["meta"]
    done = dict(events)["done"]
    assert meta["answer_source"] == "general_fallback"
    assert meta["refused"] is False
    assert meta["citations"] == []
    assert done["answer_source"] == "general_fallback"
    assert done["refused"] is False
