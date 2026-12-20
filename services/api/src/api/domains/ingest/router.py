"""通用推送入库 FastAPI 路由（统一公开前缀 /api/v1/ingest，匹配 Caddy /api/* 代理规则）。"""

import os
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict, Field
from shared_py.ingestion.distill import (
    process_ingestion_record,
    redact_payload,
    redact_text_local,
)

from api.auth.credentials import (
    AuthorizationError,
    IngestCredential,
    authorize_ingest_action,
)
from api.authz.openfga_client import OpenFGAAuthzClient
from api.domains.ingest.object_reader import fetch_and_extract_storage_uri
from api.domains.ingest.pg_repository import PgKnowledgeRepository
from api.domains.ingest.service import UniversalIngestService

router = APIRouter(prefix="/api/v1/ingest", tags=["ingest"])


class IngestItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(min_length=1, max_length=64)
    folder_id: str | None = Field(default=None, max_length=64)
    source_system: str = Field(min_length=1, max_length=128)
    external_id: str = Field(min_length=1, max_length=256)
    source_updated_at: datetime
    title: str = Field(min_length=1, max_length=500)
    content: str | None = None
    storage_uri: str | None = None
    content_type: str = "text/markdown"
    ingest_mode: Literal["raw", "distill", "auto"] = "raw"
    authority_tier: Literal["official", "curated", "reference"] = "reference"
    provenance: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class IngestBatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[IngestItemRequest] = Field(min_length=1, max_length=500)


class IngestAclUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(min_length=1, max_length=64)
    folder_id: str | None = Field(default=None, max_length=64)


# 依赖注入占位（生产由应用容器绑定真实鉴权与仓储实例；单测通过 dependency_overrides 注入）
_default_service = UniversalIngestService()


def get_ingest_service() -> UniversalIngestService:
    return _default_service


def get_ingest_credential() -> IngestCredential:
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Missing M2M ingestion credential",
    )


def get_optional_live_repo() -> PgKnowledgeRepository | None:
    return None


def get_optional_live_fga() -> OpenFGAAuthzClient | None:
    return None


CredentialDep = Annotated[IngestCredential, Depends(get_ingest_credential)]
ServiceDep = Annotated[UniversalIngestService, Depends(get_ingest_service)]
LiveRepoDep = Annotated[PgKnowledgeRepository | None, Depends(get_optional_live_repo)]
LiveFgaDep = Annotated[OpenFGAAuthzClient | None, Depends(get_optional_live_fga)]


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def ingest_single(
    body: IngestItemRequest,
    credential: CredentialDep,
    svc: ServiceDep,
    live_repo: LiveRepoDep,
    live_fga: LiveFgaDep,
) -> dict[str, Any]:
    try:
        if live_repo is not None:
            authorize_ingest_action(
                credential,
                action="upsert",
                source_system=body.source_system,
                project_id=body.project_id,
                authority_tier=body.authority_tier,
                storage_uri=body.storage_uri,
            )
            # 配置 VALKEY_URL 时走生产级真异步队列（202 落 queued 账本 -> Taskiq Worker 消费）
            if os.environ.get("VALKEY_URL", "").strip():
                from api.tasks.ingest_worker import broker, execute_async_ingest

                job_id = await live_repo.enqueue_job(
                    tenant_id=credential.tenant_id,
                    credential_id=credential.credential_id,
                    source_system=body.source_system,
                    external_id=body.external_id,
                )
                try:
                    if not getattr(broker, "_started", False):
                        await broker.startup()
                        broker._started = True  # type: ignore[attr-defined]
                    await execute_async_ingest.kiq(
                        job_id=job_id,
                        tenant_id=credential.tenant_id,
                        credential_id=credential.credential_id,
                        project_id=body.project_id,
                        folder_id=body.folder_id,
                        source_system=body.source_system,
                        external_id=body.external_id,
                        source_updated_at_iso=body.source_updated_at.isoformat(),
                        title=body.title,
                        content=body.content or "",
                        storage_uri=body.storage_uri,
                        ingest_mode=body.ingest_mode,
                        authority_tier=body.authority_tier,
                        provenance=body.provenance,
                        metadata=body.metadata,
                    )
                except Exception as exc:
                    await live_repo.mark_job_failed(
                        tenant_id=credential.tenant_id,
                        credential_id=credential.credential_id,
                        job_id=job_id,
                        error_message=f"queue_dispatch_error: {exc}",
                    )
                    raise HTTPException(
                        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                        detail=f"Queue dispatch failed for job {job_id}",
                    ) from exc
                return {
                    "status": "queued",
                    "job_id": job_id,
                    "dispatch": "taskiq_valkey",
                }

            resolved_content = (body.content or "").strip()
            if not resolved_content and body.storage_uri:
                resolved_content = await fetch_and_extract_storage_uri(
                    tenant_id=credential.tenant_id,
                    storage_uri=body.storage_uri,
                )
            dec = process_ingestion_record(
                tenant_id=credential.tenant_id,
                document_id=f"tmp_{body.external_id}",
                document_version=1,
                title=body.title,
                content=resolved_content,
                ingest_mode=body.ingest_mode,
                provenance=body.provenance,
                metadata=body.metadata,
            )
            safe_title = redact_text_local(body.title) if dec.resolved_mode == "distill" else body.title
            safe_provenance = redact_payload(body.provenance) if dec.resolved_mode == "distill" else body.provenance
            res = await live_repo.upsert_and_index(
                tenant_id=credential.tenant_id,
                credential_id=credential.credential_id,
                project_id=body.project_id,
                folder_id=body.folder_id,
                source_system=body.source_system,
                external_id=body.external_id,
                source_updated_at=body.source_updated_at,
                title=safe_title,
                ingest_mode=dec.resolved_mode,
                authority_tier=body.authority_tier,
                provenance=safe_provenance,
                metadata=dec.redacted_metadata,
                prepared_status=dec.status,
                prepared_chunks=[(c.chunk_id, c.heading_path, c.content) for c in dec.chunks],
            )
            if dec.status == "indexed" and live_fga is not None and "document_id" in res:
                await live_fga.write_document_tuples(
                    document_id=res["document_id"],
                    project_id=body.project_id,
                    folder_id=res.get("folder_id", body.folder_id),
                )
            return res

        return svc.ingest_one(
            credential,
            project_id=body.project_id,
            folder_id=body.folder_id,
            source_system=body.source_system,
            external_id=body.external_id,
            source_updated_at=body.source_updated_at,
            title=body.title,
            content=body.content,
            storage_uri=body.storage_uri,
            ingest_mode=body.ingest_mode,
            authority_tier=body.authority_tier,
            provenance=body.provenance,
            metadata=body.metadata,
        )
    except (AuthorizationError, PermissionError) as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc


@router.post("/batch", status_code=status.HTTP_207_MULTI_STATUS)
async def ingest_batch(
    body: IngestBatchRequest,
    response: Response,
    credential: CredentialDep,
    svc: ServiceDep,
    live_repo: LiveRepoDep,
    live_fga: LiveFgaDep,
) -> dict[str, Any]:
    """批量推送入库（207 Multi-Status）：逐条鉴权并复用单条生产异步/同步管线。"""
    response.status_code = status.HTTP_207_MULTI_STATUS
    results: list[dict[str, Any]] = []
    for item in body.items:
        try:
            res = await ingest_single(item, credential, svc, live_repo, live_fga)
            results.append({"external_id": item.external_id, **res})
        except HTTPException as exc:
            results.append({"external_id": item.external_id, "status": "rejected", "error": str(exc.detail)})
        except (AuthorizationError, ValueError) as exc:
            results.append({"external_id": item.external_id, "status": "rejected", "error": str(exc)})
    return {"results": results}


@router.delete("/{source_system}/{external_id}", status_code=status.HTTP_200_OK)
async def delete_ingested(
    source_system: str,
    external_id: str,
    source_updated_at: datetime,
    credential: CredentialDep,
    svc: ServiceDep,
    live_repo: LiveRepoDep,
) -> dict[str, Any]:
    try:
        if live_repo is not None:
            authorize_ingest_action(credential, action="delete", source_system=source_system)
            return await live_repo.delete_document(
                tenant_id=credential.tenant_id,
                credential_id=credential.credential_id,
                source_system=source_system,
                external_id=external_id,
                source_updated_at=source_updated_at,
                allowed_project_ids=credential.allowed_project_ids,
            )
        return svc.delete_one(
            credential,
            source_system=source_system,
            external_id=external_id,
            source_updated_at=source_updated_at,
        )
    except (AuthorizationError, PermissionError) as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@router.put("/{source_system}/{external_id}/acl", status_code=status.HTTP_200_OK)
async def update_ingested_acl(
    source_system: str,
    external_id: str,
    body: IngestAclUpdateRequest,
    credential: CredentialDep,
    svc: ServiceDep,
    live_repo: LiveRepoDep,
    live_fga: LiveFgaDep,
) -> dict[str, Any]:
    try:
        if live_repo is not None:
            authorize_ingest_action(
                credential,
                action="update_acl",
                source_system=source_system,
                project_id=body.project_id,
            )
            res = await live_repo.update_document_acl(
                tenant_id=credential.tenant_id,
                credential_id=credential.credential_id,
                source_system=source_system,
                external_id=external_id,
                project_id=body.project_id,
                folder_id=body.folder_id,
                allowed_project_ids=credential.allowed_project_ids,
            )
            if live_fga is not None:
                # 同步前后核对 PG 最新归属：若被并发迁移超车，仅按最新 PG 状态收敛 FGA 并对旧请求返回 409
                desired = (body.project_id, body.folder_id)
                latest_before = (
                    await live_repo.get_document_location(
                        tenant_id=credential.tenant_id,
                        document_id=res["document_id"],
                    )
                    if hasattr(live_repo, "get_document_location")
                    else desired
                )
                target = latest_before or desired
                if hasattr(live_fga, "sync_document_tuples"):
                    await live_fga.sync_document_tuples(
                        document_id=res["document_id"],
                        project_id=target[0],
                        folder_id=target[1],
                    )
                else:
                    await live_fga.replace_document_tuples(
                        document_id=res["document_id"],
                        old_project_id=res["old_project_id"],
                        old_folder_id=res["old_folder_id"],
                        new_project_id=target[0],
                        new_folder_id=target[1],
                    )
                if latest_before is not None and latest_before != desired:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Concurrent ACL migration superseded this request",
                    )
                if hasattr(live_repo, "get_document_location"):
                    latest_after = await live_repo.get_document_location(
                        tenant_id=credential.tenant_id,
                        document_id=res["document_id"],
                    )
                    if latest_after is not None and latest_after != desired:
                        if hasattr(live_fga, "sync_document_tuples"):
                            await live_fga.sync_document_tuples(
                                document_id=res["document_id"],
                                project_id=latest_after[0],
                                folder_id=latest_after[1],
                            )
                        raise HTTPException(
                            status_code=status.HTTP_409_CONFLICT,
                            detail="Concurrent ACL migration superseded this request",
                        )
            return res
        return svc.update_acl(
            credential,
            source_system=source_system,
            external_id=external_id,
            project_id=body.project_id,
            folder_id=body.folder_id,
        )
    except (AuthorizationError, PermissionError) as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc


@router.get("/jobs/{job_id}", status_code=status.HTTP_200_OK)
async def get_ingest_job(
    job_id: str,
    credential: CredentialDep,
    svc: ServiceDep,
    live_repo: LiveRepoDep,
) -> dict[str, Any]:
    try:
        if live_repo is not None:
            record = await live_repo.get_job(
                tenant_id=credential.tenant_id,
                credential_id=credential.credential_id,
                job_id=job_id,
            )
            if record is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Job {job_id} not found")
            return record
        job = svc.get_job(credential, job_id)
        return {
            "job_id": job.job_id,
            "source_system": job.source_system,
            "external_id": job.external_id,
            "generation": job.generation,
            "status": job.status,
        }
    except (AuthorizationError, PermissionError) as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
