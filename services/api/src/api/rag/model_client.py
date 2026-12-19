"""可插拔模型接入客户端（支持 OpenAI 兼容 LLM/Embedding API 与零依赖本地确定性降级）。"""

import hashlib
import json
import math
import os
import re
from collections.abc import AsyncIterator

import httpx

EMBEDDING_DIM = 768
_TOKEN_RE = re.compile(r"[a-z0-9]+|[\u4e00-\u9fff]")


def hash_bigram_embed_768(text: str) -> list[float]:
    """确定性 768 维中英双语字符/词元哈希向量（无外部 API Key 时的 pgvector HNSW 降级实现）。

    shortcut: 无外部 Embedding API Key 时使用字符 2-gram 哈希向量支撑 pgvector 链路实测，配置 EMBEDDING_BASE_URL + EMBEDDING_API_KEY 后自动切换真实语义向量模型。
    """
    vec = [0.0] * EMBEDDING_DIM
    lowered = text.lower().strip()
    if not lowered:
        return vec
    tokens = _TOKEN_RE.findall(lowered)
    features: list[str] = list(tokens)
    for i in range(len(tokens) - 1):
        features.append(f"{tokens[i]}_{tokens[i + 1]}")
    for feat in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(digest[:4], "little") % EMBEDDING_DIM
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vec[idx] += sign

    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0.0:
        vec = [v / norm for v in vec]
    return vec


def format_pgvector(vec: list[float]) -> str:
    """将浮点列表序列化为 pgvector 字面量 '[0.1,0.2,...]'。"""
    return "[" + ",".join(f"{v:.6f}" for v in vec) + "]"


async def embed_text(text: str) -> tuple[list[float], str]:
    """优先调用配置的 OpenAI 兼容 Embedding API；未配置时降级为本地确定性 768 维向量。"""
    base_url = os.environ.get("EMBEDDING_BASE_URL", "").strip()
    api_key = os.environ.get("EMBEDDING_API_KEY", "").strip()
    model = os.environ.get("EMBEDDING_MODEL", "text-embedding-3-small").strip()
    if base_url and api_key:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{base_url.rstrip('/')}/embeddings",
                headers={"Authorization": f"Bearer {api_key}"},
                json={"model": model, "input": text[:4000], "dimensions": EMBEDDING_DIM},
            )
            resp.raise_for_status()
            vec = resp.json()["data"][0]["embedding"]
            if len(vec) == EMBEDDING_DIM:
                return [float(x) for x in vec], model
    return hash_bigram_embed_768(text), "local-bigram-hash-768"


async def synthesize_grounded_answer(
    *,
    question: str,
    citations: list[dict[str, str]],
    history: list[dict[str, str]] | None = None,
) -> tuple[str, str]:
    """优先调用配置的 OpenAI 兼容 LLM（支持免 Key 本地网关）基于已授权引用生成中文回答；异常时优雅降级。"""
    base_url = os.environ.get("LLM_BASE_URL", "").strip()
    api_key = os.environ.get("LLM_API_KEY", "").strip()
    model = os.environ.get("LLM_MODEL", "dsh-account/deepseek-flash").strip()
    if base_url and citations:
        context_block = "\n\n".join(
            f"[{i + 1}] ({c.get('authority_tier', 'reference')}) {c.get('snippet', '')}"
            for i, c in enumerate(citations[:5])
        )
        messages: list[dict[str, str]] = [
            {
                "role": "system",
                "content": (
                    "你是企业级 AI 知识库助手。请严格仅依据下方【已授权证据】用清晰简洁的中文分点回答，"
                    "严禁编造证据中未出现的内容，并在关键结论后标注引用编号如 [1]。"
                ),
            }
        ]
        if history:
            for msg in history[-4:]:
                role = msg.get("role")
                content = (msg.get("content") or "").strip()
                if role in {"user", "assistant"} and content:
                    messages.append({"role": role, "content": content[:600]})
        messages.append(
            {
                "role": "user",
                "content": f"当前问题：{question}\n\n【已授权证据】\n{context_block}",
            }
        )
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        try:
            async with httpx.AsyncClient(timeout=25.0) as client:
                resp = await client.post(
                    f"{base_url.rstrip('/')}/chat/completions",
                    headers=headers,
                    json={"model": model, "temperature": 0.1, "max_tokens": 800, "messages": messages},
                )
                resp.raise_for_status()
                content = resp.json()["choices"][0]["message"]["content"]
                if content and content.strip():
                    return content.strip(), model
        except (httpx.HTTPError, KeyError, IndexError, ValueError):
            pass

    top = citations[0]
    return (
        f"依据您有权访问的知识库记录（{top.get('authority_tier', 'reference')}）：\n{top.get('snippet', '')}",
        "grounded-excerpt-fallback",
    )


async def stream_grounded_answer(
    *,
    question: str,
    citations: list[dict[str, str]],
    history: list[dict[str, str]] | None = None,
) -> AsyncIterator[tuple[str, str]]:
    """逐分片流式生成中文回答，yield (delta_text, model_used)；无网关或异常时自动降级。"""
    base_url = os.environ.get("LLM_BASE_URL", "").strip()
    api_key = os.environ.get("LLM_API_KEY", "").strip()
    model = os.environ.get("LLM_MODEL", "dsh-account/deepseek-flash").strip()
    if base_url and citations:
        context_block = "\n\n".join(
            f"[{i + 1}] ({c.get('authority_tier', 'reference')}) {c.get('snippet', '')}"
            for i, c in enumerate(citations[:5])
        )
        messages: list[dict[str, str]] = [
            {
                "role": "system",
                "content": (
                    "你是企业级 AI 知识库助手。请严格仅依据下方【已授权证据】用清晰简洁的中文分点回答，"
                    "严禁编造证据中未出现的内容，并在关键结论后标注引用编号如 [1]。"
                ),
            }
        ]
        if history:
            for msg in history[-4:]:
                role = msg.get("role")
                content = (msg.get("content") or "").strip()
                if role in {"user", "assistant"} and content:
                    messages.append({"role": role, "content": content[:600]})
        messages.append(
            {
                "role": "user",
                "content": f"当前问题：{question}\n\n【已授权证据】\n{context_block}",
            }
        )
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        emitted = False
        try:
            async with (
                httpx.AsyncClient(timeout=40.0) as client,
                client.stream(
                    "POST",
                    f"{base_url.rstrip('/')}/chat/completions",
                    headers=headers,
                    json={
                        "model": model,
                        "temperature": 0.1,
                        "max_tokens": 800,
                        "stream": True,
                        "messages": messages,
                    },
                ) as resp,
            ):
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        break
                    try:
                        chunk = json.loads(payload)
                        delta = chunk["choices"][0].get("delta", {}).get("content")
                    except (ValueError, KeyError, IndexError):
                        continue
                    if delta:
                        emitted = True
                        yield delta, model
            if emitted:
                return
        except httpx.HTTPError:
            pass

    top = citations[0]
    fallback = f"依据您有权访问的知识库记录（{top.get('authority_tier', 'reference')}）：\n{top.get('snippet', '')}"
    yield fallback, "grounded-excerpt-fallback"


async def rerank_documents(
    *,
    query: str,
    documents: list[str],
) -> list[float] | None:
    """可选外部 Rerank 重排接口（兼容 TEI / Cohere / BGE / Qwen3-Reranker）；未配置或异常时返回 None 优雅降级。"""
    base_url = os.environ.get("RERANK_BASE_URL", "").strip()
    if not base_url or not documents:
        return None
    api_key = os.environ.get("RERANK_API_KEY", "").strip()
    model = os.environ.get("RERANK_MODEL", "Qwen3-Reranker-0.6B").strip()
    headers: dict[str, str] = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"{base_url.rstrip('/')}/rerank",
                headers=headers,
                json={"model": model, "query": query[:1000], "documents": [d[:2000] for d in documents]},
            )
            resp.raise_for_status()
            payload = resp.json()
            results = payload.get("results") or payload.get("data") or []
            scores = [0.0] * len(documents)
            for item in results:
                idx = item.get("index")
                score = item.get("relevance_score", item.get("score"))
                if isinstance(idx, int) and 0 <= idx < len(documents) and isinstance(score, int | float):
                    scores[idx] = max(0.0, min(1.0, float(score)))
            return scores
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        return None
