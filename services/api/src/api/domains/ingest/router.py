"""通用推送入库 FastAPI 路由（统一公开前缀 /api/v1/ingest，匹配 Caddy /api/* 代理规则）。"""

from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict, Field

from api.auth.credentials import AuthorizationError, IngestCredential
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


CredentialDep = Annotated[IngestCredential, Depends(get_ingest_credential)]
ServiceDep = Annotated[UniversalIngestService, Depends(get_ingest_service)]


@router.post("", status_code=status.HTTP_202_ACCEPTED)
def ingest_single(
    body: IngestItemRequest,
    credential: CredentialDep,
    svc: ServiceDep,
) -> dict[str, Any]:
    try:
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
    except AuthorizationError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc


@router.post("/batch", status_code=status.HTTP_207_MULTI_STATUS)
def ingest_batch(
    body: IngestBatchRequest,
    response: Response,
    credential: CredentialDep,
    svc: ServiceDep,
) -> dict[str, Any]:
    response.status_code = status.HTTP_207_MULTI_STATUS
    results: list[dict[str, Any]] = []
    for item in body.items:
        try:
            res = svc.ingest_one(
                credential,
                project_id=item.project_id,
                folder_id=item.folder_id,
                source_system=item.source_system,
                external_id=item.external_id,
                source_updated_at=item.source_updated_at,
                title=item.title,
                content=item.content,
                storage_uri=item.storage_uri,
                ingest_mode=item.ingest_mode,
                authority_tier=item.authority_tier,
                provenance=item.provenance,
                metadata=item.metadata,
            )
            results.append({"external_id": item.external_id, **res})
        except (AuthorizationError, ValueError) as exc:
            results.append({"external_id": item.external_id, "status": "rejected", "error": str(exc)})
    return {"results": results}


@router.delete("/{source_system}/{external_id}", status_code=status.HTTP_200_OK)
def delete_ingested(
    source_system: str,
    external_id: str,
    source_updated_at: datetime,
    credential: CredentialDep,
    svc: ServiceDep,
) -> dict[str, Any]:
    try:
        return svc.delete_one(
            credential,
            source_system=source_system,
            external_id=external_id,
            source_updated_at=source_updated_at,
        )
    except AuthorizationError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@router.put("/{source_system}/{external_id}/acl", status_code=status.HTTP_200_OK)
def update_ingested_acl(
    source_system: str,
    external_id: str,
    body: IngestAclUpdateRequest,
    credential: CredentialDep,
    svc: ServiceDep,
) -> dict[str, Any]:
    try:
        return svc.update_acl(
            credential,
            source_system=source_system,
            external_id=external_id,
            project_id=body.project_id,
            folder_id=body.folder_id,
        )
    except AuthorizationError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc


@router.get("/jobs/{job_id}", status_code=status.HTTP_200_OK)
def get_ingest_job(
    job_id: str,
    credential: CredentialDep,
    svc: ServiceDep,
) -> dict[str, Any]:
    try:
        job = svc.get_job(credential, job_id)
        return {
            "job_id": job.job_id,
            "source_system": job.source_system,
            "external_id": job.external_id,
            "generation": job.generation,
            "status": job.status,
        }
    except AuthorizationError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
