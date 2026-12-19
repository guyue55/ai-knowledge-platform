"""核对空间身份与可见、可写知识库的独立权限契约。"""

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from api.auth.jwt import VerifiedUser
from api.domains.workspace.router import (
    get_workspace_identity,
    list_visible_projects,
    list_writable_projects,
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
