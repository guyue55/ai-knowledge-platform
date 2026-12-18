"""可插拔模型接入客户端（支持 OpenAI 兼容 LLM/Embedding API 与零依赖本地确定性降级）。"""

import hashlib
import math
import os
import re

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
    *, question: str, citations: list[dict[str, str]]
) -> str:
    """优先调用配置的 OpenAI 兼容 LLM 基于已授权引用生成中文回答；未配置时保真输出引用摘要。"""
    base_url = os.environ.get("LLM_BASE_URL", "").strip()
    api_key = os.environ.get("LLM_API_KEY", "").strip()
    model = os.environ.get("LLM_MODEL", "gpt-4o-mini").strip()
    if base_url and api_key and citations:
        context_block = "\n\n".join(
            f"[{i + 1}] ({c.get('authority_tier', 'reference')}) {c.get('snippet', '')}"
            for i, c in enumerate(citations[:5])
        )
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                f"{base_url.rstrip('/')}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "model": model,
                    "temperature": 0.1,
                    "messages": [
                        {
                            "role": "system",
                            "content": "你是企业知识库助手。仅依据提供的已授权证据用中文简洁回答，不得编造未出现的内容，并在结论中标注引用编号 [1]。",
                        },
                        {
                            "role": "user",
                            "content": f"问题：{question}\n\n已授权证据：\n{context_block}",
                        },
                    ],
                },
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            if content:
                return content.strip()

    top = citations[0]
    return f"依据您有权访问的知识库记录（{top.get('authority_tier', 'reference')}）：\n{top.get('snippet', '')}"
