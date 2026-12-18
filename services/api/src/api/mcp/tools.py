"""FastMCP v4 受控工具定义（严格 extra=forbid + 服务端强钉死 tenant_id/user_id）。"""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from api.auth.jwt import VerifiedUser
from api.authz.openfga_client import OpenFGAAuthzClient
from api.domains.ingest.pg_repository import PgKnowledgeRepository
from api.rag.retrieval import finalize_authorized_retrieval


class MCPSearchInput(BaseModel):
    """对外暴露给 MCP 客户端的检索参数：禁止传入 tenant_id/user_id 等任何未声明字段。"""

    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=2, max_length=1000)
    top_k: int = Field(default=5, ge=1, le=10)


class MCPAnalyticsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metric: Literal["by_status", "by_product", "by_authority"] = "by_product"


async def execute_mcp_search(
    raw_args: dict[str, Any],
    *,
    pinned_user: VerifiedUser,
    repo: PgKnowledgeRepository,
    fga: OpenFGAAuthzClient,
) -> dict[str, Any]:
    """执行 MCP 检索：先用 extra=forbid 校验输入，再用已鉴权服务端身份强制覆盖租户与用户。"""
    args = MCPSearchInput.model_validate(raw_args)
    visible = await fga.list_visible_containers(pinned_user.user_id)
    coarse = await repo.search_chunks_pg_bigm(
        tenant_id=pinned_user.tenant_id,
        query=args.question,
        visible=visible,
        limit=20,
    )
    allowed_docs = await fga.batch_check_documents(
        pinned_user.user_id, list({c.document_id for c in coarse})
    )
    outcome = finalize_authorized_retrieval(
        coarse,
        batch_checked_doc_ids=allowed_docs,
        top_k=args.top_k,
        confidence_threshold=0.15,
    )
    return {
        "refused": outcome.should_refuse,
        "citations": [
            {
                "document_id": c.document_id,
                "authority_tier": c.authority_tier,
                "source_url": c.source_url,
                "snippet": c.content[:240],
            }
            for c in outcome.chunks
        ],
    }
