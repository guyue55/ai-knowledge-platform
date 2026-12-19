"""Taskiq 异步入库 Worker 与文件解析单元测试。"""

import asyncio
from pathlib import Path

from ingestion.worker import extract_text_from_file, ingest_document_task


def test_taskiq_ingest_document_task_distill_and_raw() -> None:
    res_raw = asyncio.run(
        ingest_document_task(
            tenant_id="tenant_demo",
            document_id="doc_worker_1",
            document_version=1,
            title="PgBouncer 调优手册",
            content="# 事务池\n设置 pool_mode = transaction 并开启 max_prepared_statements = 200。",
            ingest_mode="raw",
        )
    )
    assert res_raw["status"] == "indexed"
    assert res_raw["chunk_count"] >= 1

    res_discard = asyncio.run(
        ingest_document_task(
            tenant_id="tenant_demo",
            document_id="doc_worker_2",
            document_version=1,
            title="收到",
            content="好的谢谢",
            ingest_mode="distill",
            metadata={"status": "done"},
        )
    )
    assert res_discard["status"] == "discarded"


def test_extract_text_from_markdown_file(tmp_path: Path) -> None:
    md = tmp_path / "runbook.md"
    md.write_text("# 标题\n正文内容", encoding="utf-8")
    assert "正文内容" in extract_text_from_file(str(md))
