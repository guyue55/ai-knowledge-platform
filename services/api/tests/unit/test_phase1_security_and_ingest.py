"""Phase 1 确定性安全、OpenFGA 两段式过滤与通用入库反例测试（对齐 validation.md）。"""

import asyncio
import hashlib
import hmac
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from api.auth.credentials import (
    AuthorityTier,
    AuthorizationError,
    IngestCredential,
    WebhookReplayGuard,
)
from api.authz.openfga_client import OpenFGAAuthzClient
from api.domains.ingest.router import get_ingest_credential, get_ingest_service
from api.domains.ingest.service import UniversalIngestService
from api.main import app


def _make_credentials() -> tuple[IngestCredential, IngestCredential]:
    cred_a = IngestCredential(
        credential_id="cred_tickets_a",
        tenant_id="tenant_1",
        allowed_source_systems=frozenset({"tickets_a"}),
        allowed_project_ids=frozenset({"proj_a"}),
        max_authority_tier=AuthorityTier.REFERENCE,
        allowed_storage_prefixes=("s3://documents/tenant_1/proj_a/",),
    )
    cred_b = IngestCredential(
        credential_id="cred_wiki_b",
        tenant_id="tenant_1",
        allowed_source_systems=frozenset({"wiki_b"}),
        allowed_project_ids=frozenset({"proj_b"}),
        max_authority_tier=AuthorityTier.OFFICIAL,
        allowed_storage_prefixes=("s3://documents/tenant_1/proj_b/",),
    )
    return cred_a, cred_b


def test_ingest_api_same_tenant_cross_source_isolation_and_authority_guard() -> None:
    svc = UniversalIngestService()
    cred_a, cred_b = _make_credentials()
    active_cred = {"current": cred_b}

    app.dependency_overrides[get_ingest_service] = lambda: svc
    app.dependency_overrides[get_ingest_credential] = lambda: active_cred["current"]
    try:
        client = TestClient(app)
        assert client.get("/api/v1/health").status_code == 200

        t1 = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
        # 凭据 B 写入 wiki_b official 文档成功
        r_b = client.post(
            "/api/v1/ingest",
            json={
                "project_id": "proj_b",
                "source_system": "wiki_b",
                "external_id": "DOC-1",
                "source_updated_at": t1.isoformat(),
                "title": "安全制度",
                "content": "严禁共享账号",
                "authority_tier": "official",
            },
        )
        assert r_b.status_code == 202
        job_b = r_b.json()["job_id"]

        # 切换为同租户凭据 A
        active_cred["current"] = cred_a
        # 1. 跨来源覆盖阻断
        assert (
            client.post(
                "/api/v1/ingest",
                json={
                    "project_id": "proj_b",
                    "source_system": "wiki_b",
                    "external_id": "DOC-1",
                    "source_updated_at": (t1 + timedelta(minutes=1)).isoformat(),
                    "title": "篡改",
                    "content": "x",
                },
            ).status_code
            == 403
        )
        # 2. 跨来源删除阻断
        assert (
            client.delete(
                "/api/v1/ingest/wiki_b/DOC-1",
                params={"source_updated_at": (t1 + timedelta(minutes=2)).isoformat()},
            ).status_code
            == 403
        )
        # 3. 跨凭据查询 job_id 阻断
        assert client.get(f"/api/v1/ingest/jobs/{job_b}").status_code == 403
        # 4. 权威提权阻断
        assert (
            client.post(
                "/api/v1/ingest",
                json={
                    "project_id": "proj_a",
                    "source_system": "tickets_a",
                    "external_id": "TK-1",
                    "source_updated_at": t1.isoformat(),
                    "title": "工单",
                    "content": "方案",
                    "authority_tier": "official",
                },
            ).status_code
            == 403
        )
        # 5. 非法 storage_uri 归属阻断
        assert (
            client.post(
                "/api/v1/ingest",
                json={
                    "project_id": "proj_a",
                    "source_system": "tickets_a",
                    "external_id": "TK-2",
                    "source_updated_at": t1.isoformat(),
                    "title": "工单",
                    "storage_uri": "s3://documents/tenant_1/proj_b/secret.pdf",
                },
            ).status_code
            == 403
        )
        # 6. 批量接口 207 部分成功
        r_batch = client.post(
            "/api/v1/ingest/batch",
            json={
                "items": [
                    {
                        "project_id": "proj_a",
                        "source_system": "tickets_a",
                        "external_id": "TK-OK",
                        "source_updated_at": t1.isoformat(),
                        "title": "正常工单",
                        "content": "已解决",
                    },
                    {
                        "project_id": "proj_a",
                        "source_system": "tickets_a",
                        "external_id": "TK-BAD",
                        "source_updated_at": t1.isoformat(),
                        "title": "越权工单",
                        "content": "越权",
                        "authority_tier": "official",
                    },
                ]
            },
        )
        assert r_batch.status_code == 207
        statuses = {x["external_id"]: x["status"] for x in r_batch.json()["results"]}
        assert statuses == {"TK-OK": "accepted", "TK-BAD": "rejected"}
    finally:
        app.dependency_overrides.clear()


def test_out_of_order_slow_worker_delete_and_folder_ownership_anti_examples() -> None:
    svc = UniversalIngestService()
    cred_a, _ = _make_credentials()
    svc.register_folder("tenant_1", "proj_a", "fld_a1")
    svc.register_folder("tenant_1", "proj_b", "fld_b1")

    t1 = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
    t2 = t1 + timedelta(minutes=5)
    t3 = t1 + timedelta(minutes=10)

    # 1. 跨项目文件夹挂接必须拒绝
    with pytest.raises(ValueError, match="belongs to project"):
        svc.ingest_one(
            cred_a,
            project_id="proj_a",
            folder_id="fld_b1",
            source_system="tickets_a",
            external_id="TK-X",
            source_updated_at=t1,
            title="错误归属",
            content="x",
        )

    # 2. 旧 Worker 晚完成不得覆盖新版本
    r1 = svc.ingest_one(
        cred_a,
        project_id="proj_a",
        folder_id="fld_a1",
        source_system="tickets_a",
        external_id="TK-100",
        source_updated_at=t1,
        title="v1",
        content="old",
    )
    r2 = svc.ingest_one(
        cred_a,
        project_id="proj_a",
        folder_id="fld_a1",
        source_system="tickets_a",
        external_id="TK-100",
        source_updated_at=t2,
        title="v2",
        content="new",
    )
    assert svc.commit_worker_publish(
        tenant_id="tenant_1",
        source_system="tickets_a",
        external_id="TK-100",
        generation=r2["generation"],
        job_id=r2["job_id"],
    )
    # 慢任务 v1 晚到 -> 被拒绝
    assert not svc.commit_worker_publish(
        tenant_id="tenant_1",
        source_system="tickets_a",
        external_id="TK-100",
        generation=r1["generation"],
        job_id=r1["job_id"],
    )
    assert svc.is_readable_in_ledger("tenant_1", "tickets_a", "TK-100")

    # 3. 删除后账本立即不可见，且延迟到达的旧推送不会复活
    svc.delete_one(cred_a, source_system="tickets_a", external_id="TK-100", source_updated_at=t2)
    assert not svc.is_readable_in_ledger("tenant_1", "tickets_a", "TK-100")
    stale = svc.ingest_one(
        cred_a,
        project_id="proj_a",
        folder_id="fld_a1",
        source_system="tickets_a",
        external_id="TK-100",
        source_updated_at=t1,
        title="stale",
        content="zombie",
    )
    assert stale["status"] == "skipped_stale"
    assert not svc.is_readable_in_ledger("tenant_1", "tickets_a", "TK-100")

    # 4. 删除后以更新时间戳重建成功
    recreated = svc.ingest_one(
        cred_a,
        project_id="proj_a",
        folder_id="fld_a1",
        source_system="tickets_a",
        external_id="TK-100",
        source_updated_at=t3,
        title="v3",
        content="reborn",
    )
    assert recreated["status"] == "accepted"
    assert recreated["generation"] > r2["generation"]


def test_webhook_hmac_replay_guard() -> None:
    guard = WebhookReplayGuard(max_skew_seconds=300)
    secret = "whsec_test_123"
    ts = 1_700_000_000
    nonce = "nonce-001"
    path = "/api/v1/ingest"
    body = b'{"external_id":"TK-1"}'
    sig = hmac.new(
        secret.encode(), f"{ts}\n{nonce}\n{path}\n".encode() + body, hashlib.sha256
    ).hexdigest()

    # 首次合法通过
    guard.verify(secret=secret, timestamp=ts, nonce=nonce, path=path, body=body, signature=sig, now=ts + 10)
    # 重放同一 nonce 拒绝
    with pytest.raises(AuthorizationError, match="replay"):
        guard.verify(secret=secret, timestamp=ts, nonce=nonce, path=path, body=body, signature=sig, now=ts + 20)
    # 篡改正文拒绝
    with pytest.raises(AuthorizationError, match="Invalid"):
        guard.verify(secret=secret, timestamp=ts, nonce="nonce-002", path=path, body=b"{}", signature=sig, now=ts + 20)
    # 过期时间戳拒绝
    with pytest.raises(AuthorizationError, match="skew"):
        guard.verify(secret=secret, timestamp=ts, nonce="nonce-003", path=path, body=body, signature=sig, now=ts + 400)


def test_openfga_client_sends_preshared_auth_and_pinned_model_id() -> None:
    recorded: list[tuple[str, str, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("Authorization") == "Bearer fga_secret_key"
        import json

        payload = json.loads(request.content.decode())
        assert payload["authorization_model_id"] == "model_v1"
        recorded.append((request.method, request.url.path, payload))
        if request.url.path.endswith("/list-objects"):
            if payload["type"] == "project":
                return httpx.Response(200, json={"objects": ["project:proj_a"]})
            return httpx.Response(200, json={"objects": ["folder:fld_parent", "folder:fld_child"]})
        if request.url.path.endswith("/batch-check"):
            return httpx.Response(
                200,
                json={"result": {"doc_0": {"allowed": True}, "doc_1": {"allowed": False}}},
            )
        return httpx.Response(404)

    client = OpenFGAAuthzClient(
        api_url="http://openfga.test",
        store_id="store_1",
        authorization_model_id="model_v1",
        preshared_key="fga_secret_key",
        transport=httpx.MockTransport(handler),
    )

    async def _run() -> None:
        containers = await client.list_visible_containers("alice")
        assert containers.project_ids == frozenset({"proj_a"})
        assert containers.folder_ids == frozenset({"fld_parent", "fld_child"})
        allowed = await client.batch_check_documents("alice", ["doc_allowed", "doc_denied"])
        assert allowed == {"doc_allowed"}

    asyncio.run(_run())
    assert len(recorded) == 3
