"""轻量级 ONNX Embedding + Reranker 一体化 HTTP 服务（兼容 OpenAI /v1/embeddings 与 Cohere/TEI /rerank）。"""

import math
import os
from functools import lru_cache
from typing import Any

from fastapi import FastAPI, HTTPException
from fastembed import TextEmbedding
from fastembed.rerank.cross_encoder import TextCrossEncoder
from pydantic import BaseModel, Field

DEFAULT_EMBED_MODEL = os.environ.get(
    "EMBEDDING_MODEL",
    "sentence-transformers/paraphrase-multilingual-mpnet-base-v2",
)
DEFAULT_RERANK_MODEL = os.environ.get(
    "RERANK_MODEL",
    "jinaai/jina-reranker-v2-base-multilingual",
)
CACHE_DIR = os.environ.get("FASTEMBED_CACHE_PATH", "/cache")

app = FastAPI(title="AI-KB Local ONNX Embedding & Reranker", version="0.2.0")


class EmbeddingRequest(BaseModel):
    model: str | None = None
    input: str | list[str]
    dimensions: int | None = None


class RerankRequest(BaseModel):
    model: str | None = None
    query: str = Field(min_length=1)
    documents: list[str] = Field(min_length=1)
    top_n: int | None = None


@lru_cache(maxsize=2)
def get_embedder(model_name: str) -> TextEmbedding:
    return TextEmbedding(model_name=model_name, cache_dir=CACHE_DIR)


@lru_cache(maxsize=2)
def get_reranker(model_name: str) -> TextCrossEncoder:
    return TextCrossEncoder(model_name=model_name, cache_dir=CACHE_DIR)


def _sigmoid(x: float) -> float:
    if x >= 0:
        z = math.exp(-x)
        return 1.0 / (1.0 + z)
    z = math.exp(x)
    return z / (1.0 + z)


@app.get("/health")
def health() -> dict[str, str]:
    return {
        "status": "ok",
        "default_embedding_model": DEFAULT_EMBED_MODEL,
        "default_rerank_model": DEFAULT_RERANK_MODEL,
    }


@app.post("/v1/embeddings")
def create_embeddings(body: EmbeddingRequest) -> dict[str, Any]:
    model_name = (body.model or DEFAULT_EMBED_MODEL).strip() or DEFAULT_EMBED_MODEL
    texts = [body.input] if isinstance(body.input, str) else list(body.input)
    if not texts:
        raise HTTPException(status_code=400, detail="input must not be empty")
    try:
        embedder = get_embedder(model_name)
        vectors = [vec.tolist() for vec in embedder.embed(texts)]
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Embedding failed for model {model_name}: {exc}") from exc

    return {
        "object": "list",
        "model": model_name,
        "data": [
            {"object": "embedding", "index": idx, "embedding": vec}
            for idx, vec in enumerate(vectors)
        ],
    }


@app.post("/rerank")
def rerank(body: RerankRequest) -> dict[str, Any]:
    model_name = (body.model or DEFAULT_RERANK_MODEL).strip() or DEFAULT_RERANK_MODEL
    try:
        encoder = get_reranker(model_name)
        raw_scores = list(encoder.rerank(body.query, body.documents))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Rerank failed for model {model_name}: {exc}") from exc

    scored = [
        {"index": idx, "relevance_score": round(_sigmoid(float(score)), 6)}
        for idx, score in enumerate(raw_scores)
    ]
    scored.sort(key=lambda item: item["relevance_score"], reverse=True)
    if body.top_n is not None and body.top_n > 0:
        scored = scored[: body.top_n]
    return {"model": model_name, "results": scored}
