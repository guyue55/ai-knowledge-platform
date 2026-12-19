"""Batch 1 安全与正确性审查反例回归测试。"""

import importlib.util
import pathlib
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from api.domains.governance.router import _is_idempotent_fga_write_error
from api.rag.model_client import rerank_documents
from api.rag.model_config import ResolvedModelConfig


def _http_400(body: str) -> httpx.HTTPStatusError:
    req = httpx.Request("POST", "http://openfga:8080/stores/s/write")
    resp = httpx.Response(400, text=body, request=req)
    return httpx.HTTPStatusError("400", request=req, response=resp)


def test_governance_fga_400_only_ignores_idempotent_errors() -> None:
    assert _is_idempotent_fga_write_error(_http_400("cannot write a tuple which already exists"), is_grant=True)
    assert not _is_idempotent_fga_write_error(_http_400("invalid relation 'bogus'"), is_grant=True)
    assert _is_idempotent_fga_write_error(_http_400("cannot delete a tuple which does not exist"), is_grant=False)
    assert not _is_idempotent_fga_write_error(_http_400("validation error"), is_grant=False)


@pytest.mark.asyncio
async def test_rerank_empty_or_partial_response_returns_none_instead_of_zeros() -> None:
    cfg = ResolvedModelConfig(
        model_type="rerank",
        provider="rerank_http",
        base_url="http://127.0.0.1:11435",
        model_name="BAAI/bge-reranker-base",
        api_key="",
        dimensions=0,
        enabled=True,
        source="tenant_db",
    )

    for payload in [{"results": []}, {"results": [{"index": 0, "relevance_score": 0.9}]}]:
        mock_resp = MagicMock()
        mock_resp.raise_for_status.return_value = None
        mock_resp.json.return_value = payload
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.post.return_value = mock_resp
        with patch("api.rag.model_client.httpx.AsyncClient", return_value=mock_client):
            scores = await rerank_documents(query="q", documents=["d1", "d2"], config=cfg)
        assert scores is None


def test_keycloak_init_preserves_existing_https_redirects() -> None:
    script_path = pathlib.Path(__file__).resolve().parents[4] / "scripts" / "init-keycloak-realm.py"
    spec = importlib.util.spec_from_file_location("init_keycloak_realm", script_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    captured: dict = {}
    client = MagicMock()
    get_resp = MagicMock()
    get_resp.raise_for_status.return_value = None
    get_resp.json.return_value = [
        {
            "id": "cid-1",
            "redirectUris": ["https://kb.example.com/*"],
            "webOrigins": ["https://kb.example.com"],
        }
    ]
    client.get.return_value = get_resp

    def _put(_url: str, headers: dict, json: dict):
        captured["json"] = json
        r = MagicMock()
        r.raise_for_status.return_value = None
        return r

    client.put.side_effect = _put
    mod.ensure_spa_client(client, {"Authorization": "Bearer test"})
    assert "https://kb.example.com/*" in captured["json"]["redirectUris"]
    assert "http://localhost/*" in captured["json"]["redirectUris"]
    assert "https://kb.example.com" in captured["json"]["webOrigins"]
