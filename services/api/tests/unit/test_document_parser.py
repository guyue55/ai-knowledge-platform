"""统一轻量文档解析层单元测试（文本 / DOCX 顺序与表格 / 扫描 PDF 识别 / 不支持格式）。"""

import io

import pytest
from api.domains.ingest.parser import (
    ScannedDocumentError,
    UnsupportedFileError,
    parse_document_bytes,
)
from docx import Document as DocxDocument
from pypdf import PdfWriter


def _build_docx_bytes() -> bytes:
    doc = DocxDocument()
    doc.add_heading("排障手册", level=1)
    doc.add_paragraph("先检查连接池配置。")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "参数"
    table.cell(0, 1).text = "建议值"
    table.cell(1, 0).text = "max_pool"
    table.cell(1, 1).text = "20"
    doc.add_paragraph("修改后重启服务生效。")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _build_blank_pdf_bytes(pages: int = 2) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=612, height=792)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_parse_text_markdown() -> None:
    parsed = parse_document_bytes("notes.md", "# 标题\n\n正文内容".encode())
    assert parsed.parser_name == "text_native"
    assert "# 标题" in parsed.text


def test_parse_docx_preserves_heading_and_table_order() -> None:
    parsed = parse_document_bytes("sop.docx", _build_docx_bytes())
    assert parsed.parser_name == "docx_native"
    h_idx = parsed.text.index("# 排障手册")
    p1_idx = parsed.text.index("先检查连接池配置。")
    t_idx = parsed.text.index("| 参数 | 建议值 |")
    p2_idx = parsed.text.index("修改后重启服务生效。")
    assert h_idx < p1_idx < t_idx < p2_idx
    assert "| max_pool | 20 |" in parsed.text


def test_parse_blank_pdf_raises_scanned_error() -> None:
    with pytest.raises(ScannedDocumentError, match="扫描件"):
        parse_document_bytes("scan.pdf", _build_blank_pdf_bytes(pages=2))


def test_parse_unsupported_extension_raises() -> None:
    with pytest.raises(UnsupportedFileError, match="不支持的文件类型"):
        parse_document_bytes("photo.png", b"\x89PNG")
