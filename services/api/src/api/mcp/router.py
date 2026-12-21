"""受控 MCP 工具调用、JSON-RPC 2.0 /mcp 入口与 Server Card 发现端点（严格 extra=forbid + 服务端强钉死身份）。"""

import json
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, ValidationError

from api.auth.jwt import VerifiedUser
from api.authz.openfga_client import OpenFGAAuthzClient
from api.domains.ingest.pg_repository import PgKnowledgeRepository
from api.mcp.tools import (
    MCPAnalyticsInput,
    MCPGetDocumentInput,
    MCPListProjectsInput,
    MCPSearchInput,
    execute_mcp_analytics,
    execute_mcp_get_document,
    execute_mcp_list_projects,
    execute_mcp_search,
)

router = APIRouter(prefix="/api/v1/mcp", tags=["mcp"])
discovery_router = APIRouter(tags=["mcp-discovery"])

MCPToolName = Literal["search_knowledge", "list_projects", "get_document", "query_analytics"]

_TOOL_REGISTRY: dict[str, tuple[str, type[BaseModel], Any]] = {
    "search_knowledge": (
        "多租户权限隔离的企业知识库只读检索，支持按 project_id 过滤，返回带出处引用的相关片段。",
        MCPSearchInput,
        execute_mcp_search,
    ),
    "list_projects": (
        "列出当前已认证身份有权访问的知识库列表。",
        MCPListProjectsInput,
        execute_mcp_list_projects,
    ),
    "get_document": (
        "读取单篇已授权活跃文档的完整正文与版本信息。",
        MCPGetDocumentInput,
        execute_mcp_get_document,
    ),
    "query_analytics": (
        "执行受权限约束的确定性知识统计（按产品分类 / 状态 / 权威层级）。",
        MCPAnalyticsInput,
        execute_mcp_analytics,
    ),
}


class MCPToolCallRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool: MCPToolName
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
        "version": "0.2.0",
        "description": "多租户权限隔离的企业知识库只读检索、文档读取与确定性统计 MCP 服务（服务端强钉死身份）。",
        "endpoint": f"{origin}/mcp",
        "rest_endpoint": f"{origin}/api/v1/mcp/tools/call",
        "tools": list(_TOOL_REGISTRY.keys()),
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


@discovery_router.get("/.well-known/agent-card.json")
def a2a_agent_card(request: Request) -> dict[str, Any]:
    """A2A v1.0 只读权威证据 Agent Card（不新增未实现端点，严格复用现有 MCP 与 OIDC 鉴权）。"""
    origin = _public_origin(request)
    return {
        "name": "ai-knowledge-platform",
        "description": "多租户权限隔离的企业 AI 知识库只读权威证据 Agent：提供带出处引用、版本校验与安全拒答的知识检索、文档读取与确定性统计能力。",
        "version": "0.2.0",
        "supportedInterfaces": [
            {
                "url": f"{origin}/mcp",
                "protocolBinding": "JSONRPC",
            }
        ],
        "capabilities": {
            "streaming": False,
            "pushNotifications": False,
            "extensions": [],
        },
        "defaultInputModes": ["application/json", "text/plain"],
        "defaultOutputModes": ["application/json"],
        "documentationUrl": "https://guyue55.github.io/ai-knowledge-platform/llms.txt",
        "securitySchemes": {
            "openid_connect": {
                "type": "openIdConnect",
                "openIdConnectUrl": f"{origin}/auth/realms/ai-kb/.well-known/openid-configuration",
            }
        },
        "securityRequirements": [{"openid_connect": ["openid", "profile", "email"]}],
        "skills": [
            {
                "id": "knowledge-search",
                "name": "授权知识检索",
                "description": "按调用方身份与 OpenFGA 权限检索已发布、未被替代的知识片段并返回引用元数据。",
                "tags": ["rag", "search", "citations", "read-only"],
            },
            {
                "id": "document-read",
                "name": "授权文档读取",
                "description": "读取指定 active 且已发布版本的知识文档正文与元数据。",
                "tags": ["document", "read-only"],
            },
            {
                "id": "analytics-summary",
                "name": "确定性知识统计",
                "description": "按产品模块、入库状态或权威层级执行受权限范围约束的聚合统计。",
                "tags": ["analytics", "read-only"],
            },
        ],
    }


@router.post("/tools/call")
async def call_mcp_tool(
    body: MCPToolCallRequest,
    user: MCPUserDep,
    repo: MCPRepoDep,
    fga: MCPFgaDep,
) -> dict[str, Any]:
    _, _, handler = _TOOL_REGISTRY[body.tool]
    try:
        return await handler(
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
    """标准 MCP Streamable HTTP JSON-RPC 2.0 入口（initialize / ping / tools/list / tools/call）。"""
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

    if method == "ping":
        return Response(
            content=json.dumps({"jsonrpc": "2.0", "id": rpc_id, "result": {}}),
            media_type="application/json",
        )

    if method == "initialize":
        result: dict[str, Any] = {
            "protocolVersion": "2025-11-25",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "ai-knowledge-mcp", "version": "0.2.0"},
        }
        return Response(
            content=json.dumps({"jsonrpc": "2.0", "id": rpc_id, "result": result}, ensure_ascii=False),
            media_type="application/json",
        )

    if method == "tools/list":
        result = {
            "tools": [
                {
                    "name": name,
                    "description": desc,
                    "inputSchema": model_cls.model_json_schema(),
                }
                for name, (desc, model_cls, _) in _TOOL_REGISTRY.items()
            ]
        }
        return Response(
            content=json.dumps({"jsonrpc": "2.0", "id": rpc_id, "result": result}, ensure_ascii=False),
            media_type="application/json",
        )

    if method == "tools/call":
        name = str(params.get("name") or "")
        arguments = params.get("arguments") or {}
        entry = _TOOL_REGISTRY.get(name)
        if entry is None:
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
        _, _, handler = entry
        try:
            data = await handler(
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
