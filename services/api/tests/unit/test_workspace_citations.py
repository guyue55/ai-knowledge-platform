"""校验文档引用随当前版本读取，并保留详情接口的授权边界。"""

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from api.auth.jwt import VerifiedUser
from api.domains.workspace.router import get_authorized_document


@pytest.mark.asyncio
@pytest.mark.parametrize("chunk_id", [None, "current", "previous_or_other"])
async def test_workspace_citation_only_reads_current_document_version(monkeypatch, chunk_id):
    doc = {"id": "doc_a", "current_version": 2}
    chunk = {"id": "current", "heading_path": "标题 > 步骤", "content": "已授权正文"}

    async def execute(statement, params):
        query = str(statement)
        assert params["id"] == doc["id"]
        if "FROM public.documents" in query:
            return SimpleNamespace(mappings=lambda: SimpleNamespace(first=lambda: doc))
        if "FROM public.knowledge_reviews" in query:
            return SimpleNamespace(first=lambda: None)
        assert "document_id = :id AND document_version = :version AND status = 'active'" in query
        assert params["version"] == doc["current_version"]
        return SimpleNamespace(mappings=lambda: SimpleNamespace(all=lambda: [chunk]))

    @asynccontextmanager
    async def transaction(_factory, tenant_id):
        assert tenant_id == "tenant_a"
        yield SimpleNamespace(execute=execute)

    monkeypatch.setattr("api.domains.workspace.router.tenant_transaction", transaction)
    fga = SimpleNamespace(batch_check_documents=AsyncMock(return_value={"doc_a"}))
    result = await get_authorized_document(
        "doc_a", VerifiedUser("alice", "tenant_a", "alice"), None, fga, chunk_id
    )
    fga.batch_check_documents.assert_awaited_once_with("alice", ["doc_a"])
    assert result["content"] == chunk["content"]
    if chunk_id == "current":
        assert result["focused_chunk"] == chunk
    elif chunk_id:
        assert result["focused_chunk"] is None
    else:
        assert "focused_chunk" not in result


@pytest.mark.asyncio
async def test_workspace_citation_denied_before_database_use():
    fga = SimpleNamespace(batch_check_documents=AsyncMock(return_value=set()))
    with pytest.raises(HTTPException) as denied:
        await get_authorized_document(
            "doc_a", VerifiedUser("alice", "tenant_a", "alice"), None, fga, "current"
        )
    assert denied.value.status_code == 403
