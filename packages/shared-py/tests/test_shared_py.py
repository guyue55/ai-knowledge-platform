"""shared-py 核心安全原语单元测试（RLS 上下文绑定与确定性切片指纹）。"""

import asyncio
from unittest.mock import AsyncMock

import pytest
from shared_py.chunking.fingerprint import chunk_fingerprint, sha256_text
from shared_py.db.rls import set_tenant_context


def test_chunk_fingerprint_is_deterministic_and_isolated_by_version_and_doc() -> None:
    base = {
        "tenant_id": "tenant_a",
        "document_id": "doc_1",
        "document_version": 1,
        "heading_path": "总则 > 权限",
        "chunk_text": "项目默认私密。",
        "chunker_version": "v1",
        "context_version": "v1",
        "embedding_version": "bge-m3-v1",
    }
    fp1 = chunk_fingerprint(**base)
    fp2 = chunk_fingerprint(**base)
    assert fp1 == fp2

    # 不同文档、不同版本、不同上下文/模型版本均必须产生不同指纹
    assert chunk_fingerprint(**{**base, "document_id": "doc_2"}) != fp1
    assert chunk_fingerprint(**{**base, "document_version": 2}) != fp1
    assert chunk_fingerprint(**{**base, "context_version": "v2"}) != fp1
    assert chunk_fingerprint(**{**base, "embedding_version": "bge-m3-v2"}) != fp1
    assert len(sha256_text("hello")) == 64


def test_set_tenant_context_rejects_empty_tenant_and_uses_set_local() -> None:
    mock_session = AsyncMock()

    with pytest.raises(ValueError, match="tenant_id"):
        asyncio.run(set_tenant_context(mock_session, "   "))
    mock_session.execute.assert_not_called()

    asyncio.run(set_tenant_context(mock_session, "tenant_a"))
    mock_session.execute.assert_awaited_once()
    sql_arg, params_arg = mock_session.execute.call_args.args
    assert "set_config('app.tenant_id', :tenant_id, true)" in str(sql_arg)
    assert params_arg == {"tenant_id": "tenant_a"}
