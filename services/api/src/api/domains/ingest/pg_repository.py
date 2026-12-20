"""基于 PostgreSQL 17 + PgBouncer (SET LOCAL RLS) + pg_bigm 的真实入库与检索仓储。"""

import hashlib
import re
import uuid
from datetime import datetime
from typing import Any

from shared_py.chunking.fingerprint import sha256_text
from shared_py.db.rls import tenant_transaction
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from api.authz.openfga_client import VisibleContainers
from api.db.models import (
    AuditEvent,
    AuthzOutbox,
    Document,
    DocumentChunk,
    DocumentState,
    IngestJob,
    KnowledgeReview,
)
from api.rag.layer_summary import build_l0_l1_layers
from api.rag.model_client import embed_text, format_pgvector
from api.rag.model_config import resolve_model_config
from api.rag.retrieval import CandidateChunk, rrf_fuse


class PgKnowledgeRepository:
    """严格经由 tenant_transaction (SET LOCAL app.tenant_id) 读写真实 PostgreSQL 17。"""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def upsert_and_index(
        self,
        *,
        tenant_id: str,
        credential_id: str,
        project_id: str,
        folder_id: str | None,
        source_system: str,
        external_id: str,
        source_updated_at: datetime,
        title: str,
        ingest_mode: str,
        authority_tier: str,
        provenance: dict[str, Any],
        metadata: dict[str, Any],
        prepared_status: str,
        prepared_chunks: list[tuple[str, str, str]],  # (chunk_id, heading_path, content)
        embedding_model: str = "pg_bigm-hybrid-v1",
        embedding_version: str = "v1",
        existing_job_id: str | None = None,
        preserve_source_clock: bool = False,
        expected_version: int | None = None,
    ) -> dict[str, Any]:
        """在单个 RLS 事务内完成幂等/乱序检查、账本写入、按版本切片入库、Outbox 与审计记录。"""
        content_hash = sha256_text(
            title + "\n" + "\n".join(c[2] for c in prepared_chunks) + f"\n{prepared_status}"
        )
        lock_key = f"ingest:{tenant_id}:{source_system}:{external_id}"
        async with tenant_transaction(self._session_factory, tenant_id) as session:
            # 按 (tenant, source_system, external_id) 加事务级顾问锁，严格串行化并发首次删除与晚到入库
            await session.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:lk, 0))"),
                {"lk": lock_key},
            )
            existing = (
                await session.execute(
                    select(DocumentState).where(
                        DocumentState.tenant_id == tenant_id,
                        DocumentState.source_system == source_system,
                        DocumentState.external_id == external_id,
                    )
                )
            ).scalar_one_or_none()

            if existing is not None:
                is_stale = (not preserve_source_clock) and (
                    source_updated_at < existing.source_updated_at
                    or (
                        source_updated_at == existing.source_updated_at
                        and (existing.status == "deleted" or existing.content_hash == content_hash)
                    )
                )
                if is_stale:
                    if existing_job_id:
                        await session.execute(
                            update(IngestJob)
                            .where(IngestJob.id == existing_job_id, IngestJob.tenant_id == tenant_id)
                            .values(status="skipped_stale", generation=existing.generation)
                        )
                    return {
                        "status": "skipped_stale",
                        "job_id": existing_job_id,
                        "generation": existing.generation,
                    }
                next_gen = existing.generation + 1
                doc_id = existing.document_id
            else:
                # 首次写入前先检查首次删除墓碑，拦截晚到的旧入库事件
                tomb_row = (
                    await session.execute(
                        text(
                            "SELECT source_updated_at FROM public.ingest_tombstones "
                            "WHERE tenant_id = :t AND source_system = :ss AND external_id = :eid"
                        ),
                        {"t": tenant_id, "ss": source_system, "eid": external_id},
                    )
                ).first()
                if tomb_row is not None and source_updated_at <= tomb_row[0]:
                    if existing_job_id:
                        await session.execute(
                            update(IngestJob)
                            .where(IngestJob.id == existing_job_id, IngestJob.tenant_id == tenant_id)
                            .values(status="skipped_stale", generation=0)
                        )
                    return {
                        "status": "skipped_stale_deleted",
                        "job_id": existing_job_id,
                        "generation": 0,
                    }
                next_gen = 1
                doc_id = f"doc_{uuid.uuid4().hex[:12]}"

            job_id = existing_job_id or f"job_{uuid.uuid4().hex[:12]}"
            doc_status = "active" if prepared_status == "indexed" else prepared_status
            abstract_l0, overview_l1 = (
                build_l0_l1_layers(title, prepared_chunks) if prepared_status == "indexed" else ("", "")
            )

            doc = await session.get(Document, doc_id)
            effective_folder_id = folder_id
            if doc is None:
                session.add(
                    Document(
                        id=doc_id,
                        tenant_id=tenant_id,
                        project_id=project_id,
                        folder_id=folder_id,
                        title=title,
                        status=doc_status,
                        authority_tier=authority_tier,
                        current_version=next_gen,
                        abstract_l0=abstract_l0,
                        overview_l1=overview_l1,
                    )
                )
            else:
                if doc.project_id != project_id:
                    raise PermissionError(
                        f"Cross-project overwrite denied for {source_system}/{external_id}: "
                        f"existing={doc.project_id}, requested={project_id}"
                    )
                if expected_version is not None and doc.current_version != expected_version:
                    raise FileExistsError(
                        f"Version conflict for {doc.id}: expected={expected_version}, current={doc.current_version}"
                    )
                # 外部普通 upsert 保留既有目录归属（目录变更须走显式 ACL 迁移）
                effective_folder_id = folder_id if preserve_source_clock else doc.folder_id
                doc.folder_id = effective_folder_id
                doc.title = title
                doc.status = doc_status
                doc.authority_tier = authority_tier
                doc.current_version = next_gen
                doc.abstract_l0 = abstract_l0
                doc.overview_l1 = overview_l1

            if existing is None:
                session.add(
                    DocumentState(
                        id=f"st_{uuid.uuid4().hex[:12]}",
                        tenant_id=tenant_id,
                        document_id=doc_id,
                        source_system=source_system,
                        external_id=external_id,
                        source_updated_at=source_updated_at,
                        generation=next_gen,
                        content_hash=content_hash,
                        ingest_mode=ingest_mode,
                        authority_tier=authority_tier,
                        provenance=provenance,
                        doc_metadata=metadata,
                        status=prepared_status,
                        last_job_id=job_id,
                    )
                )
            else:
                # 本地人工编辑/恢复不覆盖上游外部事件时钟，避免后续合法上游事件被误判为过时
                if not preserve_source_clock:
                    existing.source_updated_at = source_updated_at
                existing.generation = next_gen
                existing.content_hash = content_hash
                existing.ingest_mode = ingest_mode
                existing.authority_tier = authority_tier
                existing.provenance = provenance
                existing.doc_metadata = metadata
                existing.status = prepared_status
                existing.last_job_id = job_id

            if existing_job_id:
                await session.execute(
                    update(IngestJob)
                    .where(IngestJob.id == existing_job_id, IngestJob.tenant_id == tenant_id)
                    .values(status=prepared_status, generation=next_gen)
                )
            else:
                session.add(
                    IngestJob(
                        id=job_id,
                        tenant_id=tenant_id,
                        source_system=source_system,
                        external_id=external_id,
                        generation=next_gen,
                        status=prepared_status,
                        created_by_credential=credential_id,
                    )
                )

            # 旧版本切片置为 superseded，按新版本独立写入可授权切片
            await session.execute(
                update(DocumentChunk)
                .where(
                    DocumentChunk.tenant_id == tenant_id,
                    DocumentChunk.document_id == doc_id,
                    DocumentChunk.status == "active",
                )
                .values(status="superseded")
            )
            if prepared_status == "indexed":
                embed_cfg = await resolve_model_config(
                    tenant_id=tenant_id,
                    model_type="embedding",
                    session_factory=self._session_factory,
                )
                for chunk_ord, (raw_chunk_id, heading_path, piece) in enumerate(prepared_chunks):
                    # 按文档 ID + 代次 + 段落序号生成唯一切片 ID，避免局部改稿未改章节或同文重复段撞主键
                    unique_digest = hashlib.blake2b(
                        f"{doc_id}:g{next_gen}:{chunk_ord}:{raw_chunk_id}:{heading_path}".encode(),
                        digest_size=8,
                    ).hexdigest()
                    chunk_id = f"chk_{unique_digest}"
                    vec, model_used = await embed_text(piece, config=embed_cfg)
                    session.add(
                        DocumentChunk(
                            id=chunk_id,
                            tenant_id=tenant_id,
                            document_id=doc_id,
                            document_version=next_gen,
                            project_id=project_id,
                            folder_id=effective_folder_id,
                            ordinal=chunk_ord,
                            heading_path=heading_path,
                            content=piece,
                            embedding_model=model_used,
                            embedding_version=embedding_version,
                            status="active",
                        )
                    )
                    await session.flush()
                    await session.execute(
                        text(
                            "UPDATE public.document_chunks SET embedding = CAST(:vec AS vector) WHERE id = :cid"
                        ),
                        {"vec": format_pgvector(vec), "cid": chunk_id},
                    )

                # 冲突检测：同项目内若存在高相似标题的活跃旧文档，自动送入 HITL 审核台等待人工裁决
                conflict_row = (
                    await session.execute(
                        text(
                            """
                            SELECT id, title
                            FROM public.documents
                            WHERE tenant_id = :t
                              AND project_id = :pid
                              AND id <> :cur_id
                              AND status = 'active'
                              AND superseded_by IS NULL
                              AND bigm_similarity(title, :title) >= 0.55
                            ORDER BY bigm_similarity(title, :title) DESC
                            LIMIT 1
                            """
                        ),
                        {"t": tenant_id, "pid": project_id, "cur_id": doc_id, "title": title},
                    )
                ).mappings().first()
                if conflict_row:
                    session.add(
                        KnowledgeReview(
                            id=f"rev_{uuid.uuid4().hex[:8]}",
                            tenant_id=tenant_id,
                            document_id=doc_id,
                            candidate_generation=next_gen,
                            reason=f"检测到与已有文档 {conflict_row['id']} 主题冲突，待人工裁决升格并作废旧版",
                            status="pending",
                        )
                    )

            session.add(
                AuthzOutbox(
                    id=f"ob_{uuid.uuid4().hex[:12]}",
                    tenant_id=tenant_id,
                    aggregate_type="document",
                    aggregate_id=doc_id,
                    payload={
                        "action": "sync_document_acl",
                        "project_id": project_id,
                        "folder_id": effective_folder_id,
                        "generation": next_gen,
                    },
                )
            )
            session.add(
                AuditEvent(
                    tenant_id=tenant_id,
                    actor_id=credential_id,
                    action=f"ingest:{prepared_status}",
                    resource_type="document",
                    resource_id=doc_id,
                    detail={"source_system": source_system, "external_id": external_id, "generation": next_gen},
                )
            )
            return {
                "status": prepared_status,
                "job_id": job_id,
                "document_id": doc_id,
                "folder_id": effective_folder_id,
                "generation": next_gen,
                "chunk_count": len(prepared_chunks) if prepared_status == "indexed" else 0,
            }

    async def enqueue_job(
        self,
        *,
        tenant_id: str,
        credential_id: str,
        source_system: str,
        external_id: str,
    ) -> str:
        """受理 202 异步推送时持久化 queued 账本记录，确保 Worker 异常重启可追踪重建。"""
        job_id = f"job_{uuid.uuid4().hex[:12]}"
        async with tenant_transaction(self._session_factory, tenant_id) as session:
            session.add(
                IngestJob(
                    id=job_id,
                    tenant_id=tenant_id,
                    source_system=source_system,
                    external_id=external_id,
                    generation=0,
                    status="queued",
                    created_by_credential=credential_id,
                )
            )
        return job_id

    async def get_document_location(
        self,
        *,
        tenant_id: str,
        document_id: str,
    ) -> tuple[str, str | None] | None:
        """读取文档当前已提交的 (project_id, folder_id)，用于在 OpenFGA 同步前后拦截并发迁移覆盖。"""
        async with tenant_transaction(self._session_factory, tenant_id) as session:
            row = (
                await session.execute(
                    select(Document.project_id, Document.folder_id).where(
                        Document.tenant_id == tenant_id,
                        Document.id == document_id,
                    )
                )
            ).first()
            if row is None:
                return None
            return (str(row[0]), str(row[1]) if row[1] is not None else None)

    async def get_job(
        self,
        *,
        tenant_id: str,
        credential_id: str,
        job_id: str,
    ) -> dict[str, Any] | None:
        """查询 PG17 持久化任务状态并严格校验调用凭据归属。"""
        async with tenant_transaction(self._session_factory, tenant_id) as session:
            job = await session.get(IngestJob, job_id)
            if job is None or job.tenant_id != tenant_id:
                return None
            if job.created_by_credential != credential_id:
                raise PermissionError(f"Job {job_id} does not belong to credential {credential_id}")
            state = (
                await session.execute(
                    select(DocumentState).where(
                        DocumentState.tenant_id == tenant_id,
                        DocumentState.source_system == job.source_system,
                        DocumentState.external_id == job.external_id,
                    )
                )
            ).scalar_one_or_none()
            return {
                "job_id": job.id,
                "source_system": job.source_system,
                "external_id": job.external_id,
                "generation": job.generation,
                "status": job.status,
                "document_id": state.document_id if state else None,
            }

    async def mark_job_failed(
        self,
        *,
        tenant_id: str,
        credential_id: str,
        job_id: str,
        error_message: str,
    ) -> None:
        """Worker 异常时将持久化任务标记为 failed 并写不可篡改审计告警，避免永久卡在 queued。"""
        async with tenant_transaction(self._session_factory, tenant_id) as session:
            await session.execute(
                update(IngestJob)
                .where(IngestJob.id == job_id, IngestJob.tenant_id == tenant_id)
                .values(status="failed")
            )
            session.add(
                AuditEvent(
                    tenant_id=tenant_id,
                    actor_id=credential_id,
                    action="ingest:worker_failed",
                    resource_type="ingest_job",
                    resource_id=job_id,
                    detail={"error": error_message[:500]},
                )
            )

    async def update_document_acl(
        self,
        *,
        tenant_id: str,
        credential_id: str,
        source_system: str,
        external_id: str,
        project_id: str,
        folder_id: str | None,
        allowed_project_ids: frozenset[str] | None = None,
    ) -> dict[str, Any]:
        """在租户 RLS 事务内原子更新文档与切片的容器归属，返回旧/新归属供 OpenFGA 同步。"""
        async with tenant_transaction(self._session_factory, tenant_id) as session:
            state = (
                await session.execute(
                    select(DocumentState).where(
                        DocumentState.tenant_id == tenant_id,
                        DocumentState.source_system == source_system,
                        DocumentState.external_id == external_id,
                    )
                )
            ).scalar_one_or_none()
            if state is None or state.status == "deleted":
                raise KeyError(f"Active document {source_system}/{external_id} not found")
            doc = await session.get(Document, state.document_id)
            if doc is None or doc.tenant_id != tenant_id:
                raise KeyError(f"Document {state.document_id} not found")

            old_project_id = doc.project_id
            old_folder_id = doc.folder_id
            if allowed_project_ids is not None and old_project_id not in allowed_project_ids:
                raise PermissionError(
                    f"Credential lacks permission on source project {old_project_id}"
                )
            doc.project_id = project_id
            doc.folder_id = folder_id
            await session.execute(
                update(DocumentChunk)
                .where(DocumentChunk.tenant_id == tenant_id, DocumentChunk.document_id == doc.id)
                .values(project_id=project_id, folder_id=folder_id)
            )
            session.add(
                AuditEvent(
                    tenant_id=tenant_id,
                    actor_id=credential_id,
                    action="ingest:update_acl",
                    resource_type="document",
                    resource_id=doc.id,
                    detail={
                        "old_project_id": old_project_id,
                        "old_folder_id": old_folder_id,
                        "new_project_id": project_id,
                        "new_folder_id": folder_id,
                    },
                )
            )
            return {
                "status": "acl_updated",
                "document_id": doc.id,
                "old_project_id": old_project_id,
                "old_folder_id": old_folder_id,
                "project_id": project_id,
                "folder_id": folder_id,
            }

    async def delete_document(
        self,
        *,
        tenant_id: str,
        credential_id: str,
        source_system: str,
        external_id: str,
        source_updated_at: datetime,
        allowed_project_ids: frozenset[str] | None = None,
    ) -> dict[str, Any]:
        """两段式墓碑删除：事务内按来源键串行加锁，即时逻辑致盲文档与切片，并持久化墓碑/Outbox/审计。"""
        lock_key = f"ingest:{tenant_id}:{source_system}:{external_id}"
        async with tenant_transaction(self._session_factory, tenant_id) as session:
            await session.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:lk, 0))"),
                {"lk": lock_key},
            )
            existing = (
                await session.execute(
                    select(DocumentState).where(
                        DocumentState.tenant_id == tenant_id,
                        DocumentState.source_system == source_system,
                        DocumentState.external_id == external_id,
                    )
                )
            ).scalar_one_or_none()
            if existing is None:
                # 持久化首次删除墓碑，防止先删后到的旧入库事件“复活”文档
                await session.execute(
                    text(
                        "INSERT INTO public.ingest_tombstones "
                        "  (id, tenant_id, source_system, external_id, source_updated_at, credential_id) "
                        "VALUES (:id, :t, :ss, :eid, :ts, :cid) "
                        "ON CONFLICT (tenant_id, source_system, external_id) DO UPDATE SET "
                        "  source_updated_at = GREATEST(public.ingest_tombstones.source_updated_at, EXCLUDED.source_updated_at), "
                        "  credential_id = EXCLUDED.credential_id, "
                        "  deleted_at = NOW()"
                    ),
                    {
                        "id": f"tmb_{uuid.uuid4().hex[:12]}",
                        "t": tenant_id,
                        "ss": source_system,
                        "eid": external_id,
                        "ts": source_updated_at,
                        "cid": credential_id,
                    },
                )
                return {"status": "deleted", "generation": 0, "tombstone": True}
            if source_updated_at < existing.source_updated_at:
                return {"status": "skipped_stale", "generation": existing.generation}
            if allowed_project_ids is not None:
                cur_doc = await session.get(Document, existing.document_id)
                if cur_doc is not None and cur_doc.project_id not in allowed_project_ids:
                    raise PermissionError(
                        f"Credential lacks delete permission on project {cur_doc.project_id}"
                    )

            existing.status = "deleted"
            existing.source_updated_at = source_updated_at
            existing.generation += 1

            await session.execute(
                update(Document)
                .where(Document.tenant_id == tenant_id, Document.id == existing.document_id)
                .values(status="deleted")
            )
            await session.execute(
                update(DocumentChunk)
                .where(DocumentChunk.tenant_id == tenant_id, DocumentChunk.document_id == existing.document_id)
                .values(status="deleted")
            )
            session.add(
                AuditEvent(
                    tenant_id=tenant_id,
                    actor_id=credential_id,
                    action="ingest:delete",
                    resource_type="document",
                    resource_id=existing.document_id,
                    detail={"source_system": source_system, "external_id": external_id},
                )
            )
            return {"status": "deleted", "generation": existing.generation}

    async def search_chunks_pg_bigm(
        self,
        *,
        tenant_id: str,
        query: str,
        visible: VisibleContainers,
        limit: int = 30,
    ) -> list[CandidateChunk]:
        """第一段混合检索：RLS 租户隔离 + 容器子树粗筛 + pgvector HNSW 余弦与 pg_bigm 融合打分。"""
        proj_list = sorted(visible.project_ids)
        folder_list = sorted(visible.folder_ids)
        if not proj_list and not folder_list:
            return []

        q_clean = query.strip()
        embed_cfg = await resolve_model_config(
            tenant_id=tenant_id,
            model_type="embedding",
            session_factory=self._session_factory,
        )
        q_vec, q_model = await embed_text(q_clean, config=embed_cfg)
        q_vec_lit = format_pgvector(q_vec)
        q_version = "v1"
        entity_terms = sorted(
            {t.lower() for t in re.findall(r"[A-Za-z][A-Za-z0-9_-]{1,24}", q_clean)}
        )[:8]

        def _row_to_chunk(r: Any) -> CandidateChunk:
            return CandidateChunk(
                chunk_id=r["id"],
                tenant_id=r["tenant_id"],
                document_id=r["document_id"],
                project_id=r["project_id"],
                folder_id=r["folder_id"],
                content=r["content"],
                base_score=float(r["score"] or 0.0),
                authority_tier=r["authority_tier"],
                status="active",
                superseded_by=r["superseded_by"],
                source_url=r["source_url"],
                document_version=int(r.get("document_version") or 1),
            )

        async with tenant_transaction(self._session_factory, tenant_id) as session:
            # 路 1：词法与实体词元覆盖率召回（pg_bigm + ILIKE + 实体词元）
            lexical_sql = text(
                """
                SELECT
                    c.id,
                    c.tenant_id,
                    c.document_id,
                    c.project_id,
                    c.folder_id,
                    c.document_version,
                    c.content,
                    d.authority_tier,
                    d.superseded_by,
                    COALESCE(ds.provenance->>'source_url', '') AS source_url,
                    GREATEST(
                        bigm_similarity(c.content, :q),
                        CASE WHEN c.content ILIKE ('%' || :q || '%') THEN 0.85 ELSE 0.0 END,
                        CASE WHEN cardinality(CAST(:terms AS text[])) > 0
                             THEN (
                                 SELECT count(*)::float / cardinality(CAST(:terms AS text[])) * 0.72
                                 FROM unnest(CAST(:terms AS text[])) AS kw
                                 WHERE c.content ILIKE ('%' || kw || '%')
                             )
                             ELSE 0.0 END
                    ) AS score
                FROM public.document_chunks c
                JOIN public.documents d
                  ON d.tenant_id = c.tenant_id AND d.id = c.document_id
                LEFT JOIN public.document_state ds
                  ON ds.tenant_id = d.tenant_id AND ds.document_id = d.id
                WHERE c.status = 'active'
                  AND d.status = 'active'
                  AND d.superseded_by IS NULL
                  AND NOT EXISTS (
                        SELECT 1 FROM public.knowledge_reviews kr
                        WHERE kr.tenant_id = d.tenant_id
                          AND kr.document_id = d.id
                          AND kr.status IN ('pending', 'rejected')
                          AND kr.candidate_generation = d.current_version
                  )
                  AND (
                        (cardinality(CAST(:project_ids AS text[])) > 0 AND c.project_id = ANY(CAST(:project_ids AS text[])))
                     OR (cardinality(CAST(:folder_ids AS text[])) > 0 AND c.folder_id = ANY(CAST(:folder_ids AS text[])))
                  )
                ORDER BY score DESC
                LIMIT :lim
                """
            )
            lex_rows = (
                await session.execute(
                    lexical_sql,
                    {
                        "q": q_clean,
                        "terms": entity_terms,
                        "project_ids": proj_list,
                        "folder_ids": folder_list,
                        "lim": limit,
                    },
                )
            ).mappings().all()

            # 路 2：纯向量 HNSW 召回（强制按 embedding_model + embedding_version 严格版本隔离，纯 <=> 排序以命中 HNSW）
            vector_sql = text(
                """
                SELECT
                    c.id,
                    c.tenant_id,
                    c.document_id,
                    c.project_id,
                    c.folder_id,
                    c.document_version,
                    c.content,
                    d.authority_tier,
                    d.superseded_by,
                    COALESCE(ds.provenance->>'source_url', '') AS source_url,
                    GREATEST(0.0, 1.0 - (c.embedding <=> CAST(:qvec AS vector))) AS score
                FROM public.document_chunks c
                JOIN public.documents d
                  ON d.tenant_id = c.tenant_id AND d.id = c.document_id
                LEFT JOIN public.document_state ds
                  ON ds.tenant_id = d.tenant_id AND ds.document_id = d.id
                WHERE c.status = 'active'
                  AND d.status = 'active'
                  AND d.superseded_by IS NULL
                  AND NOT EXISTS (
                        SELECT 1 FROM public.knowledge_reviews kr
                        WHERE kr.tenant_id = d.tenant_id
                          AND kr.document_id = d.id
                          AND kr.status IN ('pending', 'rejected')
                          AND kr.candidate_generation = d.current_version
                  )
                  AND c.embedding IS NOT NULL
                  AND c.embedding_model = :qmodel
                  AND c.embedding_version = :qver
                  AND (
                        (cardinality(CAST(:project_ids AS text[])) > 0 AND c.project_id = ANY(CAST(:project_ids AS text[])))
                     OR (cardinality(CAST(:folder_ids AS text[])) > 0 AND c.folder_id = ANY(CAST(:folder_ids AS text[])))
                  )
                ORDER BY c.embedding <=> CAST(:qvec AS vector) ASC
                LIMIT :lim
                """
            )
            vec_rows = (
                await session.execute(
                    vector_sql,
                    {
                        "qvec": q_vec_lit,
                        "qmodel": q_model,
                        "qver": q_version,
                        "project_ids": proj_list,
                        "folder_ids": folder_list,
                        "lim": limit,
                    },
                )
            ).mappings().all()

            lexical_chunks = [_row_to_chunk(r) for r in lex_rows if float(r["score"] or 0.0) > 0.05]
            vector_chunks = [_row_to_chunk(r) for r in vec_rows if float(r["score"] or 0.0) > 0.05]
            return rrf_fuse(lexical_chunks, vector_chunks, limit=limit)
