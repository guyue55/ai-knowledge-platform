"""实机端到端集成测试：PG17 + PgBouncer (SET LOCAL RLS) + pg_bigm + OpenFGA (preshared) + FastAPI。

运行方式（需本地核心 9 容器已启动）：
  RUN_LIVE_E2E=1 PYTHONPATH=../../services/ingestion/src uv run pytest tests/integration/test_live_e2e.py -v
"""

import os
import uuid
from datetime import UTC, datetime

import httpx
import pytest
from shared_py.db.rls import tenant_transaction
from shared_py.ingestion.distill import process_ingestion_record
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from api.authz.openfga_client import OpenFGAAuthzClient
from api.domains.ingest.pg_repository import PgKnowledgeRepository
from api.domains.qa.router import (
    QAUser,
    get_openfga_client,
    get_pg_repo,
    get_qa_user,
)
from api.main import app

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_LIVE_E2E") != "1",
    reason="Set RUN_LIVE_E2E=1 with live core 9 Docker containers running",
)


@pytest.mark.asyncio
async def test_live_e2e_multi_tenant_subtree_distill_revocation_and_tombstone() -> None:
    db_url = os.environ.get(
        "DATABASE_URL",
        "postgresql+asyncpg://app_runtime:rt_dev%27pass_2026@127.0.0.1:6432/app_db",
    )
    fga_url = os.environ.get("OPENFGA_API_URL", "http://127.0.0.1:8082")
    fga_key = os.environ.get("OPENFGA_PRESHARED_KEYS", "change_me_openfga_preshared_key")
    store_id = os.environ["OPENFGA_STORE_ID"]
    model_id = os.environ["OPENFGA_MODEL_ID"]

    run_id = uuid.uuid4().hex[:8]
    tenant_a = f"ta_{run_id}"
    tenant_b = f"tb_{run_id}"
    proj_pub = f"proj_pub_{run_id}"
    proj_priv = f"proj_priv_{run_id}"
    proj_b = f"proj_b_{run_id}"
    fld_parent = f"fld_p_{run_id}"
    fld_child = f"fld_c_{run_id}"
    alice = f"alice_{run_id}"
    bob = f"bob_{run_id}"

    engine = create_async_engine(db_url, pool_size=2, max_overflow=0)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    repo = PgKnowledgeRepository(session_factory)
    fga = OpenFGAAuthzClient(
        api_url=fga_url,
        store_id=store_id,
        authorization_model_id=model_id,
        preshared_key=fga_key,
    )

    try:
        # 1. 初始化双租户、公开/私密项目与父子嵌套文件夹
        async with tenant_transaction(session_factory, tenant_a) as s:
            await s.execute(text("INSERT INTO public.tenants (id, name) VALUES (:id, 'Tenant A')"), {"id": tenant_a})
            await s.execute(
                text("INSERT INTO public.projects (id, tenant_id, name, is_public) VALUES (:id, :t, '公开库', true)"),
                {"id": proj_pub, "t": tenant_a},
            )
            await s.execute(
                text("INSERT INTO public.projects (id, tenant_id, name, is_public) VALUES (:id, :t, '私密排障', false)"),
                {"id": proj_priv, "t": tenant_a},
            )
            await s.execute(
                text("INSERT INTO public.folders (id, tenant_id, project_id, parent_id, name) VALUES (:id, :t, :p, NULL, '父目录')"),
                {"id": fld_parent, "t": tenant_a, "p": proj_priv},
            )
            await s.execute(
                text("INSERT INTO public.folders (id, tenant_id, project_id, parent_id, name) VALUES (:id, :t, :p, :par, '子目录')"),
                {"id": fld_child, "t": tenant_a, "p": proj_priv, "par": fld_parent},
            )

        async with tenant_transaction(session_factory, tenant_b) as s:
            await s.execute(text("INSERT INTO public.tenants (id, name) VALUES (:id, 'Tenant B')"), {"id": tenant_b})
            await s.execute(
                text("INSERT INTO public.projects (id, tenant_id, name, is_public) VALUES (:id, :t, '租户B机密', false)"),
                {"id": proj_b, "t": tenant_b},
            )

        # 2. 实库复合外键校验：把属于 proj_priv 的 fld_child 挂到 proj_pub 文档 -> PG17 必须抛 IntegrityError
        with pytest.raises(IntegrityError):
            await repo.upsert_and_index(
                tenant_id=tenant_a,
                credential_id="cred_a",
                project_id=proj_pub,
                folder_id=fld_child,
                source_system="wiki",
                external_id="BAD-FK",
                source_updated_at=datetime.now(UTC),
                title="错误归属",
                ingest_mode="raw",
                authority_tier="official",
                provenance={},
                metadata={},
                prepared_status="indexed",
                prepared_chunks=[],
            )

        now = datetime.now(UTC)
        # 3A. 入库已结案含 PII 的工单（distill -> 脱敏 + 知识卡）到私密子文件夹 fld_child
        ticket_dec = process_ingestion_record(
            tenant_id=tenant_a,
            document_id=f"tmp_{run_id}_1",
            document_version=1,
            title="PgBouncer 连接池耗尽排障",
            content="客户手机 13912345678，密钥 sk-live1234567890abcd。\n根因：事务池连接上限过低。\n解决方案：调高 DEFAULT_POOL_SIZE 并启用 SET LOCAL 隔离。",
            ingest_mode="distill",
            provenance={"source_url": "https://nexusflow.local/tickets/999"},
            metadata={"status": "done"},
        )
        assert ticket_dec.status == "indexed"
        r_ticket = await repo.upsert_and_index(
            tenant_id=tenant_a,
            credential_id="cred_a",
            project_id=proj_priv,
            folder_id=fld_child,
            source_system="nexusflow_tickets",
            external_id="TK-999",
            source_updated_at=now,
            title="PgBouncer 连接池耗尽排障",
            ingest_mode="distill",
            authority_tier="reference",
            provenance={"source_url": "https://nexusflow.local/tickets/999"},
            metadata=ticket_dec.redacted_metadata,
            prepared_status=ticket_dec.status,
            prepared_chunks=[(c.chunk_id, c.heading_path, c.content) for c in ticket_dec.chunks],
        )

        # 3B. 入库未结案工单（distill -> Quality Gate discard，不写切片）
        open_dec = process_ingestion_record(
            tenant_id=tenant_a,
            document_id=f"tmp_{run_id}_2",
            document_version=1,
            title="未结案排查",
            content="根因还没找到，先重启试试方案。",
            ingest_mode="distill",
            provenance={},
            metadata={"status": "in_progress"},
        )
        assert open_dec.status == "discarded"
        r_open = await repo.upsert_and_index(
            tenant_id=tenant_a,
            credential_id="cred_a",
            project_id=proj_priv,
            folder_id=fld_child,
            source_system="nexusflow_tickets",
            external_id="TK-OPEN",
            source_updated_at=now,
            title="未结案排查",
            ingest_mode="distill",
            authority_tier="reference",
            provenance={},
            metadata={},
            prepared_status=open_dec.status,
            prepared_chunks=[],
        )
        assert r_open["chunk_count"] == 0

        # 3C. 入库公开正式 SOP（raw, official）到 proj_pub
        sop_dec = process_ingestion_record(
            tenant_id=tenant_a,
            document_id=f"tmp_{run_id}_3",
            document_version=1,
            title="多租户安全规范",
            content="# 安全红线\n所有业务查询必须使用 SET LOCAL 绑定租户上下文。",
            ingest_mode="raw",
            provenance={"source_url": "https://wiki.local/sop-security"},
            metadata={},
        )
        r_sop = await repo.upsert_and_index(
            tenant_id=tenant_a,
            credential_id="cred_a",
            project_id=proj_pub,
            folder_id=None,
            source_system="wiki",
            external_id="SOP-1",
            source_updated_at=now,
            title="多租户安全规范",
            ingest_mode="raw",
            authority_tier="official",
            provenance={"source_url": "https://wiki.local/sop-security"},
            metadata={},
            prepared_status=sop_dec.status,
            prepared_chunks=[(c.chunk_id, c.heading_path, c.content) for c in sop_dec.chunks],
        )

        # 3D. 入库租户 B 机密文档（验证 RLS 跨租户 0 泄露）
        b_dec = process_ingestion_record(
            tenant_id=tenant_b,
            document_id=f"tmp_{run_id}_4",
            document_version=1,
            title="租户B PgBouncer 机密配置",
            content="# 机密\nPgBouncer 调优参数仅限租户B内部使用。",
            ingest_mode="raw",
            provenance={},
            metadata={},
        )
        await repo.upsert_and_index(
            tenant_id=tenant_b,
            credential_id="cred_b",
            project_id=proj_b,
            folder_id=None,
            source_system="wiki",
            external_id="B-SECRET",
            source_updated_at=now,
            title="租户B PgBouncer 机密配置",
            ingest_mode="raw",
            authority_tier="official",
            provenance={},
            metadata={},
            prepared_status=b_dec.status,
            prepared_chunks=[(c.chunk_id, c.heading_path, c.content) for c in b_dec.chunks],
        )

        # 4. 写入真实 OpenFGA 授权关系：
        #    - bob 仅是 tenant_a#member（可见公开项目 proj_pub，不可见私密项目 proj_priv）
        #    - alice 获直授父文件夹 fld_parent（应继承看见子文件夹 fld_child 里的工单卡）
        fga_headers = {"Authorization": f"Bearer {fga_key}"}
        async with httpx.AsyncClient(base_url=fga_url, headers=fga_headers, timeout=10.0) as hc:
            await hc.post(
                f"/stores/{store_id}/write",
                json={
                    "authorization_model_id": model_id,
                    "writes": {
                        "tuple_keys": [
                            {"user": f"user:{bob}", "relation": "member", "object": f"tenant:{tenant_a}"},
                            {"user": f"tenant:{tenant_a}", "relation": "tenant", "object": f"project:{proj_pub}"},
                            {"user": f"tenant:{tenant_a}#member", "relation": "viewer", "object": f"project:{proj_pub}"},
                            {"user": f"tenant:{tenant_a}", "relation": "tenant", "object": f"project:{proj_priv}"},
                            {"user": f"project:{proj_priv}", "relation": "project", "object": f"folder:{fld_parent}"},
                            {"user": f"folder:{fld_parent}", "relation": "parent", "object": f"folder:{fld_child}"},
                            {"user": f"folder:{fld_child}", "relation": "folder", "object": f"document:{r_ticket['document_id']}"},
                            {"user": f"project:{proj_pub}", "relation": "project", "object": f"document:{r_sop['document_id']}"},
                            {"user": f"user:{alice}", "relation": "viewer", "object": f"folder:{fld_parent}"},
                        ]
                    },
                },
            )

        # 5. 通过真实 FastAPI /api/v1/qa/query 端到端验证问答、脱敏、隔离与撤权
        active_user = {"current": QAUser(user_id=alice, tenant_id=tenant_a)}
        app.dependency_overrides[get_qa_user] = lambda: active_user["current"]
        app.dependency_overrides[get_pg_repo] = lambda: repo
        app.dependency_overrides[get_openfga_client] = lambda: fga
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                # 5A. alice 查 PgBouncer 排障 -> 命中子文件夹提炼卡、带溯源、PII 已脱敏、0 泄露租户 B
                qa_alice = await client.post("/api/v1/qa/query", json={"question": "PgBouncer 连接池耗尽"})
                assert qa_alice.status_code == 200
                data_a = qa_alice.json()
                assert data_a["refused"] is False
                assert len(data_a["citations"]) == 1
                assert data_a["citations"][0]["document_id"] == r_ticket["document_id"]
                assert data_a["citations"][0]["source_url"] == "https://nexusflow.local/tickets/999"
                assert "13912345678" not in data_a["answer"]
                assert "sk-live1234567890abcd" not in data_a["answer"]
                assert "租户B" not in data_a["answer"]

                # 5B. bob（无私密项目/文件夹权限）查同一工单 -> 必须拒答、0 引用
                active_user["current"] = QAUser(user_id=bob, tenant_id=tenant_a)
                qa_bob_priv = await client.post("/api/v1/qa/query", json={"question": "PgBouncer 连接池耗尽"})
                assert qa_bob_priv.json()["refused"] is True
                assert qa_bob_priv.json()["citations"] == []

                # 5C. bob 查公开 SOP -> 命中 official 文档
                qa_bob_sop = await client.post("/api/v1/qa/query", json={"question": "SET LOCAL 租户上下文"})
                assert qa_bob_sop.json()["refused"] is False
                assert qa_bob_sop.json()["citations"][0]["document_id"] == r_sop["document_id"]

                # 5D. 撤回 alice 对父文件夹权限 -> 立刻重查必须拒答、0 引用！
                async with httpx.AsyncClient(base_url=fga_url, headers=fga_headers, timeout=10.0) as hc:
                    await hc.post(
                        f"/stores/{store_id}/write",
                        json={
                            "authorization_model_id": model_id,
                            "deletes": {
                                "tuple_keys": [
                                    {"user": f"user:{alice}", "relation": "viewer", "object": f"folder:{fld_parent}"}
                                ]
                            },
                        },
                    )
                active_user["current"] = QAUser(user_id=alice, tenant_id=tenant_a)
                qa_alice_revoked = await client.post("/api/v1/qa/query", json={"question": "PgBouncer 连接池耗尽"})
                assert qa_alice_revoked.json()["refused"] is True
                assert qa_alice_revoked.json()["citations"] == []

                # 5E. 墓碑删除公开 SOP -> bob 立刻重查必须拒答、0 引用！
                await repo.delete_document(
                    tenant_id=tenant_a,
                    credential_id="cred_a",
                    source_system="wiki",
                    external_id="SOP-1",
                    source_updated_at=datetime.now(UTC),
                )
                active_user["current"] = QAUser(user_id=bob, tenant_id=tenant_a)
                qa_bob_deleted = await client.post("/api/v1/qa/query", json={"question": "SET LOCAL 租户上下文"})
                assert qa_bob_deleted.json()["refused"] is True
                assert qa_bob_deleted.json()["citations"] == []
        finally:
            app.dependency_overrides.clear()
    finally:
        await engine.dispose()
