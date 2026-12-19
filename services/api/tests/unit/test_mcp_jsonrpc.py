"""标准 MCP JSON-RPC 2.0 /mcp 入口生命周期单元测试。"""

import json
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.auth.jwt import VerifiedUser
from api.mcp.router import (
    discovery_router,
    get_mcp_fga,
    get_mcp_repo,
    get_mcp_user,
)
from api.rag.retrieval import CandidateChunk


class _FakeFGA:
    async def list_visible_containers(self, user_id: str):
        return SimpleNamespace(project_ids=frozenset({"p1"}), folder_ids=frozenset())

    async def batch_check_documents(self, user_id: str, doc_ids: list[str]) -> set[str]:
        return set(doc_ids)


class _FakeRepo:
    async def search_chunks_pg_bigm(self, **kwargs):
        return [
            CandidateChunk(
                tenant_id="tenant_demo",
                chunk_id="c1",
                document_id="d1",
                project_id="p1",
                folder_id=None,
                content="Cloud SQL 导出 login 与权限步骤说明",
                authority_tier="official",
                source_url="https://example.com/d1",
                base_score=0.82,
            )
        ]


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(discovery_router)
    app.dependency_overrides[get_mcp_user] = lambda: VerifiedUser(
        user_id="alice", tenant_id="tenant_demo", subject="sub_alice"
    )
    app.dependency_overrides[get_mcp_fga] = lambda: _FakeFGA()
    app.dependency_overrides[get_mcp_repo] = lambda: _FakeRepo()
    return TestClient(app)


def test_mcp_jsonrpc_lifecycle() -> None:
    client = _client()

    init_resp = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init_resp.status_code == 200
    assert init_resp.json()["result"]["protocolVersion"] == "2025-11-25"

    notif = client.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert notif.status_code == 202

    ping_resp = client.post("/mcp", json={"jsonrpc": "2.0", "id": 9, "method": "ping"})
    assert ping_resp.status_code == 200 and ping_resp.json()["result"] == {}

    tools_resp = client.post("/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert tools_resp.status_code == 200
    tools = tools_resp.json()["result"]["tools"]
    assert [t["name"] for t in tools] == ["search_knowledge", "list_projects", "get_document", "query_analytics"]
    assert "question" in tools[0]["inputSchema"]["properties"]
    assert "project_id" in tools[0]["inputSchema"]["properties"]

    call_resp = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "search_knowledge", "arguments": {"question": "Cloud SQL 导出", "top_k": 3}},
        },
    )
    assert call_resp.status_code == 200
    result = call_resp.json()["result"]
    assert result["isError"] is False
    parsed = json.loads(result["content"][0]["text"])
    assert parsed["refused"] is False
    assert parsed["citations"][0]["document_id"] == "d1"

    bad_args = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "search_knowledge",
                "arguments": {"question": "Cloud SQL", "tenant_id": "evil"},
            },
        },
    )
    assert bad_args.status_code == 200
    assert bad_args.json()["error"]["code"] == -32602

    unknown = client.post("/mcp", json={"jsonrpc": "2.0", "id": 5, "method": "foo/bar"})
    assert unknown.status_code == 200
    assert unknown.json()["error"]["code"] == -32601
