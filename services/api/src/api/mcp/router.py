"""受控 MCP 工具调用与 Server Card 发现端点（严格 extra=forbid + 服务端强钉死身份）。"""

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, ValidationError

from api.auth.jwt import VerifiedUser
from api.authz.openfga_client import OpenFGAAuthzClient
from api.domains.ingest.pg_repository import PgKnowledgeRepository
from api.mcp.tools import execute_mcp_search

router = APIRouter(prefix="/api/v1/mcp", tags=["mcp"])


class MCPToolCallRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool: Literal["search_knowledge"]
    arguments: dict[str, Any]


def get_mcp_user() -> VerifiedUser:
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing authenticated user")


def get_mcp_repo() -> PgKnowledgeRepository:
    raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Repository not configured")


def get_mcp_fga() -> OpenFGAAuthzClient:
    raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="OpenFGA not configured")


MCPUserDep = Annotated[VerifiedUser, Depends(get_mcp_user)]
MCPRepoDep = Annotated[PgKnowledgeRepository, Depends(get_mcp_repo)]
MCPFgaDep = Annotated[OpenFGAAuthzClient, Depends(get_mcp_fga)]


@router.get("/server-card.json")
def mcp_server_card() -> dict[str, Any]:
    return {
        "name": "ai-knowledge-mcp",
        "title": "AI知识库 MCP",
        "version": "0.1.0",
        "description": "多租户权限隔离的企业知识库只读检索与确定性统计 MCP 服务（服务端强钉死身份）。",
        "tools": ["search_knowledge"],
        "auth": {"type": "oauth2", "issuer": "/auth/realms/ai-kb"},
    }


@router.post("/tools/call")
async def call_mcp_tool(
    body: MCPToolCallRequest,
    user: MCPUserDep,
    repo: MCPRepoDep,
    fga: MCPFgaDep,
) -> dict[str, Any]:
    try:
        return await execute_mcp_search(
            body.arguments,
            pinned_user=user,
            repo=repo,
            fga=fga,
        )
    except ValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=exc.errors()) from exc
