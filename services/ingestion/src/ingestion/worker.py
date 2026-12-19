"""独立异步入库与墓碑物理清理 Worker（Taskiq + Valkey Stream Broker）。"""

import os
from pathlib import Path
from typing import Any, Literal

from shared_py.ingestion.distill import process_ingestion_record
from taskiq import InMemoryBroker
from taskiq_redis import RedisStreamBroker


def build_broker() -> RedisStreamBroker | InMemoryBroker:
    """生产/本地联调连接 Valkey Streams（带消费组 ack）；单测无 Valkey 时回退内存 Broker。"""
    valkey_url = os.environ.get("VALKEY_URL", "").strip()
    if valkey_url:
        return RedisStreamBroker(url=valkey_url)
    return InMemoryBroker()


broker = build_broker()


def extract_text_from_file(file_path: str) -> str:
    """统一文件文本提取：纯文本/Markdown 直读，PDF/Office/HTML 通过 MarkItDown 解析。"""
    path = Path(file_path)
    suffix = path.suffix.lower()
    if suffix in {".md", ".markdown", ".txt", ".csv", ".json"}:
        return path.read_text(encoding="utf-8", errors="ignore")
    from markitdown import MarkItDown

    converter = MarkItDown()
    result = converter.convert(str(path))
    return (result.text_content or "").strip()


@broker.task(task_name="ingestion.process_record")
async def ingest_document_task(
    *,
    tenant_id: str,
    document_id: str,
    document_version: int,
    title: str,
    content: str,
    ingest_mode: Literal["raw", "distill", "auto"] = "distill",
    provenance: dict[str, Any] | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """异步执行脱敏、discard 门禁与增量切块，返回标准化待索引载荷。"""
    decision = process_ingestion_record(
        tenant_id=tenant_id,
        document_id=document_id,
        document_version=document_version,
        title=title,
        content=content,
        ingest_mode=ingest_mode,
        provenance=provenance or {},
        metadata=metadata or {},
    )
    return {
        "status": decision.status,
        "resolved_mode": decision.resolved_mode,
        "reason": decision.reason,
        "chunk_count": len(decision.chunks),
        "chunks": [
            {
                "chunk_id": c.chunk_id,
                "heading_path": c.heading_path,
                "content": c.content,
            }
            for c in decision.chunks
        ],
        "redacted_metadata": decision.redacted_metadata,
    }


@broker.task(task_name="ingestion.gc_tombstones")
async def gc_tombstone_documents_task(*, database_url: str, tenant_id: str, retain_days: int = 7) -> dict[str, Any]:
    """夜间定时物理清理已墓碑标记且超出保留期的孤儿分块与文档（强制在租户 RLS 事务内执行）。"""
    from shared_py.db.rls import tenant_transaction
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    engine = create_async_engine(database_url, pool_pre_ping=True)
    sf = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with tenant_transaction(sf, tenant_id) as session:
            chunks_res = await session.execute(
                text(
                    "DELETE FROM public.document_chunks "
                    "WHERE status = 'deleted' AND created_at < now() - make_interval(days => :days)"
                ),
                {"days": retain_days},
            )
            docs_res = await session.execute(
                text(
                    "DELETE FROM public.documents "
                    "WHERE status = 'deleted' AND updated_at < now() - make_interval(days => :days)"
                ),
                {"days": retain_days},
            )
            return {
                "tenant_id": tenant_id,
                "purged_chunks": chunks_res.rowcount or 0,
                "purged_documents": docs_res.rowcount or 0,
            }
    finally:
        await engine.dispose()
