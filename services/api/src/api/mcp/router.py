"""受控 MCP 工具调用与 Server Card 发现端点（严格 extra=forbid + 服务端强钉死身份）。"""

import json
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, ValidationError

from api.auth.jwt import VerifiedUser
from api.authz.openfga_client import OpenFGAAuthzClient
from api.domains.ingest.pg_repository import PgKnowledgeRepository
from api.mcp.tools import MCPSearchInput, execute_mcp_search

router = APIRouter(prefix="/api/v1/mcp", tags=["mcp"])
discovery_router = APIRouter(tags=["mcp-discovery"])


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


def _public_origin(request: Request) -> str:
    """根据反向代理头推导外部访问 Origin，绝不暴露内部后端监听地址。"""
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or "localhost"
    return f"{proto}://{host}".rstrip("/")


@router.get("/server-card.json")
@discovery_router.get("/.well-known/mcp/server-card.json")
def mcp_server_card(request: Request) -> dict[str, Any]:
    origin = _public_origin(request)
    return {
        "name": "ai-knowledge-mcp",
        "title": "AI知识库 MCP",
        "version": "0.1.0",
        "description": "多租户权限隔离的企业知识库只读检索与确定性统计 MCP 服务（服务端强钉死身份）。",
        "endpoint": f"{origin}/mcp",
        "rest_endpoint": f"{origin}/api/v1/mcp/tools/call",
        "tools": ["search_knowledge"],
        "auth": {
            "type": "oauth2",
            "issuer": f"{origin}/auth/realms/ai-kb",
            "protected_resource": f"{origin}/.well-known/oauth-protected-resource",
        },
    }


@discovery_router.get("/.well-known/oauth-protected-resource")
def oauth_protected_resource(request: Request) -> dict[str, Any]:
    """RFC 9728 OAuth 2.1 受保护资源元数据。"""
    origin = _public_origin(request)
    return {
        "resource": f"{origin}/mcp",
        "authorization_servers": [f"{origin}/auth/realms/ai-kb"],
        "bearer_methods_supported": ["header"],
        "scopes_supported": ["openid", "profile", "email"],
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


@discovery_router.post("/mcp")
async def mcp_jsonrpc_endpoint(
    request: Request,
    user: MCPUserDep,
    repo: MCPRepoDep,
    fga: MCPFgaDep,
) -> Response:
    """标准 MCP Streamable HTTP JSON-RPC 2.0 入口（initialize / tools/list / tools/call）。"""
    try:
        payload = await request.json()
    except ValueError:
        return Response(
            content=json.dumps(
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
            ),
            status_code=status.HTTP_400_BAD_REQUEST,
            media_type="application/json",
        )
    if not isinstance(payload, dict) or payload.get("jsonrpc") != "2.0":
        return Response(
            content=json.dumps(
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
            ),
            status_code=status.HTTP_400_BAD_REQUEST,
            media_type="application/json",
        )
    rpc_id = payload.get("id")
    method = str(payload.get("method") or "")
    params = payload.get("params") if isinstance(payload.get("params"), dict) else {}

    if method == "notifications/initialized":
        return Response(status_code=status.HTTP_202_ACCEPTED)

    if method == "initialize":
        result: dict[str, Any] = {
            "protocolVersion": "2025-11-25",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "ai-knowledge-mcp", "version": "0.1.0"},
        }
        return Response(
            content=json.dumps({"jsonrpc": "2.0", "id": rpc_id, "result": result}, ensure_ascii=False),
            media_type="application/json",
        )

    if method == "tools/list":
        result = {
            "tools": [
                {
                    "name": "search_knowledge",
                    "description": "多租户权限隔离的企业知识库只读检索，返回带出处引用的相关片段。",
                    "inputSchema": MCPSearchInput.model_json_schema(),
                }
            ]
        }
        return Response(
            content=json.dumps({"jsonrpc": "2.0", "id": rpc_id, "result": result}, ensure_ascii=False),
            media_type="application/json",
        )

    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments") or {}
        if name != "search_knowledge":
            return Response(
                content=json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": rpc_id,
                        "error": {"code": -32602, "message": f"Unknown tool: {name}"},
                    },
                    ensure_ascii=False,
                ),
                media_type="application/json",
            )
        try:
            data = await execute_mcp_search(
                arguments if isinstance(arguments, dict) else {},
                pinned_user=user,
                repo=repo,
                fga=fga,
            )
        except ValidationError as exc:
            return Response(
                content=json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": rpc_id,
                        "error": {"code": -32602, "message": "Invalid tool arguments", "data": exc.errors()},
                    },
                    ensure_ascii=False,
                    default=str,
                ),
                media_type="application/json",
            )
        return Response(
            content=json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": rpc_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
                        "structuredContent": data,
                        "isError": False,
                    },
                },
                ensure_ascii=False,
            ),
            media_type="application/json",
        )

    return Response(
        content=json.dumps(
            {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            },
            ensure_ascii=False,
        ),
        media_type="application/json",
    )
