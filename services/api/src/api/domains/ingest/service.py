"""通用推送入库状态机（严格落实幂等、双阶段版本代次校验、墓碑致盲与同归属校验）。"""

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from shared_py.chunking.fingerprint import sha256_text

from api.auth.credentials import (
    AuthorizationError,
    IngestCredential,
    authorize_ingest_action,
)


@dataclass
class LedgerRecord:
    tenant_id: str
    document_id: str
    project_id: str
    folder_id: str | None
    source_system: str
    external_id: str
    source_updated_at: datetime
    generation: int
    content_hash: str
    ingest_mode: str
    authority_tier: str
    status: str  # queued | indexed | deleted | discarded
    provenance: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class JobRecord:
    job_id: str
    tenant_id: str
    source_system: str
    external_id: str
    generation: int
    status: str  # queued | indexed | skipped_stale | discarded | failed
    created_by_credential: str


class UniversalIngestService:
    """源无关通用推送入库核心状态机（无硬编码业务渠道）。"""

    def __init__(self) -> None:
        self._ledger: dict[tuple[str, str, str], LedgerRecord] = {}
        self._jobs: dict[str, JobRecord] = {}
        # 文件夹归属注册表：(tenant_id, folder_id) -> project_id，用于模拟/校验同租户同项目约束
        self._folder_projects: dict[tuple[str, str], str] = {}
        self.outbox_events: list[dict[str, Any]] = []

    def register_folder(self, tenant_id: str, project_id: str, folder_id: str) -> None:
        self._folder_projects[(tenant_id, folder_id)] = project_id

    def _validate_folder_ownership(
        self, tenant_id: str, project_id: str, folder_id: str | None
    ) -> None:
        if folder_id is None:
            return
        owner_project = self._folder_projects.get((tenant_id, folder_id))
        if owner_project is not None and owner_project != project_id:
            raise ValueError(
                f"Folder {folder_id!r} belongs to project {owner_project!r}, not {project_id!r}"
            )

    def ingest_one(
        self,
        credential: IngestCredential,
        *,
        project_id: str,
        folder_id: str | None,
        source_system: str,
        external_id: str,
        source_updated_at: datetime,
        title: str,
        content: str | None,
        storage_uri: str | None = None,
        ingest_mode: str = "raw",
        authority_tier: str = "reference",
        provenance: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        authorize_ingest_action(
            credential,
            action="upsert",
            source_system=source_system,
            project_id=project_id,
            authority_tier=authority_tier,
            storage_uri=storage_uri,
        )
        self._validate_folder_ownership(credential.tenant_id, project_id, folder_id)

        key = (credential.tenant_id, source_system, external_id)
        content_hash = sha256_text(f"{title}\n{content or storage_uri or ''}")
        existing = self._ledger.get(key)

        if existing is not None:
            # 1. 更旧的时间戳一律跳过（包含已删除记录，杜绝僵尸向量复活）
            if source_updated_at < existing.source_updated_at:
                return {"status": "skipped_stale", "generation": existing.generation}
            # 2. 同时间戳且内容哈希完全一致（且未删除）则幂等跳过
            if (
                source_updated_at == existing.source_updated_at
                and existing.content_hash == content_hash
                and existing.status != "deleted"
            ):
                return {"status": "skipped_stale", "generation": existing.generation}
            next_gen = existing.generation + 1
            document_id = existing.document_id
        else:
            next_gen = 1
            document_id = f"doc_{uuid.uuid4().hex[:12]}"

        job_id = f"job_{uuid.uuid4().hex[:12]}"
        self._ledger[key] = LedgerRecord(
            tenant_id=credential.tenant_id,
            document_id=document_id,
            project_id=project_id,
            folder_id=folder_id,
            source_system=source_system,
            external_id=external_id,
            source_updated_at=source_updated_at,
            generation=next_gen,
            content_hash=content_hash,
            ingest_mode=ingest_mode,
            authority_tier=authority_tier,
            status="queued",
            provenance=provenance or {},
            metadata=metadata or {},
        )
        self._jobs[job_id] = JobRecord(
            job_id=job_id,
            tenant_id=credential.tenant_id,
            source_system=source_system,
            external_id=external_id,
            generation=next_gen,
            status="queued",
            created_by_credential=credential.credential_id,
        )
        return {
            "status": "accepted",
            "job_id": job_id,
            "document_id": document_id,
            "generation": next_gen,
        }

    def commit_worker_publish(
        self,
        *,
        tenant_id: str,
        source_system: str,
        external_id: str,
        generation: int,
        job_id: str,
        final_status: str = "indexed",
    ) -> bool:
        """Worker 最终发布前的乐观锁二次校验：防止慢任务覆盖新版本或复活已删文档。"""
        rec = self._ledger.get((tenant_id, source_system, external_id))
        job = self._jobs.get(job_id)
        if rec is None or rec.status == "deleted" or rec.generation != generation:
            if job is not None:
                job.status = "skipped_stale"
            return False
        rec.status = final_status
        if job is not None:
            job.status = final_status
        return True

    def delete_one(
        self,
        credential: IngestCredential,
        *,
        source_system: str,
        external_id: str,
        source_updated_at: datetime,
    ) -> dict[str, Any]:
        authorize_ingest_action(credential, action="delete", source_system=source_system)
        key = (credential.tenant_id, source_system, external_id)
        existing = self._ledger.get(key)
        if existing is None:
            # 记录先到达的删除墓碑，防止后续乱序旧推送复活
            self._ledger[key] = LedgerRecord(
                tenant_id=credential.tenant_id,
                document_id=f"doc_tomb_{uuid.uuid4().hex[:8]}",
                project_id="",
                folder_id=None,
                source_system=source_system,
                external_id=external_id,
                source_updated_at=source_updated_at,
                generation=1,
                content_hash="",
                ingest_mode="raw",
                authority_tier="reference",
                status="deleted",
            )
            return {"status": "deleted", "generation": 1}

        if source_updated_at < existing.source_updated_at:
            return {"status": "skipped_stale", "generation": existing.generation}

        existing.status = "deleted"
        existing.source_updated_at = source_updated_at
        existing.generation += 1
        self.outbox_events.append(
            {
                "tenant_id": credential.tenant_id,
                "action": "delete_document_tuples",
                "document_id": existing.document_id,
                "generation": existing.generation,
            }
        )
        return {"status": "deleted", "generation": existing.generation}

    def update_acl(
        self,
        credential: IngestCredential,
        *,
        source_system: str,
        external_id: str,
        project_id: str,
        folder_id: str | None,
    ) -> dict[str, Any]:
        authorize_ingest_action(
            credential, action="update_acl", source_system=source_system, project_id=project_id
        )
        self._validate_folder_ownership(credential.tenant_id, project_id, folder_id)
        key = (credential.tenant_id, source_system, external_id)
        rec = self._ledger.get(key)
        if rec is None or rec.status == "deleted":
            raise KeyError("Document not found")
        rec.project_id = project_id
        rec.folder_id = folder_id
        rec.generation += 1
        self.outbox_events.append(
            {
                "tenant_id": credential.tenant_id,
                "action": "sync_document_acl",
                "document_id": rec.document_id,
                "project_id": project_id,
                "folder_id": folder_id,
                "generation": rec.generation,
            }
        )
        return {"status": "acl_updated", "generation": rec.generation}

    def get_job(self, credential: IngestCredential, job_id: str) -> JobRecord:
        job = self._jobs.get(job_id)
        if job is None or job.tenant_id != credential.tenant_id:
            raise AuthorizationError("Job not found or access denied")
        if not credential.is_tenant_admin and job.created_by_credential != credential.credential_id:
            raise AuthorizationError("Job belongs to another credential")
        return job

    def is_readable_in_ledger(
        self, tenant_id: str, source_system: str, external_id: str
    ) -> bool:
        """检索前账本门禁：删除/撤权在账本提交后立即生效，不依赖异步 Outbox 完成。"""
        rec = self._ledger.get((tenant_id, source_system, external_id))
        return rec is not None and rec.status == "indexed"
