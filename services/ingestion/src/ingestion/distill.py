"""通用入库内容路由（raw / distill / auto）、知识卡提炼与 discard 质量门禁。"""

import re
from dataclasses import dataclass, field
from typing import Any, Literal

from shared_py.chunking.fingerprint import chunk_fingerprint

from ingestion.redaction import redact_payload, redact_text_local

IngestMode = Literal["raw", "distill", "auto"]

# 过程性噪声/未结案标记（用于 auto 分类与 discard 门禁）
_UNRESOLVED_STATUSES = frozenset(
    {"open", "in_progress", "pending", "reviewing", "draft", "cancelled", "wontfix"}
)
_SMALL_TALK_RE = re.compile(r"^(收到|好的|谢谢|OK|ok|辛苦了|明白|已阅|嗯嗯|\s|[！!。.,，])+$")
_ACTIONABLE_HINTS = (
    "根因", "原因", "解决", "修复", "方案", "步骤", "配置", "升级", "回滚", "调整", "建议",
    "root cause", "solution", "resolved", "fixed", "workaround", "steps",
)


@dataclass(frozen=True)
class PreparedChunk:
    chunk_id: str
    heading_path: str
    content: str


@dataclass(frozen=True)
class IngestionDecision:
    status: Literal["indexed", "discarded"]
    resolved_mode: Literal["raw", "distill"]
    reason: str
    chunks: list[PreparedChunk] = field(default_factory=list)
    redacted_metadata: dict[str, Any] = field(default_factory=dict)


def classify_auto_mode(*, content: str, metadata: dict[str, Any]) -> Literal["raw", "distill"]:
    """根据结构与来源元数据将 auto 模式路由至 raw（规整文档）或 distill（过程噪声文本）。"""
    if metadata.get("source_kind") in {"ticket", "chat", "meeting"}:
        return "distill"
    lines = [ln.strip() for ln in content.splitlines() if ln.strip()]
    # 存在多级 Markdown 标题且无对话前缀 -> 视为规整文档
    has_headings = sum(1 for ln in lines if ln.startswith("#")) >= 2
    has_dialog = sum(1 for ln in lines if re.match(r"^(\[|\d{2}:\d{2}|@|用户|客服|处理人)", ln)) >= 2
    if has_headings and not has_dialog:
        return "raw"
    if has_dialog:
        return "distill"
    return "raw"


def split_markdown_sections(title: str, content: str, *, max_chars: int = 1200) -> list[tuple[str, str]]:
    """按 Markdown 标题层级切分并控制单块长度，保留完整标题路径。"""
    sections: list[tuple[str, str]] = []
    heading_stack: list[str] = [title.strip()]
    buf: list[str] = []

    def _flush() -> None:
        text = "\n".join(buf).strip()
        if not text:
            return
        path = " > ".join(heading_stack)
        for i in range(0, len(text), max_chars):
            piece = text[i : i + max_chars].strip()
            if piece:
                sections.append((path, piece))
        buf.clear()

    for line in content.splitlines():
        m = re.match(r"^(#{1,4})\s+(.+)$", line.strip())
        if m:
            _flush()
            level = len(m.group(1))
            heading_stack = heading_stack[:level] + [m.group(2).strip()]
        else:
            buf.append(line)
    _flush()
    return sections


def process_ingestion_record(
    *,
    tenant_id: str,
    document_id: str,
    document_version: int,
    title: str,
    content: str,
    ingest_mode: IngestMode,
    provenance: dict[str, Any],
    metadata: dict[str, Any],
    chunker_version: str = "v1",
    context_version: str = "v1",
    embedding_version: str = "bge-m3-v1",
) -> IngestionDecision:
    """执行脱敏 -> raw/distill/auto 路由 -> discard 质量门禁 -> 按版本隔离的确定性切块。"""
    clean_title = redact_text_local(title).strip()
    clean_content = redact_text_local(content).strip()
    clean_meta = redact_payload(metadata)
    clean_prov = redact_payload(provenance)

    mode: Literal["raw", "distill"] = (
        classify_auto_mode(content=clean_content, metadata=clean_meta)
        if ingest_mode == "auto"
        else ingest_mode
    )

    if mode == "distill":
        # Quality Gate 1: 未结案/作废记录直接 discard，不污染向量库
        raw_status = str(clean_meta.get("status", "")).strip().lower()
        if raw_status in _UNRESOLVED_STATUSES:
            return IngestionDecision(
                status="discarded",
                resolved_mode="distill",
                reason=f"unresolved_status:{raw_status}",
                redacted_metadata=clean_meta,
            )
        # Quality Gate 2: 纯寒暄或过短无有效结论记录直接 discard
        if len(clean_content) < 20 or _SMALL_TALK_RE.match(clean_content):
            return IngestionDecision(
                status="discarded",
                resolved_mode="distill",
                reason="low_signal_or_small_talk",
                redacted_metadata=clean_meta,
            )
        if not any(hint in clean_content for hint in _ACTIONABLE_HINTS):
            return IngestionDecision(
                status="discarded",
                resolved_mode="distill",
                reason="no_actionable_conclusion",
                redacted_metadata=clean_meta,
            )

        # 生成带强制原文溯源的结构化知识卡（保真抽取有效行，杜绝幻觉编造）
        actionable_lines = [
            ln.strip()
            for ln in clean_content.splitlines()
            if ln.strip() and not _SMALL_TALK_RE.match(ln.strip())
        ]
        source_url = clean_prov.get("source_url", "")
        card_text = (
            f"# {clean_title}\n\n"
            + "\n".join(actionable_lines)
            + (f"\n\n原文溯源: {source_url}" if source_url else "")
        )
        sections = [(f"{clean_title} > 提炼知识卡", card_text)]
    else:
        if not clean_content:
            return IngestionDecision(
                status="discarded",
                resolved_mode="raw",
                reason="empty_content",
                redacted_metadata=clean_meta,
            )
        sections = split_markdown_sections(clean_title, clean_content)

    chunks = [
        PreparedChunk(
            chunk_id=str(
                chunk_fingerprint(
                    tenant_id=tenant_id,
                    document_id=document_id,
                    document_version=document_version,
                    heading_path=heading_path,
                    chunk_text=piece,
                    chunker_version=chunker_version,
                    context_version=context_version,
                    embedding_version=embedding_version,
                )
            ),
            heading_path=heading_path,
            content=piece,
        )
        for heading_path, piece in sections
    ]
    return IngestionDecision(
        status="indexed",
        resolved_mode=mode,
        reason="ok",
        chunks=chunks,
        redacted_metadata=clean_meta,
    )
