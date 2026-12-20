"""生产异步入库 Taskiq Worker（Valkey Streams Broker + PG17 RLS + OpenFGA 授权写入）。"""

import logging
import os
from datetime import datetime
from typing import Any, Literal

from shared_py.ingestion.distill import process_ingestion_record
from shared_py.ingestion.redaction import redact_payload, redact_text_local
from taskiq import InMemoryBroker
from taskiq_redis import RedisStreamBroker

logger = logging.getLogger("ai_kb.taskiq_worker")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


def _create_broker() -> RedisStreamBroker | InMemoryBroker:
    valkey_url = os.environ.get("VALKEY_URL", "").strip()
    if valkey_url:
        return RedisStreamBroker(url=valkey_url)
    return InMemoryBroker()


broker = _create_broker()


@broker.task(task_name="api.ingest.execute")
async def execute_async_ingest(
    *,
    job_id: str,
    tenant_id: str,
    credential_id: str,
    project_id: str,
    folder_id: str | None,
    source_system: str,
    external_id: str,
    source_updated_at_iso: str,
    title: str,
    content: str,
    ingest_mode: Literal["raw", "distill", "auto"],
    authority_tier: Literal["official", "curated", "reference"],
    provenance: dict[str, Any],
    metadata: dict[str, Any],
    storage_uri: str | None = None,
) -> dict[str, Any]:
    """由独立 Taskiq Worker 进程消费：按需从 RustFS 拉取 storage_uri → 脱敏提炼 → PG17 索引 → OpenFGA 授权。"""
    from api.domains.ingest.object_reader import fetch_and_extract_storage_uri
    from api.runtime import get_live_openfga_client, get_live_pg_repo

    logger.info(
        "[TASKIQ_WORKER] picked up job_id=%s tenant=%s source=%s external_id=%s mode=%s",
        job_id,
        tenant_id,
        source_system,
        external_id,
        ingest_mode,
    )
    repo = get_live_pg_repo()
    fga = get_live_openfga_client()
    try:
        source_updated_at = datetime.fromisoformat(source_updated_at_iso)
        resolved_content = (content or "").strip()
        if not resolved_content and storage_uri:
            resolved_content = await fetch_and_extract_storage_uri(
                tenant_id=tenant_id,
                storage_uri=storage_uri,
            )

        dec = process_ingestion_record(
            tenant_id=tenant_id,
            document_id=f"tmp_{external_id}",
            document_version=1,
            title=title,
            content=resolved_content,
            ingest_mode=ingest_mode,
            provenance=provenance,
            metadata=metadata,
        )
        safe_title = redact_text_local(title) if dec.resolved_mode == "distill" else title
        safe_provenance = redact_payload(provenance) if dec.resolved_mode == "distill" else provenance
        res = await repo.upsert_and_index(
            tenant_id=tenant_id,
            credential_id=credential_id,
            project_id=project_id,
            folder_id=folder_id,
            source_system=source_system,
            external_id=external_id,
            source_updated_at=source_updated_at,
            title=safe_title,
            ingest_mode=dec.resolved_mode,
            authority_tier=authority_tier,
            provenance=safe_provenance,
            metadata=dec.redacted_metadata,
            prepared_status=dec.status,
            prepared_chunks=[(c.chunk_id, c.heading_path, c.content) for c in dec.chunks],
            existing_job_id=job_id,
        )
        if dec.status == "indexed" and "document_id" in res:
            await fga.write_document_tuples(
                document_id=res["document_id"],
                project_id=project_id,
                folder_id=res.get("folder_id", folder_id),
            )
        logger.info(
            "[TASKIQ_WORKER] finished job_id=%s status=%s document_id=%s chunks=%s",
            job_id,
            res.get("status"),
            res.get("document_id"),
            res.get("chunk_count"),
        )
        return res
    except Exception as exc:
        logger.exception("[TASKIQ_WORKER] failed job_id=%s", job_id)
        await repo.mark_job_failed(
            tenant_id=tenant_id,
            credential_id=credential_id,
            job_id=job_id,
            error_message=str(exc),
        )
        raise
