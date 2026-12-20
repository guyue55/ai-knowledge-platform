"""知识审核台与冲突裁决接口（HITL 确认、幂等批准升格至 curated 并记入不可篡改审计表）。"""

import re
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from shared_py.db.rls import tenant_transaction
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from api.auth.jwt import VerifiedUser
from api.authz.openfga_client import OpenFGAAuthzClient
from api.db.models import AuditEvent, Document, DocumentState, KnowledgeReview

router = APIRouter(prefix="/api/v1/reviews", tags=["reviews"])


def get_review_user() -> VerifiedUser:
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing authenticated user")


def get_review_session_factory() -> async_sessionmaker[AsyncSession]:
    raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database not configured")


def get_review_fga() -> OpenFGAAuthzClient:
    raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="OpenFGA not configured")


ReviewUserDep = Annotated[VerifiedUser, Depends(get_review_user)]
SessionFactoryDep = Annotated[async_sessionmaker[AsyncSession], Depends(get_review_session_factory)]
ReviewFgaDep = Annotated[OpenFGAAuthzClient, Depends(get_review_fga)]


@router.get("")
async def list_reviews(
    user: ReviewUserDep,
    sf: SessionFactoryDep,
    fga: ReviewFgaDep,
    review_status: str | None = None,
    cursor: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    visible = await fga.list_visible_containers(user.user_id)
    proj_ids = sorted(visible.project_ids)
    folder_ids = sorted(visible.folder_ids)
    if not proj_ids and not folder_ids:
        return {"items": [], "next_cursor": None, "has_more": False}
    async with tenant_transaction(sf, user.tenant_id) as session:
        # 使用 or_() 组合实际存在的容器条件，避免仅目录权限时 False | Expr 触发 TypeError(500)
        container_clauses = []
        if proj_ids:
            container_clauses.append(Document.project_id.in_(proj_ids))
        if folder_ids:
            container_clauses.append(Document.folder_id.in_(folder_ids))
        stmt = (
            select(KnowledgeReview)
            .join(
                Document,
                (Document.tenant_id == KnowledgeReview.tenant_id)
                & (Document.id == KnowledgeReview.document_id),
            )
            .where(
                KnowledgeReview.tenant_id == user.tenant_id,
                or_(*container_clauses),
            )
        )
        if review_status:
            stmt = stmt.where(KnowledgeReview.status == review_status)
        if cursor:
            try:
                ts_raw, cur_id = cursor.split("|", 1)
                cur_ts = datetime.fromisoformat(ts_raw)
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Invalid cursor format",
                ) from exc
            stmt = stmt.where(
                or_(
                    KnowledgeReview.created_at < cur_ts,
                    (KnowledgeReview.created_at == cur_ts) & (KnowledgeReview.id < cur_id),
                )
            )
        fetched = (
            await session.execute(
                stmt.order_by(KnowledgeReview.created_at.desc(), KnowledgeReview.id.desc()).limit(limit + 1)
            )
        ).scalars().all()
        has_more = len(fetched) > limit
        rows = fetched[:limit]
        next_cursor = (
            f"{rows[-1].created_at.isoformat()}|{rows[-1].id}"
            if has_more and rows and rows[-1].created_at is not None
            else None
        )
        candidate_doc_ids = list({r.document_id for r in rows})
        allowed_docs = await fga.batch_check_documents(user.user_id, candidate_doc_ids)
        return {
            "items": [
                {
                    "id": r.id,
                    "document_id": r.document_id,
                    "candidate_generation": r.candidate_generation,
                    "reason": r.reason,
                    "status": r.status,
                    "reviewer_id": r.reviewer_id,
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                }
                for r in rows
                if r.document_id in allowed_docs
            ],
            "next_cursor": next_cursor,
            "has_more": has_more,
        }


@router.post("/{review_id}/approve")
async def approve_review(
    review_id: str,
    user: ReviewUserDep,
    sf: SessionFactoryDep,
    fga: ReviewFgaDep,
) -> dict[str, Any]:
    async with tenant_transaction(sf, user.tenant_id) as session:
        rev_meta = await session.get(KnowledgeReview, review_id)
        if rev_meta is None or rev_meta.tenant_id != user.tenant_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Review not found")
        target_doc_id = rev_meta.document_id
    # 鉴权 HTTP 调用置于行锁事务之外，避免在持有数据库行锁期间等待外部服务
    can_edit = await fga.check_relation(
        user_id=user.user_id, relation="editor", object_ref=f"document:{target_doc_id}"
    )
    if not can_edit:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only editor or admin can approve review")

    async with tenant_transaction(sf, user.tenant_id) as session:
        # 使用 FOR UPDATE 行锁严格串行化并发批准/驳回，避免同一审核单出现双终态
        rev = await session.get(KnowledgeReview, review_id, with_for_update=True)
        if rev is None or rev.tenant_id != user.tenant_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Review not found")
        # 幂等保护：已批准条目重复回调不重复发布；已驳回条目禁止反向改为已批准
        if rev.status == "approved":
            return {"status": "approved", "id": rev.id, "idempotent": True}
        if rev.status == "rejected":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Rejected review cannot be approved; submit a new candidate version",
            )
        doc = await session.get(Document, rev.document_id, with_for_update=True)
        if doc is None or doc.tenant_id != user.tenant_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Candidate document not found",
            )
        if doc.status != "active":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Candidate document is no longer active and cannot be approved",
            )
        if rev.candidate_generation != doc.current_version:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Candidate version no longer matches current document version",
            )
        doc.authority_tier = "curated"
        rev.status = "approved"
        rev.reviewer_id = user.user_id
        rev.reviewed_at = datetime.now(UTC)
        await session.execute(
            update(DocumentState)
            .where(
                DocumentState.tenant_id == user.tenant_id,
                DocumentState.document_id == rev.document_id,
                DocumentState.generation == rev.candidate_generation,
            )
            .values(authority_tier="curated")
        )

        # 若审核单标记了冲突旧文档 ID，锁定并仅在旧文档仍为 active 时置为 superseded_by
        superseded_doc_id: str | None = None
        match = re.search(r"\b(doc_[a-f0-9]+)\b", rev.reason or "")
        if match and match.group(1) != rev.document_id:
            old_doc = await session.get(Document, match.group(1), with_for_update=True)
            if (
                old_doc is not None
                and old_doc.tenant_id == user.tenant_id
                and old_doc.status == "active"
                and old_doc.superseded_by is None
            ):
                old_doc.superseded_by = rev.document_id
                superseded_doc_id = old_doc.id

        session.add(
            AuditEvent(
                tenant_id=user.tenant_id,
                actor_id=user.user_id,
                action="review:approve",
                resource_type="knowledge_review",
                resource_id=rev.id,
                detail={
                    "document_id": rev.document_id,
                    "promoted_to": "curated",
                    "superseded_document_id": superseded_doc_id,
                },
            )
        )
        return {
            "status": "approved",
            "id": rev.id,
            "idempotent": False,
            "superseded_document_id": superseded_doc_id,
        }


@router.post("/{review_id}/reject")
async def reject_review(
    review_id: str,
    user: ReviewUserDep,
    sf: SessionFactoryDep,
    fga: ReviewFgaDep,
) -> dict[str, Any]:
    async with tenant_transaction(sf, user.tenant_id) as session:
        rev_meta = await session.get(KnowledgeReview, review_id)
        if rev_meta is None or rev_meta.tenant_id != user.tenant_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Review not found")
        target_doc_id = rev_meta.document_id
    can_edit = await fga.check_relation(
        user_id=user.user_id, relation="editor", object_ref=f"document:{target_doc_id}"
    )
    if not can_edit:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only editor or admin can reject review")

    async with tenant_transaction(sf, user.tenant_id) as session:
        rev = await session.get(KnowledgeReview, review_id, with_for_update=True)
        if rev is None or rev.tenant_id != user.tenant_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Review not found")
        if rev.status == "rejected":
            return {
                "status": "rejected",
                "id": rev.id,
                "idempotent": True,
                "blocked_version": rev.candidate_generation,
            }
        if rev.status == "approved":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Approved review cannot be rejected",
            )
        rev.status = "rejected"
        rev.reviewer_id = user.user_id
        rev.reviewed_at = datetime.now(UTC)
        session.add(
            AuditEvent(
                tenant_id=user.tenant_id,
                actor_id=user.user_id,
                action="review:reject",
                resource_type="knowledge_review",
                resource_id=rev.id,
                detail={
                    "document_id": rev.document_id,
                    "candidate_generation": rev.candidate_generation,
                },
            )
        )
        return {
            "status": "rejected",
            "id": rev.id,
            "idempotent": False,
            "blocked_version": rev.candidate_generation,
        }
