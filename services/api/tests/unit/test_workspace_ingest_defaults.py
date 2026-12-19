"""工作台入库默认值与自动标题提取单元测试。"""

import inspect

from api.domains.workspace.router import (
    WorkspaceIngestRequest,
    _resolve_ingest_title,
    workspace_ingest_file,
)


def test_resolve_ingest_title_prefers_explicit_title() -> None:
    assert _resolve_ingest_title("  显式标题  ", "# Markdown 标题\n正文") == "显式标题"


def test_resolve_ingest_title_extracts_markdown_heading() -> None:
    assert _resolve_ingest_title("", "前言段落\n## 数据库连接超时排查\n正文") == "数据库连接超时排查"


def test_resolve_ingest_title_falls_back_to_first_line_and_truncates() -> None:
    long_line = "- " + "甲" * 80
    result = _resolve_ingest_title(None, f"\n{long_line}\n第二行")
    assert len(result) == 60
    assert result == "甲" * 60


def test_resolve_ingest_title_uses_date_fallback_for_whitespace() -> None:
    assert _resolve_ingest_title("   ", "   \n  ").startswith("未命名文档-")


def test_workspace_ingest_defaults_to_auto_and_optional_title() -> None:
    req = WorkspaceIngestRequest(project_id="proj_1", content="这是一段普通说明文档")
    assert req.title is None
    assert req.ingest_mode == "auto"

    sig = inspect.signature(workspace_ingest_file)
    assert sig.parameters["ingest_mode"].default == "auto"
