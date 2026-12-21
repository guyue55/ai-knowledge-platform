"""AI 原生发现端点（A2A Agent Card）与知识胶囊（SKILL.md zip）导出契约与安全测试。"""

from __future__ import annotations

import io
import zipfile
from types import SimpleNamespace

import pytest
import yaml
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from api.domains.workspace.router import (
    _build_skill_bundle_zip,
    _safe_slug,
    export_project_skill_bundle,
)
from api.mcp.router import discovery_router


def test_a2a_agent_card_has_v1_required_fields() -> None:
    app = FastAPI()
    app.include_router(discovery_router)
    client = TestClient(app)

    resp = client.get(
        "/.well-known/agent-card.json",
        headers={"x-forwarded-proto": "https", "x-forwarded-host": "kb.example.com"},
    )
    assert resp.status_code == 200
    card = resp.json()

    required = {
        "name",
        "description",
        "version",
        "supportedInterfaces",
        "capabilities",
        "defaultInputModes",
        "defaultOutputModes",
        "skills",
    }
    assert required.issubset(card.keys())
    assert card["supportedInterfaces"][0]["url"] == "https://kb.example.com/mcp"
    assert card["supportedInterfaces"][0]["protocolBinding"] == "JSONRPC"
    assert len(card["skills"]) >= 1
    for skill in card["skills"]:
        assert {"id", "name", "description", "tags"}.issubset(skill.keys())
    assert "openid_connect" in card["securitySchemes"]


def test_skill_bundle_zip_redacts_pii_and_forbids_allowed_tools() -> None:
    filename, raw_zip = _build_skill_bundle_zip(
        project_id="proj_demo_01",
        project_name='包含 "引号" 与联系邮箱 ops@example.com 的库',
        authority_tier="curated",
        documents=[
            {
                "id": "../../etc/passwd",
                "title": "排障手册 user@example.com",
                "authority_tier": "official",
                "current_version": 2,
                "content": "请联系 admin@example.com 获取帮助。",
            }
        ],
    )
    assert filename == "kb-proj_demo_01.zip"

    with zipfile.ZipFile(io.BytesIO(raw_zip), "r") as zf:
        names = zf.namelist()
        assert "SKILL.md" in names
        ref_names = [n for n in names if n.startswith("references/")]
        assert len(ref_names) == 1
        assert ".." not in ref_names[0]

        skill_md = zf.read("SKILL.md").decode("utf-8")
        assert skill_md.startswith("---\n")
        frontmatter_raw = skill_md.split("---\n", 2)[1]
        frontmatter = yaml.safe_load(frontmatter_raw)
        assert "allowed-tools" not in frontmatter
        assert frontmatter["metadata"]["doc_count"] == 1
        assert "ops@example.com" not in skill_md
        assert "user@example.com" not in skill_md

        ref_md = zf.read(ref_names[0]).decode("utf-8")
        assert "user@example.com" not in ref_md
        assert "admin@example.com" not in ref_md
        assert "[REDACTED_EMAIL]" in ref_md

    assert ".." not in _safe_slug("../../etc/passwd")


@pytest.mark.asyncio
async def test_export_skill_rejects_unauthorized_project() -> None:
    class _DenyFga:
        async def check_relation(self, **_kwargs: object) -> bool:
            return False

    user = SimpleNamespace(tenant_id="tenant_demo", user_id="u_outsider")
    with pytest.raises(HTTPException) as exc_info:
        await export_project_skill_bundle(
            project_id="proj_secret",
            user=user,  # type: ignore[arg-type]
            sf=None,  # type: ignore[arg-type]
            fga=_DenyFga(),  # type: ignore[arg-type]
        )
    assert exc_info.value.status_code == 403


def test_skill_bundle_deduplicates_colliding_doc_slugs() -> None:
    _, raw_zip = _build_skill_bundle_zip(
        project_id="proj_dup",
        project_name="重复标识测试",
        authority_tier="all",
        documents=[
            {"id": "doc:alpha", "title": "A", "authority_tier": "reference", "current_version": 1, "content": "one"},
            {"id": "doc/alpha", "title": "B", "authority_tier": "reference", "current_version": 1, "content": "two"},
        ],
    )
    with zipfile.ZipFile(io.BytesIO(raw_zip), "r") as zf:
        refs = sorted(n for n in zf.namelist() if n.startswith("references/"))
    assert refs == ["references/doc-alpha-2.md", "references/doc-alpha.md"]


@pytest.mark.asyncio
async def test_batch_check_documents_chunks_over_50() -> None:
    from api.authz.openfga_client import OpenFGAAuthzClient

    client = OpenFGAAuthzClient(
        api_url="http://openfga.local",
        preshared_key="test",
        store_id="store_1",
        authorization_model_id="model_1",
    )
    seen_sizes: list[int] = []

    async def _fake_post(_path: str, payload: dict[str, object]) -> dict[str, object]:
        checks = payload["checks"]
        assert isinstance(checks, list)
        seen_sizes.append(len(checks))
        return {"result": {c["correlation_id"]: {"allowed": True} for c in checks}}

    client._post = _fake_post  # type: ignore[method-assign]
    ids = [f"doc_{i}" for i in range(75)]
    allowed = await client.batch_check_documents("u1", ids)
    assert seen_sizes == [50, 25]
    assert allowed == set(ids)
