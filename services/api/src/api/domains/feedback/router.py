"""后端验权反馈闭环路由（浏览器不持 Langfuse 密钥；校验 Trace 归属并单人去重）。"""

import uuid
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from shared_py.db.rls import tenant_transaction
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

router = APIRouter(prefix="/api/v1/feedback", tags=["feedback"])


@dataclass(frozen=True)
class FeedbackUser:
    user_id: str
    tenant_id: str


class FeedbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trace_id: str = Field(min_length=1, max_length=128)
    vote: Literal["up", "down"]
    comment: str = Field(default="", max_length=1000)


class FeedbackService:
    """校验 Trace 租户归属 + 单人单 Trace 去重（防恶意刷踩降权）。"""

    def __init__(self) -> None:
        self._trace_owners: dict[str, tuple[str, str]] = {}  # trace_id -> (tenant_id, user_id)
        self._votes: dict[tuple[str, str, str], dict[str, Any]] = {}

    def register_trace(self, trace_id: str, tenant_id: str, user_id: str) -> None:
        self._trace_owners[trace_id] = (tenant_id, user_id)

    def submit(self, user: FeedbackUser, body: FeedbackRequest) -> dict[str, Any]:
        owner = self._trace_owners.get(body.trace_id)
        if owner is None or owner != (user.tenant_id, user.user_id):
            raise PermissionError("Trace does not belong to current authenticated user/tenant")
        vote_key = (user.tenant_id, user.user_id, body.trace_id)
        if vote_key in self._votes:
            raise ValueError("Duplicate feedback for this trace is not allowed")
        record = {
            "trace_id": body.trace_id,
            "tenant_id": user.tenant_id,
            "user_id": user.user_id,
            "score": 1.0 if body.vote == "up" else 0.0,
            "comment": body.comment,
        }
        self._votes[vote_key] = record
        return {"status": "recorded", "trace_id": body.trace_id, "score": record["score"]}


_default_feedback_svc = FeedbackService()


def get_feedback_service() -> FeedbackService:
    return _default_feedback_svc


def get_feedback_user() -> FeedbackUser:
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Missing authenticated user session",
    )


def get_feedback_session_factory() -> async_sessionmaker[AsyncSession] | None:
    return None


async def record_qa_trace(
    sf: async_sessionmaker[AsyncSession] | None,
    *,
    trace_id: str,
    tenant_id: str,
    user_id: str,
) -> None:
    """将问答 trace 归属持久化到 PG17，支持多副本与重启后接收反馈。"""
    get_feedback_service().register_trace(trace_id, tenant_id, user_id)
    if sf is None:
        return
    async with tenant_transaction(sf, tenant_id) as session:
        await session.execute(
            text(
                "INSERT INTO public.qa_traces (trace_id, tenant_id, user_id) "
                "VALUES (:tr, :t, :u) ON CONFLICT (trace_id) DO NOTHING"
            ),
            {"tr": trace_id, "t": tenant_id, "u": user_id},
        )


UserDep = Annotated[FeedbackUser, Depends(get_feedback_user)]
FeedbackSvcDep = Annotated[FeedbackService, Depends(get_feedback_service)]
FeedbackSfDep = Annotated[async_sessionmaker[AsyncSession] | None, Depends(get_feedback_session_factory)]


@router.post("", status_code=status.HTTP_201_CREATED)
async def submit_feedback(
    body: FeedbackRequest,
    user: UserDep,
    svc: FeedbackSvcDep,
    sf: FeedbackSfDep,
) -> dict[str, Any]:
    if sf is not None:
        score = 1.0 if body.vote == "up" else 0.0
        async with tenant_transaction(sf, user.tenant_id) as session:
            owner = (
                await session.execute(
                    text("SELECT user_id FROM public.qa_traces WHERE trace_id = :tr"),
                    {"tr": body.trace_id},
                )
            ).scalar_one_or_none()
            if owner is None or str(owner) != user.user_id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Trace does not belong to current authenticated user/tenant",
                )
            try:
                await session.execute(
                    text(
                        "INSERT INTO public.qa_feedback (id, tenant_id, trace_id, user_id, score, comment) "
                        "VALUES (:id, :t, :tr, :u, :s, :c)"
                    ),
                    {
                        "id": f"fb_{uuid.uuid4().hex[:16]}",
                        "t": user.tenant_id,
                        "tr": body.trace_id,
                        "u": user.user_id,
                        "s": score,
                        "c": body.comment,
                    },
                )
            except IntegrityError as exc:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Duplicate feedback for this trace is not allowed",
                ) from exc
        return {"status": "recorded", "trace_id": body.trace_id, "score": score}

    try:
        return svc.submit(user, body)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.get("/summary")
async def get_feedback_summary(
    user: UserDep,
    sf: FeedbackSfDep,
    limit: int = 20,
) -> dict[str, Any]:
    """查询当前登录用户在当前租户下的问答反馈汇总与近期记录。"""
    if sf is None:
        return {"up_count": 0, "down_count": 0, "items": []}
    capped = max(1, min(limit, 100))
    async with tenant_transaction(sf, user.tenant_id) as session:
        agg = (
            await session.execute(
                text(
                    "SELECT "
                    "  COUNT(*) FILTER (WHERE score >= 0.5) AS up_cnt, "
                    "  COUNT(*) FILTER (WHERE score < 0.5) AS down_cnt "
                    "FROM public.qa_feedback WHERE user_id = :u"
                ),
                {"u": user.user_id},
            )
        ).mappings().one()
        rows = (
            await session.execute(
                text(
                    "SELECT id, trace_id, score, comment, created_at "
                    "FROM public.qa_feedback WHERE user_id = :u "
                    "ORDER BY created_at DESC LIMIT :lim"
                ),
                {"u": user.user_id, "lim": capped},
            )
        ).mappings().all()
    return {
        "up_count": int(agg["up_cnt"] or 0),
        "down_count": int(agg["down_cnt"] or 0),
        "items": [
            {
                "id": str(r["id"]),
                "trace_id": str(r["trace_id"]),
                "vote": "up" if float(r["score"]) >= 0.5 else "down",
                "comment": str(r["comment"] or ""),
                "created_at": r["created_at"].isoformat() if r["created_at"] else None,
            }
            for r in rows
        ],
    }
