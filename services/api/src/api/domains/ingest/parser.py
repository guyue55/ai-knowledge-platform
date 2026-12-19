"""统一轻量文档解析层（参考 WeKnora 分页/扫描检测与 OpenViking 分层策略契约，独立实现）。

设计边界：
- 仅依赖轻量纯 Python 库（pypdf / python-docx），不引入 torch/transformers/OCR 模型权重。
- PDF 按页提取并保留页码标题；若整页几乎无文字层（< 10 字符），明确识别为疑似扫描页并告警/拒绝，
  避免把空白或乱码静默写入知识库。
- DOCX 按原始文档流顺序提取段落、标题层级与 Markdown 表格。
"""

import io
from dataclasses import dataclass, field
from pathlib import Path

from docx import Document as DocxDocument
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph
from pypdf import PdfReader

TEXT_EXTS = frozenset({".md", ".markdown", ".txt", ".csv", ".json", ".html", ".htm"})
SUPPORTED_EXTS = TEXT_EXTS | frozenset({".pdf", ".docx"})
# 与 WeKnora pdf_parser.py 默认口径一致：单页少于 10 个可见字符视为疑似无文字层/扫描页。
SCAN_MIN_CHARS_PER_PAGE = 10


class UnsupportedFileError(ValueError):
    """不支持的文件扩展名。"""


class ScannedDocumentError(ValueError):
    """文档几乎无可用文字层（疑似扫描件或纯图片 PDF），需要 OCR 或专用解析服务。"""


@dataclass(frozen=True)
class ParsedDocument:
    text: str
    parser_name: str
    page_count: int | None = None
    scanned_pages: list[int] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _parse_text(raw_bytes: bytes) -> ParsedDocument:
    text = raw_bytes.decode("utf-8", errors="ignore").strip()
    return ParsedDocument(text=text, parser_name="text_native")


def _parse_pdf(raw_bytes: bytes) -> ParsedDocument:
    reader = PdfReader(io.BytesIO(raw_bytes))
    page_count = len(reader.pages)
    if page_count == 0:
        return ParsedDocument(text="", parser_name="pypdf_native", page_count=0)

    parts: list[str] = []
    scanned_pages: list[int] = []
    for idx, page in enumerate(reader.pages, start=1):
        extracted = (page.extract_text() or "").strip()
        if len(extracted) < SCAN_MIN_CHARS_PER_PAGE:
            scanned_pages.append(idx)
            if not extracted:
                continue
        if page_count > 1:
            parts.append(f"## 第 {idx} 页\n\n{extracted}")
        else:
            parts.append(extracted)

    text = "\n\n".join(parts).strip()
    if len(scanned_pages) == page_count and len(text) < SCAN_MIN_CHARS_PER_PAGE:
        raise ScannedDocumentError(
            "检测到该 PDF 可能是扫描件或纯图片（几乎无文字层），"
            "当前轻量解析器无法识别，请启用 OCR/MinerU 或先转换后上传。"
        )

    warnings: list[str] = []
    if scanned_pages:
        preview = "、".join(str(p) for p in scanned_pages[:10])
        suffix = " 等" if len(scanned_pages) > 10 else ""
        warnings.append(f"第 {preview}{suffix} 页几乎无文字层，可能为扫描页，未包含 OCR 内容。")

    return ParsedDocument(
        text=text,
        parser_name="pypdf_native",
        page_count=page_count,
        scanned_pages=scanned_pages,
        warnings=warnings,
    )


def _table_to_markdown(table: Table) -> str:
    rows: list[list[str]] = []
    for row in table.rows:
        cells = [" ".join(cell.text.split()).replace("|", "\\|") for cell in row.cells]
        if any(cells):
            rows.append(cells)
    if not rows:
        return ""
    col_count = max(len(r) for r in rows)
    normalized = [r + [""] * (col_count - len(r)) for r in rows]
    header = "| " + " | ".join(normalized[0]) + " |"
    sep = "| " + " | ".join(["---"] * col_count) + " |"
    body = ["| " + " | ".join(r) + " |" for r in normalized[1:]]
    return "\n".join([header, sep, *body])


def _parse_docx(raw_bytes: bytes) -> ParsedDocument:
    doc = DocxDocument(io.BytesIO(raw_bytes))
    parts: list[str] = []
    # 按 XML 文档流顺序遍历段落与表格，避免表格被统一推到文末破坏上下文。
    for child in doc.element.body:
        if child.tag == qn("w:p"):
            para = Paragraph(child, doc)
            text = para.text.strip()
            if not text:
                continue
            style_name = (para.style.name or "").lower() if para.style is not None else ""
            if style_name.startswith("heading "):
                level_str = style_name.replace("heading ", "").strip()
                level = int(level_str) if level_str.isdigit() else 2
                level = max(1, min(level, 4))
                parts.append(f"{'#' * level} {text}")
            elif style_name == "title":
                parts.append(f"# {text}")
            else:
                parts.append(text)
        elif child.tag == qn("w:tbl"):
            md_table = _table_to_markdown(Table(child, doc))
            if md_table:
                parts.append(md_table)

    return ParsedDocument(text="\n\n".join(parts).strip(), parser_name="docx_native")


def parse_document_bytes(filename: str, raw_bytes: bytes) -> ParsedDocument:
    """按扩展名分发到对应轻量解析器，保留页码、标题与表格结构。"""
    suffix = Path(filename).suffix.lower()
    if suffix in TEXT_EXTS or not suffix:
        return _parse_text(raw_bytes)
    if suffix == ".pdf":
        return _parse_pdf(raw_bytes)
    if suffix == ".docx":
        return _parse_docx(raw_bytes)
    raise UnsupportedFileError(f"不支持的文件类型：{suffix}")
