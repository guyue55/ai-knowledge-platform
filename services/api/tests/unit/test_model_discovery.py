"""模型列表自动发现与 Anthropic / HuggingFace TEI 协议单元测试。"""

import json

import httpx
import pytest

from api.rag.model_client import (
    discover_models,
    rerank_documents,
    synthesize_grounded_answer,
)
from api.rag.model_config import ResolvedModelConfig


@pytest.mark.asyncio
async def test_discover_models_openai_ollama_anthropic_and_404() -> None:
    def _openai_handler(req: httpx.Request) -> httpx.Response:
        assert str(req.url) == "http://127.0.0.1:10100/v1/models"
        assert req.headers.get("authorization") == "Bearer sk-abc"
        return httpx.Response(200, json={"data": [{"id": "deepseek-flash"}, {"id": "qwen3"}, {"id": "deepseek-flash"}]})

    res = await discover_models(
        provider="openai_compatible",
        base_url="http://127.0.0.1:10100/v1",
        api_key="sk-abc",
        transport=httpx.MockTransport(_openai_handler),
    )
    assert res["supported"] is True
    assert res["models"] == ["deepseek-flash", "qwen3"]

    def _ollama_handler(req: httpx.Request) -> httpx.Response:
        assert str(req.url) == "http://127.0.0.1:11434/api/tags"
        return httpx.Response(200, json={"models": [{"name": "qwen3:4b"}, {"name": "bge-m3"}]})

    res_ol = await discover_models(
        provider="ollama",
        base_url="http://127.0.0.1:11434/v1",
        api_key="",
        transport=httpx.MockTransport(_ollama_handler),
    )
    assert res_ol["supported"] is True
    assert res_ol["models"] == ["qwen3:4b", "bge-m3"]

    def _anth_handler(req: httpx.Request) -> httpx.Response:
        assert str(req.url) == "https://api.anthropic.com/v1/models"
        assert req.headers.get("x-api-key") == "sk-ant-123"
        assert req.headers.get("anthropic-version") == "2023-06-01"
        return httpx.Response(200, json={"data": [{"id": "claude-sonnet-4-20250514"}]})

    res_an = await discover_models(
        provider="anthropic",
        base_url="https://api.anthropic.com",
        api_key="sk-ant-123",
        transport=httpx.MockTransport(_anth_handler),
    )
    assert res_an["supported"] is True
    assert res_an["models"] == ["claude-sonnet-4-20250514"]

    res_404 = await discover_models(
        provider="rerank_http",
        base_url="http://127.0.0.1:11435",
        api_key="",
        transport=httpx.MockTransport(lambda req: httpx.Response(404)),
    )
    assert res_404["supported"] is False
    assert res_404["models"] == []


@pytest.mark.asyncio
async def test_tei_rerank_and_anthropic_synthesis_wire_format(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[dict] = []

    async def _fake_post(self, url, headers=None, json=None, **kwargs):
        captured.append({"url": str(url), "headers": dict(headers or {}), "json": json})
        if str(url).endswith("/rerank"):
            return httpx.Response(
                200,
                json=[{"index": 0, "score": 0.91}, {"index": 1, "score": 0.12}],
                request=httpx.Request("POST", url),
            )
        return httpx.Response(
            200,
            json={"content": [{"type": "text", "text": "Anthropic 测试回答 [1]"}]},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", _fake_post)

    tei_cfg = ResolvedModelConfig(
        model_type="rerank",
        provider="huggingface_tei",
        base_url="http://127.0.0.1:8088",
        model_name="BAAI/bge-reranker-large",
        api_key="",
        dimensions=0,
        enabled=True,
        source="tenant_db",
    )
    scores = await rerank_documents(query="超时排查", documents=["doc A", "doc B"], config=tei_cfg)
    assert scores == [0.91, 0.12]
    assert captured[0]["json"] == {"query": "超时排查", "texts": ["doc A", "doc B"]}

    anth_cfg = ResolvedModelConfig(
        model_type="llm",
        provider="anthropic",
        base_url="https://api.anthropic.com",
        model_name="claude-sonnet-4-20250514",
        api_key="sk-ant-key",
        dimensions=0,
        enabled=True,
        source="tenant_db",
    )
    text_out, used = await synthesize_grounded_answer(
        question="如何排查",
        citations=[{"authority_tier": "official", "snippet": "检查连接池"}],
        config=anth_cfg,
    )
    assert text_out == "Anthropic 测试回答 [1]"
    assert used == "claude-sonnet-4-20250514"
    assert captured[1]["url"] == "https://api.anthropic.com/v1/messages"
    assert captured[1]["headers"]["x-api-key"] == "sk-ant-key"
    assert json.dumps(captured[1]["json"])  # 确保可序列化


@pytest.mark.asyncio
async def test_openai_responses_wire_format(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[dict] = []

    async def _fake_post(self, url, headers=None, json=None, **kwargs):
        captured.append({"url": str(url), "headers": dict(headers or {}), "json": json})
        return httpx.Response(
            200,
            json={"output": [{"content": [{"type": "output_text", "text": "Responses 回答 [1]"}]}]},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", _fake_post)
    cfg = ResolvedModelConfig(
        model_type="llm",
        provider="openai_responses",
        base_url="https://api.openai.com/v1",
        model_name="gpt-5-mini",
        api_key="sk-resp-123",
        dimensions=0,
        enabled=True,
        source="tenant_db",
    )
    text_out, used = await synthesize_grounded_answer(
        question="怎么排查",
        citations=[{"authority_tier": "official", "snippet": "查看日志"}],
        config=cfg,
    )
    assert text_out == "Responses 回答 [1]"
    assert used == "gpt-5-mini"
    assert captured[0]["url"] == "https://api.openai.com/v1/responses"
    assert captured[0]["headers"]["Authorization"] == "Bearer sk-resp-123"
    assert "instructions" in captured[0]["json"] and "input" in captured[0]["json"]
