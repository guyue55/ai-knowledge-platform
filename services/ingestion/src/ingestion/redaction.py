"""入库前全字段 PII/密钥脱敏模块（支持 Presidio 服务调用与本地确定性正则兜底）。"""

import re
from typing import Any

import httpx

# 高危 PII 与密钥模式（中文手机号、18 位身份证、邮箱、常见 API Key / Bearer Token）
_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"), "[REDACTED_PHONE]"),
    (re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)"), "[REDACTED_ID_CARD]"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[REDACTED_EMAIL]"),
    (re.compile(r"\b(?:sk|pk|whsec|ghp|glpat)-[A-Za-z0-9_\-]{12,}\b"), "[REDACTED_SECRET]"),
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-]{16,}"), "Bearer [REDACTED_TOKEN]"),
)


def redact_text_local(text: str) -> str:
    """确定性本地正则脱敏，保障无外部依赖或 Presidio 降级时仍守住高危密钥/PII 底线。"""
    result = text
    for pattern, replacement in _PATTERNS:
        result = pattern.sub(replacement, result)
    return result


def redact_payload(payload: Any) -> Any:
    """递归脱敏标题、正文、metadata 与 provenance 中的全部字符串字段。"""
    if isinstance(payload, str):
        return redact_text_local(payload)
    if isinstance(payload, list):
        return [redact_payload(item) for item in payload]
    if isinstance(payload, dict):
        return {k: redact_payload(v) for k, v in payload.items()}
    return payload


async def redact_with_presidio(
    text: str,
    *,
    analyzer_url: str,
    anonymizer_url: str,
    language: str = "zh",
    transport: httpx.AsyncBaseTransport | None = None,
) -> str:
    """先执行本地密钥/正则脱敏，再调用 Presidio Analyzer + Anonymizer 补充实体脱敏。"""
    pre_cleaned = redact_text_local(text)
    async with httpx.AsyncClient(transport=transport, timeout=5.0) as client:
        analyze_resp = await client.post(
            f"{analyzer_url.rstrip('/')}/analyze",
            json={"text": pre_cleaned, "language": language},
        )
        analyze_resp.raise_for_status()
        entities = analyze_resp.json()
        if not entities:
            return pre_cleaned
        anon_resp = await client.post(
            f"{anonymizer_url.rstrip('/')}/anonymize",
            json={"text": pre_cleaned, "analyzer_results": entities},
        )
        anon_resp.raise_for_status()
        return anon_resp.json().get("text", pre_cleaned)
