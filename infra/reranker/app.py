"""轻量级 ONNX Embedding + Reranker 一体化 HTTP 服务（默认 ModelScope 国内高速源，兼容 OpenAI /v1/embeddings 与 Cohere/TEI /rerank）。"""

import math
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import requests
from fastapi import FastAPI, HTTPException
from fastembed import TextEmbedding
from fastembed.rerank.cross_encoder import TextCrossEncoder
from pydantic import BaseModel, Field

DEFAULT_EMBED_MODEL = os.environ.get("EMBEDDING_MODEL", "jinaai/jina-embeddings-v2-base-zh")
DEFAULT_RERANK_MODEL = os.environ.get("RERANK_MODEL", "BAAI/bge-reranker-base")
CACHE_DIR = Path(os.environ.get("FASTEMBED_CACHE_PATH", "/cache"))
MODELSCOPE_BASE = os.environ.get("MODELSCOPE_BASE_URL", "https://modelscope.cn").rstrip("/")

REQUIRED_MODEL_FILES = (
    "config.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "special_tokens_map.json",
    "onnx/model.onnx",
)

app = FastAPI(title="AI-KB Local ONNX Embedding & Reranker", version="0.3.0")


class EmbeddingRequest(BaseModel):
    model: str | None = None
    input: str | list[str]
    dimensions: int | None = None


class RerankRequest(BaseModel):
    model: str | None = None
    query: str = Field(min_length=1)
    documents: list[str] = Field(min_length=1)
    top_n: int | None = None


def _ensure_modelscope_files(model_name: str) -> Path | None:
    """优先从 ModelScope 国内源下载 ONNX 权重到持久化缓存，规避 HuggingFace 直连限速。"""
    target_dir = CACHE_DIR / "ms" / model_name.replace("/", "__")
    marker = target_dir / "onnx" / "model.onnx"
    if marker.exists() and marker.stat().st_size > 1_000_000 and (target_dir / "tokenizer.json").exists():
        return target_dir

    # 检查 ModelScope 仓库是否包含 onnx/model.onnx
    try:
        meta_resp = requests.get(
            f"{MODELSCOPE_BASE}/api/v1/models/{model_name}/repo/files?Recursive=True",
            timeout=15,
        )
        if meta_resp.status_code != 200:
            return None
        available = {
            f["Path"] for f in meta_resp.json().get("Data", {}).get("Files", []) if isinstance(f, dict) and "Path" in f
        }
        if "onnx/model.onnx" not in available:
            return None
    except requests.RequestException:
        return None

    target_dir.mkdir(parents=True, exist_ok=True)
    for rel in (*REQUIRED_MODEL_FILES, "sentencepiece.bpe.model", "vocab.txt", "ort_config.json"):
        if rel not in available:
            continue
        dest = target_dir / rel
        if dest.exists() and dest.stat().st_size > 0:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".part")
        url = f"{MODELSCOPE_BASE}/models/{model_name}/resolve/master/{rel}"
        with requests.get(url, stream=True, timeout=180) as r:
            r.raise_for_status()
            with tmp.open("wb") as fh:
                for chunk in r.iter_content(chunk_size=1024 * 1024):
                    if chunk:
                        fh.write(chunk)
        tmp.replace(dest)

    return target_dir if marker.exists() and marker.stat().st_size > 1_000_000 else None


@lru_cache(maxsize=2)
def get_embedder(model_name: str) -> TextEmbedding:
    local_dir = _ensure_modelscope_files(model_name)
    if local_dir is not None:
        return TextEmbedding(model_name=model_name, cache_dir=str(CACHE_DIR), specific_model_path=str(local_dir))
    return TextEmbedding(model_name=model_name, cache_dir=str(CACHE_DIR))


@lru_cache(maxsize=2)
def get_reranker(model_name: str) -> TextCrossEncoder:
    local_dir = _ensure_modelscope_files(model_name)
    if local_dir is not None:
        return TextCrossEncoder(model_name=model_name, cache_dir=str(CACHE_DIR), specific_model_path=str(local_dir))
    return TextCrossEncoder(model_name=model_name, cache_dir=str(CACHE_DIR))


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
        "download_source": MODELSCOPE_BASE,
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
        "data": [{"object": "embedding", "index": idx, "embedding": vec} for idx, vec in enumerate(vectors)],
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
        {"index": idx, "relevance_score": round(_sigmoid(float(score)), 6)} for idx, score in enumerate(raw_scores)
    ]
    scored.sort(key=lambda item: item["relevance_score"], reverse=True)
    if body.top_n is not None and body.top_n > 0:
        scored = scored[: body.top_n]
    return {"model": model_name, "results": scored}
