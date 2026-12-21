"""可插拔模型接入客户端（支持界面热配置 + 环境变量回退 + 本地免 Key Ollama/Reranker + 确定性降级）。"""

import hashlib
import json
import math
import os
import re
import time
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import urlparse

import httpx

from api.rag.model_config import ModelType, ResolvedModelConfig, env_model_config

EMBEDDING_DIM = 768
_TOKEN_RE = re.compile(r"[a-z0-9]+|[\u4e00-\u9fff]")


def _llm_max_tokens() -> int:
    """读取问答输出上限（默认 4096，预留推理模型的思考 token 与完整回答空间）。"""
    try:
        return max(512, min(int(os.environ.get("LLM_MAX_TOKENS", "4096")), 32768))
    except ValueError:
        return 4096


def validate_model_base_url(base_url: str) -> str:
    """校验模型服务地址仅允许 http/https 协议，防止非法 scheme 注入。"""
    cleaned = base_url.strip().rstrip("/")
    if not cleaned:
        return ""
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("模型服务地址必须以 http:// 或 https:// 开头并包含有效主机名")
    return cleaned


def normalize_embedding_to_768(vec: list[float]) -> list[float]:
    """将模型输出向量对齐到 768 维（支持 Matryoshka 前缀截断并重新 L2 归一化）。"""
    if len(vec) < EMBEDDING_DIM:
        raise ValueError(f"向量维度 {len(vec)} 小于索引要求 {EMBEDDING_DIM}")
    sliced = [float(x) for x in vec[:EMBEDDING_DIM]]
    if len(vec) > EMBEDDING_DIM:
        norm = math.sqrt(sum(v * v for v in sliced))
        if norm > 0.0:
            sliced = [v / norm for v in sliced]
    return sliced


def hash_bigram_embed_768(text: str) -> list[float]:
    """确定性 768 维中英双语字符/词元哈希向量（无外部 Embedding 服务时的 pgvector HNSW 降级实现）。

    shortcut: 无外部 Embedding 服务时使用字符 2-gram 哈希向量支撑 pgvector 链路实测，配置真实模型后自动切换。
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


async def embed_text(
    text: str,
    *,
    config: ResolvedModelConfig | None = None,
) -> tuple[list[float], str]:
    """优先调用配置的 OpenAI 兼容 / Ollama Embedding API（支持免 Key 与 MRL 768 维对齐）；异常时降级。"""
    cfg = config or env_model_config("embedding")
    if cfg.enabled and cfg.base_url and cfg.model_name:
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if cfg.api_key:
            headers["Authorization"] = f"Bearer {cfg.api_key}"
        payload: dict[str, Any] = {"model": cfg.model_name, "input": text[:4000]}
        if cfg.provider != "ollama":
            payload["dimensions"] = EMBEDDING_DIM
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                resp = await client.post(
                    f"{cfg.base_url.rstrip('/')}/embeddings",
                    headers=headers,
                    json=payload,
                )
                resp.raise_for_status()
                raw_vec = resp.json()["data"][0]["embedding"]
                aligned = normalize_embedding_to_768(raw_vec)
                return aligned, cfg.model_name
        except (httpx.HTTPError, KeyError, IndexError, ValueError, TypeError):
            pass
    return hash_bigram_embed_768(text), "local-bigram-hash-768"


_GROUNDED_SYSTEM_PROMPT = (
    "你是企业级 AI 知识库助手。请严格仅依据下方【已授权证据】回答，禁止编造。\n"
    "内部执行顺序：1) 分析意图（判断用户要概念/排障/方案/步骤）；2) 逐条核对证据相关性，无关证据直接忽略，不要专门花段落逐篇说明无关文档；3) 提取可验证事实并在关键结论后标注引用编号如 [1]。\n"
    "输出要求（BLUF 结论先行）：\n"
    "- 第一句直接给出核心结论（1～2 句），严禁寒暄铺垫或重复免责。\n"
    "- 关键依据或处理步骤用 3～5 条精炼列表（以动词/关键词开头）；若证据未覆盖具体步骤，只用 1 句诚实说明。\n"
    "- 简洁优先，去掉重复解释与无关拓展。"
)


async def _synthesize_grounded_with_status(
    *,
    question: str,
    citations: list[dict[str, str]],
    history: list[dict[str, str]] | None = None,
    config: ResolvedModelConfig | None = None,
) -> tuple[str, str, bool]:
    """优先调用配置的 OpenAI 兼容 LLM（支持界面热配置与免 Key 本地网关）基于已授权引用生成中文回答。"""
    cfg = config or env_model_config("llm")
    if cfg.enabled and cfg.base_url and citations:
        context_block = "\n\n".join(
            f"[{i + 1}] ({c.get('authority_tier', 'reference')}) {c.get('snippet', '')}"
            for i, c in enumerate(citations[:5])
        )
        messages: list[dict[str, str]] = [
            {
                "role": "system",
                "content": _GROUNDED_SYSTEM_PROMPT,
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
        if cfg.provider == "openai_responses":
            resp_headers: dict[str, str] = {"Content-Type": "application/json"}
            if cfg.api_key:
                resp_headers["Authorization"] = f"Bearer {cfg.api_key}"
            try:
                async with httpx.AsyncClient(timeout=25.0) as client:
                    resp = await client.post(
                        f"{cfg.base_url.rstrip('/')}/responses",
                        headers=resp_headers,
                        json={
                            "model": cfg.model_name,
                            "instructions": messages[0]["content"],
                            # 完整透传已授权的多轮历史（保持角色、顺序与长度预算）
                            "input": [
                                {"role": m["role"], "content": m["content"]}
                                for m in messages[1:]
                            ],
                            "max_output_tokens": _llm_max_tokens(),
                        },
                    )
                    resp.raise_for_status()
                    payload = resp.json()
                    text_out = str(payload.get("output_text") or "").strip()
                    if not text_out:
                        parts: list[str] = []
                        for item in payload.get("output") or []:
                            for block in item.get("content") or []:
                                if block.get("type") in {"output_text", "text"}:
                                    parts.append(str(block.get("text", "")))
                        text_out = "".join(parts).strip()
                    if text_out:
                        truncated = payload.get("status") == "incomplete"
                        return text_out, cfg.model_name, truncated
            except (httpx.HTTPError, KeyError, IndexError, ValueError, TypeError):
                pass
        elif cfg.provider == "anthropic":
            anth_headers: dict[str, str] = {
                "Content-Type": "application/json",
                "anthropic-version": "2023-06-01",
            }
            if cfg.api_key:
                anth_headers["x-api-key"] = cfg.api_key
            base = cfg.base_url.rstrip("/")
            url = f"{base}/messages" if base.endswith("/v1") else f"{base}/v1/messages"
            system_msg = messages[0]["content"]
            user_msgs = messages[1:]
            try:
                async with httpx.AsyncClient(timeout=25.0) as client:
                    resp = await client.post(
                        url,
                        headers=anth_headers,
                        json={
                            "model": cfg.model_name,
                            "system": system_msg,
                            "temperature": 0.1,
                            "max_tokens": _llm_max_tokens(),
                            "messages": user_msgs,
                        },
                    )
                    resp.raise_for_status()
                    anth_payload = resp.json()
                    blocks = anth_payload.get("content") or []
                    text_out = "".join(str(b.get("text", "")) for b in blocks if b.get("type") == "text").strip()
                    if text_out:
                        truncated = anth_payload.get("stop_reason") == "max_tokens"
                        return text_out, cfg.model_name, truncated
            except (httpx.HTTPError, KeyError, IndexError, ValueError, TypeError):
                pass
        else:
            headers: dict[str, str] = {"Content-Type": "application/json"}
            if cfg.api_key:
                headers["Authorization"] = f"Bearer {cfg.api_key}"
            try:
                async with httpx.AsyncClient(timeout=25.0) as client:
                    resp = await client.post(
                        f"{cfg.base_url.rstrip('/')}/chat/completions",
                        headers=headers,
                        json={"model": cfg.model_name, "temperature": 0.1, "max_tokens": _llm_max_tokens(), "messages": messages},
                    )
                    resp.raise_for_status()
                    choice = resp.json()["choices"][0]
                    content = choice["message"]["content"]
                    if content and content.strip():
                        truncated = choice.get("finish_reason") == "length"
                        return content.strip(), cfg.model_name, truncated
            except (httpx.HTTPError, KeyError, IndexError, ValueError):
                pass

    top = citations[0]
    return (
        f"依据您有权访问的知识库记录（{top.get('authority_tier', 'reference')}）：\n{top.get('snippet', '')}",
        "grounded-excerpt-fallback",
        False,
    )


async def synthesize_grounded_answer(
    *,
    question: str,
    citations: list[dict[str, str]],
    history: list[dict[str, str]] | None = None,
    config: ResolvedModelConfig | None = None,
) -> tuple[str, str]:
    """对外保持 (answer, model_used) 兼容签名。"""
    text_out, used_model, _ = await _synthesize_grounded_with_status(
        question=question, citations=citations, history=history, config=config
    )
    return text_out, used_model


async def stream_grounded_events(
    *,
    question: str,
    citations: list[dict[str, str]],
    history: list[dict[str, str]] | None = None,
    config: ResolvedModelConfig | None = None,
) -> AsyncIterator[tuple[str, str, str]]:
    """流式输出回答事件，yield (event_type, text, model_used)；event_type 为 reasoning 或 delta。"""
    cfg = config or env_model_config("llm")
    if cfg.enabled and cfg.base_url and citations:
        context_block = "\n\n".join(
            f"[{i + 1}] ({c.get('authority_tier', 'reference')}) {c.get('snippet', '')}"
            for i, c in enumerate(citations[:5])
        )
        messages: list[dict[str, str]] = [
            {
                "role": "system",
                "content": _GROUNDED_SYSTEM_PROMPT,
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
        if cfg.provider in {"anthropic", "openai_responses"}:
            text_out, used_model, truncated = await _synthesize_grounded_with_status(
                question=question, citations=citations, history=history, config=cfg
            )
            yield "delta", text_out, used_model
            if truncated:
                yield "truncated", "length", used_model
            return
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if cfg.api_key:
            headers["Authorization"] = f"Bearer {cfg.api_key}"
        emitted = False
        saw_content = False
        saw_terminal = False
        try:
            async with (
                httpx.AsyncClient(timeout=40.0) as client,
                client.stream(
                    "POST",
                    f"{cfg.base_url.rstrip('/')}/chat/completions",
                    headers=headers,
                    json={
                        "model": cfg.model_name,
                        "temperature": 0.1,
                        "max_tokens": _llm_max_tokens(),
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
                        saw_terminal = True
                        break
                    try:
                        chunk = json.loads(payload)
                        choice = chunk["choices"][0]
                        delta_obj = choice.get("delta", {})
                    except (ValueError, KeyError, IndexError):
                        continue
                    # 仅透传底层模型真实返回的 reasoning_content，绝不伪造思考过程
                    reasoning = delta_obj.get("reasoning_content")
                    if reasoning:
                        emitted = True
                        yield "reasoning", reasoning, cfg.model_name
                    delta = delta_obj.get("content")
                    if delta:
                        emitted = True
                        saw_content = True
                        yield "delta", delta, cfg.model_name
                    finish_reason = choice.get("finish_reason")
                    if finish_reason:
                        saw_terminal = True
                        if finish_reason == "length":
                            yield "truncated", "length", cfg.model_name
            if emitted:
                if not saw_content:
                    yield "empty", "no_content", cfg.model_name
                elif not saw_terminal:
                    yield "truncated", "eof", cfg.model_name
                return
        except httpx.HTTPError:
            if emitted:
                raise

    top = citations[0]
    fallback = f"依据您有权访问的知识库记录（{top.get('authority_tier', 'reference')}）：\n{top.get('snippet', '')}"
    yield "delta", fallback, "grounded-excerpt-fallback"


async def stream_grounded_answer(
    *,
    question: str,
    citations: list[dict[str, str]],
    history: list[dict[str, str]] | None = None,
    config: ResolvedModelConfig | None = None,
) -> AsyncIterator[tuple[str, str]]:
    """逐分片流式生成中文回答，yield (delta_text, model_used)；无网关或异常时自动降级。"""
    async for event_type, text, model_used in stream_grounded_events(
        question=question, citations=citations, history=history, config=config
    ):
        if event_type == "delta":
            yield text, model_used


_GENERAL_FALLBACK_SYSTEM_PROMPT = (
    "你是企业 AI 知识库助手，当前处于「智能解答」模式。界面顶部已自动展示来源提示条，正文无需重复长篇免责声明。\n"
    "内部执行顺序（不要输出过程标题，只输出最终精炼回答）：\n"
    "1. 分析意图：识别用户核心诉求（概念解释 / 排障定位 / 方案对比 / 操作步骤 / 预测决策），剔除噪音。\n"
    "2. 核对参考：检查【弱相关授权参考】是否真的与问题相关；无关则直接忽略，严禁逐篇点评无关文档。\n"
    "3. 核查边界：对实时数据、预测类（如股价）或高危操作（删除/改权限），仅用 1 句点明不确定性与风险；严禁编造企业内部文档 ID、工单号、私有配置或引用编号（如 [1]）。\n"
    "输出格式（BLUF 结论先行）：\n"
    "- **结论**：第 1 句直接回答核心问题（1～2 句）。\n"
    "- **要点 / 处理步骤**：3～5 条精炼条目（以动词或关键词开头），去掉冗余解释与边缘拓展。\n"
    "- **注意**（仅在确有风险、易错点或需核实时才写，不超过 1 句）。\n"
    "篇幅控制：普通概念/用法控制在 200～350 字以内，复杂排障不超过 500 字。禁止“好的”“下面为您详细解答”“希望对您有帮助”等废话。"
)


async def stream_general_fallback_events(
    *,
    question: str,
    hints: list[dict[str, Any]] | None = None,
    history: list[dict[str, str]] | None = None,
    config: ResolvedModelConfig | None = None,
) -> AsyncIterator[tuple[str, str, str]]:
    """智能解答模式下，在知识库未命中充分依据时流式输出带诚信边界的 AI 参考建议。"""
    cfg = config or env_model_config("llm")
    if cfg.enabled and cfg.base_url:
        messages: list[dict[str, str]] = [
            {"role": "system", "content": _GENERAL_FALLBACK_SYSTEM_PROMPT}
        ]
        if history:
            for msg in history[-4:]:
                role = msg.get("role")
                content = (msg.get("content") or "").strip()
                if role in {"user", "assistant"} and content:
                    messages.append({"role": role, "content": content[:600]})
        hint_block = ""
        if hints:
            hint_lines = [
                f"- 文档 {h.get('document_id', '')}（{h.get('authority_tier', 'reference')}）：{str(h.get('snippet', ''))[:120]}"
                for h in hints[:3]
            ]
            hint_block = "\n\n【弱相关授权参考（非直接依据）】\n" + "\n".join(hint_lines)
        messages.append({"role": "user", "content": f"当前问题：{question}{hint_block}"})
        if cfg.provider == "openai_responses":
            resp_headers: dict[str, str] = {"Content-Type": "application/json"}
            if cfg.api_key:
                resp_headers["Authorization"] = f"Bearer {cfg.api_key}"
            try:
                async with httpx.AsyncClient(timeout=40.0) as client:
                    resp = await client.post(
                        f"{cfg.base_url.rstrip('/')}/responses",
                        headers=resp_headers,
                        json={
                            "model": cfg.model_name,
                            "instructions": messages[0]["content"],
                            "input": [
                                {"role": m["role"], "content": m["content"]}
                                for m in messages[1:]
                            ],
                            "max_output_tokens": _llm_max_tokens(),
                        },
                    )
                    resp.raise_for_status()
                    payload = resp.json()
                    text_out = str(payload.get("output_text") or "").strip()
                    if not text_out:
                        parts: list[str] = []
                        for item in payload.get("output") or []:
                            for block in item.get("content") or []:
                                if block.get("type") in {"output_text", "text"}:
                                    parts.append(str(block.get("text", "")))
                        text_out = "".join(parts).strip()
                    if text_out:
                        yield "delta", text_out, cfg.model_name
                        if payload.get("status") == "incomplete":
                            yield "truncated", "length", cfg.model_name
                        return
            except (httpx.HTTPError, KeyError, IndexError, ValueError, TypeError):
                pass
        elif cfg.provider == "anthropic":
            anth_headers: dict[str, str] = {
                "Content-Type": "application/json",
                "anthropic-version": "2023-06-01",
            }
            if cfg.api_key:
                anth_headers["x-api-key"] = cfg.api_key
            base = cfg.base_url.rstrip("/")
            url = f"{base}/messages" if base.endswith("/v1") else f"{base}/v1/messages"
            try:
                async with httpx.AsyncClient(timeout=40.0) as client:
                    resp = await client.post(
                        url,
                        headers=anth_headers,
                        json={
                            "model": cfg.model_name,
                            "system": messages[0]["content"],
                            "temperature": 0.2,
                            "max_tokens": _llm_max_tokens(),
                            "messages": messages[1:],
                        },
                    )
                    resp.raise_for_status()
                    anth_payload = resp.json()
                    text_out = "".join(
                        str(b.get("text", ""))
                        for b in (anth_payload.get("content") or [])
                        if b.get("type") == "text"
                    ).strip()
                    if text_out:
                        yield "delta", text_out, cfg.model_name
                        if anth_payload.get("stop_reason") == "max_tokens":
                            yield "truncated", "length", cfg.model_name
                        return
            except (httpx.HTTPError, KeyError, IndexError, ValueError, TypeError):
                pass
        elif cfg.provider not in {"anthropic", "openai_responses"}:
            headers: dict[str, str] = {"Content-Type": "application/json"}
            if cfg.api_key:
                headers["Authorization"] = f"Bearer {cfg.api_key}"
            emitted = False
            saw_content = False
            saw_terminal = False
            try:
                async with (
                    httpx.AsyncClient(timeout=40.0) as client,
                    client.stream(
                        "POST",
                        f"{cfg.base_url.rstrip('/')}/chat/completions",
                        headers=headers,
                        json={
                            "model": cfg.model_name,
                            "temperature": 0.2,
                            "max_tokens": _llm_max_tokens(),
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
                            saw_terminal = True
                            break
                        try:
                            chunk = json.loads(payload)
                            choice = chunk["choices"][0]
                            delta_obj = choice.get("delta", {})
                        except (ValueError, KeyError, IndexError):
                            continue
                        reasoning = delta_obj.get("reasoning_content")
                        if reasoning:
                            emitted = True
                            yield "reasoning", reasoning, cfg.model_name
                        delta = delta_obj.get("content")
                        if delta:
                            emitted = True
                            saw_content = True
                            yield "delta", delta, cfg.model_name
                        finish_reason = choice.get("finish_reason")
                        if finish_reason:
                            saw_terminal = True
                            if finish_reason == "length":
                                yield "truncated", "length", cfg.model_name
                if emitted:
                    if not saw_content:
                        yield "empty", "no_content", cfg.model_name
                    elif not saw_terminal:
                        yield "truncated", "eof", cfg.model_name
                    return
            except httpx.HTTPError:
                if emitted:
                    raise

    fallback = (
        "当前未在企业知识库命中充分依据，且通用模型服务暂不可用或未启用。\n\n"
        "建议您：1) 补充具体报错码、服务名或版本号重试；2) 若已限定知识库范围，切换为「全部可见知识库」；"
        "3) 确认是否需要补充相关文档至知识库。"
    )
    yield "delta", fallback, "general-fallback-unavailable"


async def rerank_documents(
    *,
    query: str,
    documents: list[str],
    config: ResolvedModelConfig | None = None,
) -> list[float] | None:
    """可选外部 Rerank 重排接口（兼容 TEI / Cohere / 本地 ONNX Reranker）；未配置或异常时返回 None 优雅降级。"""
    cfg = config or env_model_config("rerank")
    if not cfg.enabled or not cfg.base_url or not documents:
        return None
    headers: dict[str, str] = {"Content-Type": "application/json"}
    if cfg.api_key:
        headers["Authorization"] = f"Bearer {cfg.api_key}"
    if cfg.provider == "huggingface_tei":
        payload_body: dict[str, Any] = {"query": query[:1000], "texts": [d[:2000] for d in documents]}
    else:
        payload_body = {"model": cfg.model_name, "query": query[:1000], "documents": [d[:2000] for d in documents]}
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{cfg.base_url.rstrip('/')}/rerank",
                headers=headers,
                json=payload_body,
            )
            resp.raise_for_status()
            payload = resp.json()
            results = payload if isinstance(payload, list) else (payload.get("results") or payload.get("data") or [])
            if not results:
                return None
            scores: list[float | None] = [None] * len(documents)
            for item in results:
                idx = item.get("index")
                score = item.get("relevance_score", item.get("score"))
                if isinstance(idx, int) and 0 <= idx < len(documents) and isinstance(score, int | float):
                    scores[idx] = max(0.0, min(1.0, float(score)))
            # 空结果或部分缺失打分一律视作未完成重排，回退原始召回分而非填零误拒答
            if any(s is None for s in scores):
                return None
            return [float(s) for s in scores if s is not None]
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        return None


async def test_model_connection(
    *,
    model_type: ModelType,
    provider: str,
    base_url: str,
    model_name: str,
    api_key: str,
) -> dict[str, Any]:
    """实时探测模型服务连通性（不降级，直接返回真实延迟、维度与错误信息）。"""
    cleaned_url = validate_model_base_url(base_url)
    if not cleaned_url:
        return {"ok": False, "latency_ms": 0, "detail": "请先填写模型服务 Base URL"}
    if model_type == "ocr":
        headers = {"Authorization": f"Bearer {api_key.strip()}"} if api_key.strip() else {}
        started = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(f"{cleaned_url}/health", headers=headers)
                if resp.status_code == 404:
                    resp = await client.get(cleaned_url, headers=headers)
                resp.raise_for_status()
            latency_ms = round((time.perf_counter() - started) * 1000, 1)
            return {
                "ok": True,
                "latency_ms": latency_ms,
                "detail": f"OCR 服务可达（HTTP {resp.status_code}）",
            }
        except httpx.HTTPError as exc:
            return {"ok": False, "latency_ms": round((time.perf_counter() - started) * 1000, 1), "detail": str(exc)}

    if not model_name.strip():
        return {"ok": False, "latency_ms": 0, "detail": "请先填写模型名称"}

    headers: dict[str, str] = {"Content-Type": "application/json"}
    if api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"

    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            if model_type == "llm" and provider == "openai_responses":
                resp = await client.post(
                    f"{cleaned_url}/responses",
                    headers=headers,
                    json={"model": model_name.strip(), "input": "请回复OK", "max_output_tokens": 16},
                )
                resp.raise_for_status()
                payload = resp.json()
                reply = str(payload.get("output_text") or "").strip()
                if not reply:
                    for item in payload.get("output") or []:
                        for block in item.get("content") or []:
                            if block.get("type") in {"output_text", "text"}:
                                reply += str(block.get("text", ""))
                latency_ms = round((time.perf_counter() - started) * 1000, 1)
                return {
                    "ok": True,
                    "latency_ms": latency_ms,
                    "detail": f"连接成功，模型回复：{reply.strip()[:40]}",
                }
            if model_type == "llm" and provider == "anthropic":
                anth_headers = {"Content-Type": "application/json", "anthropic-version": "2023-06-01"}
                if api_key.strip():
                    anth_headers["x-api-key"] = api_key.strip()
                url = f"{cleaned_url}/messages" if cleaned_url.endswith("/v1") else f"{cleaned_url}/v1/messages"
                resp = await client.post(
                    url,
                    headers=anth_headers,
                    json={
                        "model": model_name.strip(),
                        "messages": [{"role": "user", "content": "请回复OK"}],
                        "max_tokens": 16,
                    },
                )
                resp.raise_for_status()
                blocks = resp.json().get("content") or []
                reply = "".join(str(b.get("text", "")) for b in blocks if b.get("type") == "text")
                latency_ms = round((time.perf_counter() - started) * 1000, 1)
                return {
                    "ok": True,
                    "latency_ms": latency_ms,
                    "detail": f"连接成功，模型回复：{str(reply).strip()[:40]}",
                }
            if model_type == "llm":
                resp = await client.post(
                    f"{cleaned_url}/chat/completions",
                    headers=headers,
                    json={
                        "model": model_name.strip(),
                        "messages": [{"role": "user", "content": "请回复OK"}],
                        "max_tokens": 16,
                        "temperature": 0,
                    },
                )
                resp.raise_for_status()
                reply = resp.json()["choices"][0]["message"]["content"]
                latency_ms = round((time.perf_counter() - started) * 1000, 1)
                return {
                    "ok": True,
                    "latency_ms": latency_ms,
                    "detail": f"连接成功，模型回复：{str(reply).strip()[:40]}",
                }
            if model_type == "embedding":
                body: dict[str, Any] = {"model": model_name.strip(), "input": "知识库向量连通性测试"}
                if provider != "ollama":
                    body["dimensions"] = EMBEDDING_DIM
                resp = await client.post(f"{cleaned_url}/embeddings", headers=headers, json=body)
                resp.raise_for_status()
                raw_vec = resp.json()["data"][0]["embedding"]
                aligned = normalize_embedding_to_768(raw_vec)
                latency_ms = round((time.perf_counter() - started) * 1000, 1)
                return {
                    "ok": True,
                    "latency_ms": latency_ms,
                    "raw_dimension": len(raw_vec),
                    "indexed_dimension": len(aligned),
                    "detail": f"连接成功，原始维度 {len(raw_vec)} → 索引对齐 {len(aligned)} 维",
                }
            rerank_body: dict[str, Any] = (
                {"query": "数据库连接超时如何排查", "texts": ["PgBouncer 连接池耗尽排查指南", "公司食堂午餐菜单"]}
                if provider == "huggingface_tei"
                else {
                    "model": model_name.strip(),
                    "query": "数据库连接超时如何排查",
                    "documents": ["PgBouncer 连接池耗尽排查指南", "公司食堂午餐菜单"],
                }
            )
            resp = await client.post(f"{cleaned_url}/rerank", headers=headers, json=rerank_body)
            resp.raise_for_status()
            payload = resp.json()
            results = payload if isinstance(payload, list) else (payload.get("results") or payload.get("data") or [])
            if not results:
                raise ValueError("上游未返回 results 列表")
            latency_ms = round((time.perf_counter() - started) * 1000, 1)
            top_score = results[0].get("relevance_score", results[0].get("score"))
            return {
                "ok": True,
                "latency_ms": latency_ms,
                "detail": f"连接成功，返回 {len(results)} 条重排打分（最高分 {top_score}）",
            }
    except (httpx.HTTPError, KeyError, IndexError, ValueError, TypeError) as exc:
        latency_ms = round((time.perf_counter() - started) * 1000, 1)
        return {"ok": False, "latency_ms": latency_ms, "detail": f"连接失败：{exc}"}


async def discover_models(
    *,
    provider: str,
    base_url: str,
    api_key: str,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """从上游服务动态探测可用模型列表（兼容 OpenAI /models、Anthropic /v1/models 与 Ollama /api/tags）。"""
    cleaned_url = validate_model_base_url(base_url)
    if not cleaned_url:
        return {"supported": False, "models": [], "detail": "请先填写 Base URL"}

    headers: dict[str, str] = {}
    if provider == "anthropic":
        headers["anthropic-version"] = "2023-06-01"
        if api_key.strip():
            headers["x-api-key"] = api_key.strip()
        probe_url = f"{cleaned_url}/models" if cleaned_url.endswith("/v1") else f"{cleaned_url}/v1/models"
    elif provider == "ollama":
        parsed = urlparse(cleaned_url)
        probe_url = f"{parsed.scheme}://{parsed.netloc}/api/tags"
    else:
        if api_key.strip():
            headers["Authorization"] = f"Bearer {api_key.strip()}"
        probe_url = f"{cleaned_url}/models"

    try:
        async with httpx.AsyncClient(timeout=10.0, transport=transport) as client:
            resp = await client.get(probe_url, headers=headers)
            if resp.status_code in {404, 405, 501}:
                return {
                    "supported": False,
                    "models": [],
                    "detail": "当前接口不支持自动列举模型，请直接手动填写模型名称",
                }
            resp.raise_for_status()
            payload = resp.json()
        raw_items: list[str] = []
        if provider == "ollama":
            for item in payload.get("models") or []:
                name = str(item.get("name") or item.get("model") or "").strip()
                if name:
                    raw_items.append(name)
        else:
            for item in payload.get("data") or payload.get("models") or []:
                if isinstance(item, dict):
                    name = str(item.get("id") or item.get("name") or "").strip()
                else:
                    name = str(item).strip()
                if name:
                    raw_items.append(name)
        deduped = list(dict.fromkeys(raw_items))
        return {
            "supported": True,
            "models": deduped,
            "detail": f"获取到 {len(deduped)} 个可用模型" if deduped else "接口返回空列表，可手动填写模型名",
        }
    except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
        return {
            "supported": False,
            "models": [],
            "detail": f"未能自动获取模型列表（可直接手填）：{exc}",
        }
