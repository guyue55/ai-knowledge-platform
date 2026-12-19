"""统一轻量文档解析层单元测试（文本 / DOCX 顺序与表格 / 扫描 PDF 识别 / 不支持格式）。"""

import io

import pytest
from docx import Document as DocxDocument
from pypdf import PdfWriter

from api.domains.ingest.parser import (
    ScannedDocumentError,
    UnsupportedFileError,
    parse_document_bytes,
)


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


def test_parse_text_gbk_encoding() -> None:
    raw = "中文GBK工单排查记录：连接超时已修复。".encode("gb18030")
    parsed = parse_document_bytes("legacy.txt", raw)
    assert "连接超时已修复" in parsed.text


def test_parse_html_strips_scripts_and_converts_to_markdown() -> None:
    html = (
        "<html><head><style>body{color:red}</style></head>"
        "<body><script>alert(1)</script><h1>操作手册</h1><p>请执行 <strong>重启</strong>。</p></body></html>"
    )
    parsed = parse_document_bytes("page.html", html.encode())
    assert parsed.parser_name == "markdownify_html"
    assert "alert(1)" not in parsed.text
    assert "color:red" not in parsed.text
    assert "# 操作手册" in parsed.text
    assert "**重启**" in parsed.text


def test_parse_docx_preserves_heading_and_table_order() -> None:
    parsed = parse_document_bytes("sop.docx", _build_docx_bytes())
    assert parsed.parser_name == "markitdown"
    h_idx = parsed.text.index("# 排障手册")
    p1_idx = parsed.text.index("先检查连接池配置。")
    t_idx = parsed.text.index("| 参数 | 建议值 |")
    p2_idx = parsed.text.index("修改后重启服务生效。")
    assert h_idx < p1_idx < t_idx < p2_idx
    assert r"| max\_pool | 20 |" in parsed.text or "| max_pool | 20 |" in parsed.text


def test_parse_blank_pdf_raises_scanned_error() -> None:
    with pytest.raises(ScannedDocumentError, match="扫描件"):
        parse_document_bytes("scan.pdf", _build_blank_pdf_bytes(pages=2))


def test_parse_unsupported_extension_raises() -> None:
    with pytest.raises(UnsupportedFileError, match="不支持的文件类型"):
        parse_document_bytes("archive.bin", b"\x00\x01")


def test_parse_image_fails_closed_without_mineru_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MINERU_API_URL", raising=False)
    with pytest.raises(ScannedDocumentError, match="MINERU_API_URL"):
        parse_document_bytes("shot.png", b"\x89PNG")


def test_parse_scanned_pdf_and_image_route_to_mineru_api() -> None:
    import httpx

    captured: list[tuple[str, str | None]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        captured.append((str(request.url), request.headers.get("authorization")))
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "results": {
                    "scan.pdf": {"status": "completed", "md_content": "# 扫描件提取结果\n\n金额：9850 元"}
                },
            },
        )

    transport = httpx.MockTransport(_handler)
    pdf_parsed = parse_document_bytes(
        "scan.pdf",
        _build_blank_pdf_bytes(pages=1),
        mineru_endpoint="http://mineru.local:8080",
        mineru_token="tok_123",
        mineru_transport=transport,
    )
    assert pdf_parsed.parser_name == "mineru_api"
    assert "9850 元" in pdf_parsed.text
    assert captured[0] == ("http://mineru.local:8080/file_parse", "Bearer tok_123")

    img_parsed = parse_document_bytes(
        "shot.png",
        b"\x89PNG",
        mineru_endpoint="http://mineru.local:8080/file_parse",
        mineru_transport=transport,
    )
    assert img_parsed.parser_name == "mineru_api"
    assert captured[1] == ("http://mineru.local:8080/file_parse", None)


def test_parse_docx_with_merged_cells() -> None:
    doc = DocxDocument()
    doc.add_heading("SLA 分级表", level=1)
    table = doc.add_table(rows=3, cols=3)
    table.cell(0, 0).text = "等级"
    table.cell(0, 1).text = "模块"
    table.cell(0, 2).text = "响应时限"
    table.cell(1, 0).merge(table.cell(2, 0))
    table.cell(1, 0).text = "P1 故障"
    table.cell(1, 1).text = "核心数据库"
    table.cell(1, 2).text = "15 分钟"
    table.cell(2, 1).text = "网关鉴权"
    table.cell(2, 2).text = "20 分钟"
    buf = io.BytesIO()
    doc.save(buf)

    parsed = parse_document_bytes("sla.docx", buf.getvalue())
    assert parsed.parser_name == "markitdown"
    assert "P1 故障" in parsed.text
    assert "核心数据库" in parsed.text
    assert "15 分钟" in parsed.text
    assert "网关鉴权" in parsed.text
    assert "20 分钟" in parsed.text


def test_parse_mineru_handles_blank_timeout_non_json_and_failed_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import httpx

    monkeypatch.setenv("MINERU_TIMEOUT_SEC", "")

    non_json_transport = httpx.MockTransport(
        lambda _req: httpx.Response(200, text="<html>502 Bad Gateway</html>")
    )
    with pytest.raises(ScannedDocumentError, match="调用外部 MinerU/OCR 服务失败"):
        parse_document_bytes(
            "shot.png",
            b"\x89PNG",
            mineru_endpoint="http://mineru.local:8080",
            mineru_transport=non_json_transport,
        )

    failed_transport = httpx.MockTransport(
        lambda _req: httpx.Response(
            200,
            json={"status": "completed", "results": {"shot.png": {"status": "failed"}}},
        )
    )
    with pytest.raises(ScannedDocumentError, match="MinerU/OCR 解析错误"):
        parse_document_bytes(
            "shot.png",
            b"\x89PNG",
            mineru_endpoint="http://mineru.local:8080",
            mineru_transport=failed_transport,
        )
