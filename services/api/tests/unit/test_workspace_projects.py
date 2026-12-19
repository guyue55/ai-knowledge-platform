"""核对空间身份与可见、可写知识库的独立权限契约。"""

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

import httpx
import pytest
from fastapi import HTTPException

from api.auth.jwt import VerifiedUser
from api.domains.workspace.router import (
    CreateProjectRequest,
    ProjectNameRequest,
    create_private_project,
    get_workspace_identity,
    list_visible_projects,
    list_writable_projects,
    rename_project,
)

ACTOR = VerifiedUser("alice", "tenant_a", "sub-a")


@pytest.mark.asyncio
@pytest.mark.parametrize("relation", ["viewer", "editor"])
async def test_workspace_project_options_resolve_distinct_relations(monkeypatch, relation):
    fga = SimpleNamespace(list_project_ids=AsyncMock(return_value=frozenset({"project_a"})))
    execute = AsyncMock(return_value=SimpleNamespace(mappings=lambda: SimpleNamespace(
        all=lambda: [{"id": "project_a", "name": "通用文档", "is_public": False}]
    )))

    @asynccontextmanager
    async def transaction(_sf, tenant_id):
        assert tenant_id == ACTOR.tenant_id
        yield SimpleNamespace(execute=execute)

    monkeypatch.setattr("api.domains.workspace.router.tenant_transaction", transaction)
    read = list_visible_projects if relation == "viewer" else list_writable_projects
    assert (await read(ACTOR, None, fga))["projects"][0]["id"] == "project_a"
    fga.list_project_ids.assert_awaited_once_with("alice", relation=relation)
    assert execute.await_args.args[1] == {"tenant_id": "tenant_a", "ids": ["project_a"]}


@pytest.mark.asyncio
async def test_viewer_without_editor_has_no_writable_options():
    fga = SimpleNamespace(list_project_ids=AsyncMock(return_value=frozenset()))
    assert await list_writable_projects(ACTOR, None, fga) == {"projects": []}
    fga.list_project_ids.assert_awaited_once_with(ACTOR.user_id, relation="editor")


@pytest.mark.asyncio
async def test_identity_reads_own_tenant_and_never_guesses_role_on_outage(monkeypatch):
    execute = AsyncMock(return_value=SimpleNamespace(scalar_one_or_none=lambda: "示例空间"))

    @asynccontextmanager
    async def transaction(_sf, tenant_id):
        assert tenant_id == "tenant_a"
        yield SimpleNamespace(execute=execute)

    monkeypatch.setattr("api.domains.workspace.router.tenant_transaction", transaction)
    fga = SimpleNamespace(check_relation=AsyncMock(side_effect=httpx.ConnectError("测试断连")))
    assert await get_workspace_identity(ACTOR, None, fga) == {"workspace_name": "示例空间", "role": None}
    assert execute.await_args.args[1] == {"tenant_id": "tenant_a"}
    fga.check_relation.side_effect = [False, True]
    assert (await get_workspace_identity(ACTOR, None, fga))["role"] == "member"


@pytest.mark.asyncio
async def test_create_private_project_recovers_retry_without_duplicate_audit(monkeypatch):
    projects = {}
    events = []

    async def execute(statement, params):
        key = params["id"]
        assert params["t"] == ACTOR.tenant_id
        if str(statement).startswith("INSERT"):
            assert params["pub"] is False
            row = None
            if key not in projects:
                row = {
                    "id": key,
                    "name": params["name"],
                    "description": params["desc"],
                    "is_public": params["pub"],
                }
                projects[key] = row
        else:
            assert "a.detail->>'name' = :name" in str(statement)
            row = projects.get(key) if any(
                event.resource_id == key and event.detail["name"] == params["name"] for event in events
            ) else None
        return SimpleNamespace(mappings=lambda: SimpleNamespace(first=lambda: row))

    @asynccontextmanager
    async def transaction(_sf, tenant_id):
        assert tenant_id == ACTOR.tenant_id
        yield SimpleNamespace(execute=execute, add=events.append)

    monkeypatch.setattr("api.domains.workspace.router.tenant_transaction", transaction)
    fga = SimpleNamespace(
        check_relation=AsyncMock(return_value=True),
        project_has_tenant=AsyncMock(side_effect=[False, False, False, True, True, True]),
        write_project_tenant=AsyncMock(side_effect=[httpx.ReadTimeout("测试断连"), None]),
    )
    body = CreateProjectRequest(name="  文档资料  ", request_id=UUID(int=1))

    with pytest.raises(HTTPException) as failure:
        await create_private_project(body, ACTOR, None, fga)
    assert failure.value.status_code == 503

    result = await create_private_project(body, ACTOR, None, fga)
    repeated = await create_private_project(body, ACTOR, None, fga)
    assert repeated == result == next(iter(projects.values()))
    assert result["name"] == "文档资料"
    assert not result["is_public"]
    assert len(projects) == len(events) == 1
    assert events[0].action == "project:creation_requested"
    assert fga.write_project_tenant.await_count == 2

    projects[result["id"]]["name"] = "另一个管理员改名"
    replay = await create_private_project(body, ACTOR, None, fga)
    assert replay["id"] == result["id"]
    assert replay["name"] == "另一个管理员改名"
    assert len(events) == 1
    with pytest.raises(HTTPException) as conflict:
        await create_private_project(body.model_copy(update={"name": "其他请求内容"}), ACTOR, None, fga)
    assert conflict.value.status_code == 409


@pytest.mark.asyncio
async def test_create_and_rename_require_space_admin():
    fga = SimpleNamespace(check_relation=AsyncMock(return_value=False))
    with pytest.raises(HTTPException) as create_denied:
        await create_private_project(CreateProjectRequest(name="文档", request_id=UUID(int=2)), ACTOR, None, fga)
    with pytest.raises(HTTPException) as rename_denied:
        await rename_project("project_a", ProjectNameRequest(name="文档"), ACTOR, None, fga)
    assert create_denied.value.status_code == rename_denied.value.status_code == 403


@pytest.mark.asyncio
async def test_rename_cannot_find_project_outside_tenant(monkeypatch):
    execute = AsyncMock(return_value=SimpleNamespace(mappings=lambda: SimpleNamespace(first=lambda: None)))

    @asynccontextmanager
    async def transaction(_sf, tenant_id):
        assert tenant_id == ACTOR.tenant_id
        yield SimpleNamespace(execute=execute)

    monkeypatch.setattr("api.domains.workspace.router.tenant_transaction", transaction)
    fga = SimpleNamespace(check_relation=AsyncMock(return_value=True))
    with pytest.raises(HTTPException) as not_found:
        await rename_project("other_project", ProjectNameRequest(name="新名称"), ACTOR, None, fga)
    assert not_found.value.status_code == 404
    assert execute.await_args.args[1] == {"id": "other_project", "t": "tenant_a"}


@pytest.mark.asyncio
async def test_openfga_project_readback_accepts_unconditional_tuple_with_null_condition():
    from api.authz.openfga_client import OpenFGAAuthzClient

    relation = {"user": "tenant:tenant_a", "relation": "tenant", "object": "project:project_a"}
    transport = httpx.MockTransport(lambda _: httpx.Response(
        200, json={"tuples": [{"key": {**relation, "condition": None}}]},
    ))
    client = OpenFGAAuthzClient(
        api_url="http://example.invalid", store_id="fixture", authorization_model_id="v1",
        preshared_key="fixture", transport=transport,
    )
    assert await client.project_has_tenant("project_a", "tenant_a")
    assert not await client.project_has_tenant("project_other", "tenant_a")
