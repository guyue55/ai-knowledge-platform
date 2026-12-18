"""services/ingestion 脱敏、raw/distill/auto 路由与 discard 质量门禁单元测试。"""

from ingestion.distill import process_ingestion_record
from ingestion.redaction import redact_payload


def test_distill_discards_unresolved_and_small_talk_tickets() -> None:
    r_open = process_ingestion_record(
        tenant_id="t1",
        document_id="d1",
        document_version=1,
        title="连接超时",
        content="根因排查中，准备重启试试方案。",
        ingest_mode="distill",
        provenance={"source_url": "https://tickets.local/1"},
        metadata={"status": "in_progress"},
    )
    assert r_open.status == "discarded"
    assert r_open.reason == "unresolved_status:in_progress"

    r_chat = process_ingestion_record(
        tenant_id="t1",
        document_id="d2",
        document_version=1,
        title="群聊",
        content="收到，辛苦了！谢谢！",
        ingest_mode="distill",
        provenance={},
        metadata={"status": "done"},
    )
    assert r_chat.status == "discarded"
    assert r_chat.reason == "low_signal_or_small_talk"


def test_distill_redacts_pii_across_all_fields_and_keeps_provenance() -> None:
    res = process_ingestion_record(
        tenant_id="t1",
        document_id="d3",
        document_version=1,
        title="客户 13800138000 连接失败",
        content="客户邮箱 alice@example.com，密钥 sk-1234567890abcdef。\n根因：连接池上限过低。\n解决方案：调整 DEFAULT_POOL_SIZE 至 25 并重启。",
        ingest_mode="distill",
        provenance={"source_url": "https://tickets.local/42"},
        metadata={"status": "done", "contact": "13800138000"},
    )
    assert res.status == "indexed"
    assert len(res.chunks) == 1
    body = res.chunks[0].content
    assert "13800138000" not in body
    assert "alice@example.com" not in body
    assert "sk-1234567890abcdef" not in body
    assert "[REDACTED_PHONE]" in body
    assert "[REDACTED_EMAIL]" in body
    assert "[REDACTED_SECRET]" in body
    assert "https://tickets.local/42" in body
    assert res.redacted_metadata["contact"] == "[REDACTED_PHONE]"
    assert redact_payload({"nested": ["Bearer abcdefghijklmnopqrst"]}) == {
        "nested": ["Bearer [REDACTED_TOKEN]"]
    }


def test_raw_preserves_formal_doc_and_splits_by_markdown_headings() -> None:
    md = "# 第一章\n制度正文内容。\n## 1.1 权限\n项目默认私密，按文件夹授权。"
    res = process_ingestion_record(
        tenant_id="t1",
        document_id="d4",
        document_version=1,
        title="安全规范",
        content=md,
        ingest_mode="auto",
        provenance={},
        metadata={},
    )
    assert res.status == "indexed"
    assert res.resolved_mode == "raw"
    assert len(res.chunks) == 2
    assert "第一章" in res.chunks[0].heading_path
    assert "1.1 权限" in res.chunks[1].heading_path
