"""统一轻量文档解析适配器（直接复用成熟开源组件，不自研格式解析器）。

复用组件：
- 文本编码识别：`charset_normalizer`（兼容 UTF-8 / GBK / GB18030）
- HTML → Markdown：`beautifulsoup4`（剥离脚本/样式）+ `markdownify`
- PDF（文字层 + 表格 + 扫描页检测）：`pdfplumber`
  （扫描判定参考 WeKnora `pdf_parser.py`：同时检查单页图片面积占比与最小字符数）
- DOCX（标题 / 列表 / 链接 / 合并单元格 / 表格）：Microsoft `markitdown[docx]`（底层 `mammoth`）
"""

import io
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import pdfplumber
from bs4 import BeautifulSoup
from charset_normalizer import from_bytes
from markdownify import markdownify as md_from_html
from markitdown import MarkItDown

PLAIN_TEXT_EXTS = frozenset({".md", ".markdown", ".txt", ".csv", ".json"})
HTML_EXTS = frozenset({".html", ".htm"})
OFFICE_EXTS = frozenset({".docx"})
SUPPORTED_EXTS = PLAIN_TEXT_EXTS | HTML_EXTS | OFFICE_EXTS | frozenset({".pdf"})

# 与 WeKnora pdf_parser.py 默认口径一致。
SCAN_IMAGE_AREA_RATIO = 0.5
SCAN_MIN_CHARS_PER_PAGE = 10


class UnsupportedFileError(ValueError):
    """不支持的文件扩展名。"""


class ScannedDocumentError(ValueError):
    """文档几乎无可用文字层或被整页图片覆盖（疑似扫描件），需要 OCR 或 MinerU。"""


@dataclass(frozen=True)
class ParsedDocument:
    text: str
    parser_name: str
    page_count: int | None = None
    scanned_pages: list[int] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _decode_bytes(raw_bytes: bytes) -> str:
    match = from_bytes(raw_bytes).best()
    if match is not None:
        return str(match).strip()
    return raw_bytes.decode("utf-8", errors="ignore").strip()


def _parse_html(raw_bytes: bytes) -> ParsedDocument:
    html = _decode_bytes(raw_bytes)
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    text = md_from_html(str(soup), heading_style="ATX").strip()
    return ParsedDocument(text=text, parser_name="markdownify_html")


def _table_to_markdown(rows: list[list[str | None]]) -> str:
    cleaned = [[(" ".join((c or "").split())).replace("|", "\\|") for c in row] for row in rows]
    cleaned = [row for row in cleaned if any(row)]
    if not cleaned:
        return ""
    width = max(len(r) for r in cleaned)
    norm = [r + [""] * (width - len(r)) for r in cleaned]
    header = "| " + " | ".join(norm[0]) + " |"
    sep = "| " + " | ".join(["---"] * width) + " |"
    body = ["| " + " | ".join(r) + " |" for r in norm[1:]]
    return "\n".join([header, sep, *body])


def _page_image_area_ratio(page: pdfplumber.page.Page) -> float:
    page_area = float(page.width or 0) * float(page.height or 0)
    if page_area <= 0 or not page.images:
        return 0.0
    total_img_area = sum(
        max(0.0, float(img.get("x1", 0)) - float(img.get("x0", 0)))
        * max(0.0, float(img.get("bottom", 0)) - float(img.get("top", 0)))
        for img in page.images
    )
    return min(1.0, total_img_area / page_area)


def _parse_pdf(raw_bytes: bytes) -> ParsedDocument:
    parts: list[str] = []
    scanned_pages: list[int] = []
    with pdfplumber.open(io.BytesIO(raw_bytes)) as pdf:
        page_count = len(pdf.pages)
        if page_count == 0:
            return ParsedDocument(text="", parser_name="pdfplumber", page_count=0)
        for idx, page in enumerate(pdf.pages, start=1):
            text = (page.extract_text() or "").strip()
            img_ratio = _page_image_area_ratio(page)
            is_scanned = img_ratio >= SCAN_IMAGE_AREA_RATIO or len(text) < SCAN_MIN_CHARS_PER_PAGE
            if is_scanned:
                scanned_pages.append(idx)
                if not text:
                    continue

            tables_md = [
                md for t in (page.extract_tables() or []) if (md := _table_to_markdown(t))
            ]
            body = "\n\n".join(filter(None, [text, *tables_md]))
            parts.append(f"## 第 {idx} 页\n\n{body}" if page_count > 1 else body)

    full_text = "\n\n".join(parts).strip()
    if len(scanned_pages) == page_count and len(full_text) < SCAN_MIN_CHARS_PER_PAGE:
        raise ScannedDocumentError(
            "检测到该 PDF 可能是扫描件或纯图片（几乎无文字层或整页为图片），"
            "当前轻量解析器无法识别，请启用 OCR/MinerU 或先转换后上传。"
        )

    warnings: list[str] = []
    if scanned_pages:
        preview = "、".join(str(p) for p in scanned_pages[:10])
        suffix = " 等" if len(scanned_pages) > 10 else ""
        warnings.append(f"第 {preview}{suffix} 页疑似扫描页或图片主导，未包含 OCR 内容。")

    return ParsedDocument(
        text=full_text,
        parser_name="pdfplumber",
        page_count=page_count,
        scanned_pages=scanned_pages,
        warnings=warnings,
    )


def _parse_office_with_markitdown(suffix: str, raw_bytes: bytes) -> ParsedDocument:
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=True) as tmp:
        tmp.write(raw_bytes)
        tmp.flush()
        converted = MarkItDown().convert(tmp.name)
        return ParsedDocument(text=(converted.text_content or "").strip(), parser_name="markitdown")


def parse_document_bytes(filename: str, raw_bytes: bytes) -> ParsedDocument:
    """按扩展名分发到成熟开源解析库，保留编码、Markdown 结构、页码与扫描页告警。"""
    suffix = Path(filename).suffix.lower()
    if suffix in PLAIN_TEXT_EXTS or not suffix:
        return ParsedDocument(text=_decode_bytes(raw_bytes), parser_name="text_native")
    if suffix in HTML_EXTS:
        return _parse_html(raw_bytes)
    if suffix == ".pdf":
        return _parse_pdf(raw_bytes)
    if suffix in OFFICE_EXTS:
        return _parse_office_with_markitdown(suffix, raw_bytes)
    raise UnsupportedFileError(f"不支持的文件类型：{suffix}")
