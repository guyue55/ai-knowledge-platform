"""后端验权反馈闭环路由（浏览器不持 Langfuse 密钥；校验 Trace 归属并单人去重）。"""

from dataclasses import dataclass
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field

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


UserDep = Annotated[FeedbackUser, Depends(get_feedback_user)]
FeedbackSvcDep = Annotated[FeedbackService, Depends(get_feedback_service)]


@router.post("", status_code=status.HTTP_201_CREATED)
def submit_feedback(
    body: FeedbackRequest,
    user: UserDep,
    svc: FeedbackSvcDep,
) -> dict[str, Any]:
    try:
        return svc.submit(user, body)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
