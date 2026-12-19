"""文档级版本化 L0 摘要与 L1 结构化章节大纲生成器（严格随文档版本与 RLS 同步，零双存储漂移）。"""

import re

_WHITESPACE_RE = re.compile(r"\s+")


def build_l0_l1_layers(title: str, chunks: list[tuple[str, str, str]]) -> tuple[str, str]:
    """根据文档标题与已脱敏切片确定性生成 L0（<=180字摘要）与 L1（章节大纲导航）。"""
    clean_title = title.strip()
    if not chunks:
        return clean_title[:180], f"# {clean_title}\n"

    # L0：提取首个非空切片的核心陈述并压缩为简洁摘要
    first_body = _WHITESPACE_RE.sub(" ", chunks[0][2]).strip()
    l0 = f"{clean_title}：{first_body}" if clean_title and not first_body.startswith(clean_title) else first_body
    if len(l0) > 180:
        l0 = l0[:177] + "..."

    # L1：基于切片 heading_path 确定性渲染章节大纲（类似 OpenViking 的模板渲染，零额外 LLM 延迟）
    lines = [f"# {clean_title}", "", "## 章节概览 (L1)"]
    seen_headings: set[str] = set()
    for idx, (_, heading, body) in enumerate(chunks[:20], start=1):
        label = (heading or f"片段 {idx}").strip()
        if label in seen_headings:
            label = f"{label} ({idx})"
        seen_headings.add(label)
        preview = _WHITESPACE_RE.sub(" ", body).strip()[:90]
        lines.append(f"- **{label}**：{preview}")
    return l0, "\n".join(lines)
