"""AI知识库主业务 FastAPI 入口（统一前缀 /api/v1/*，自动装配生产 JWKS/PG17/OpenFGA）。"""

import os
from typing import Any

from fastapi import FastAPI

from api.domains.analytics.router import (
    get_analytics_fga,
    get_analytics_session_factory,
    get_analytics_user,
)
from api.domains.analytics.router import router as analytics_router
from api.domains.feedback.router import get_feedback_session_factory, get_feedback_user
from api.domains.feedback.router import router as feedback_router
from api.domains.governance.router import (
    get_gov_fga,
    get_gov_session_factory,
    get_gov_user,
)
from api.domains.governance.router import router as governance_router
from api.domains.ingest.router import (
    get_ingest_credential,
    get_optional_live_fga,
    get_optional_live_repo,
)
from api.domains.ingest.router import router as ingest_router
from api.domains.models.router import (
    get_models_fga,
    get_models_session_factory,
    get_models_user,
)
from api.domains.models.router import router as models_router
from api.domains.qa.router import (
    get_openfga_client,
    get_pg_repo,
    get_qa_user,
)
from api.domains.qa.router import router as qa_router
from api.domains.reviews.router import (
    get_review_fga,
    get_review_session_factory,
    get_review_user,
)
from api.domains.reviews.router import router as reviews_router
from api.domains.workspace.router import (
    get_ws_fga,
    get_ws_pg_repo,
    get_ws_session_factory,
    get_ws_user,
)
from api.domains.workspace.router import router as workspace_router
from api.mcp.router import (
    discovery_router as mcp_discovery_router,
)
from api.mcp.router import (
    get_mcp_fga,
    get_mcp_repo,
    get_mcp_user,
)
from api.mcp.router import router as mcp_router
from api.runtime import (
    get_live_feedback_user,
    get_live_m2m_credential,
    get_live_openfga_client,
    get_live_pg_repo,
    get_live_qa_user,
    get_live_session_factory,
    require_verified_user,
)

app = FastAPI(title="AI知识库 API", version="0.1.6")
app.include_router(ingest_router)
app.include_router(feedback_router)
app.include_router(qa_router)
app.include_router(reviews_router)
app.include_router(analytics_router)
app.include_router(workspace_router)
app.include_router(governance_router)
app.include_router(models_router)
app.include_router(mcp_router)
app.include_router(mcp_discovery_router)

# 仅当配置真实 DATABASE_URL 时绑定生产运行时依赖，避免影响无库单测
if os.environ.get("DATABASE_URL"):
    app.dependency_overrides[get_qa_user] = get_live_qa_user
    app.dependency_overrides[get_feedback_user] = get_live_feedback_user
    app.dependency_overrides[get_feedback_session_factory] = get_live_session_factory
    app.dependency_overrides[get_pg_repo] = get_live_pg_repo
    app.dependency_overrides[get_openfga_client] = get_live_openfga_client
    app.dependency_overrides[get_review_user] = require_verified_user
    app.dependency_overrides[get_review_session_factory] = get_live_session_factory
    app.dependency_overrides[get_review_fga] = get_live_openfga_client
    app.dependency_overrides[get_analytics_user] = require_verified_user
    app.dependency_overrides[get_analytics_session_factory] = get_live_session_factory
    app.dependency_overrides[get_analytics_fga] = get_live_openfga_client
    app.dependency_overrides[get_ws_user] = require_verified_user
    app.dependency_overrides[get_ws_session_factory] = get_live_session_factory
    app.dependency_overrides[get_ws_pg_repo] = get_live_pg_repo
    app.dependency_overrides[get_ws_fga] = get_live_openfga_client
    app.dependency_overrides[get_gov_user] = require_verified_user
    app.dependency_overrides[get_gov_session_factory] = get_live_session_factory
    app.dependency_overrides[get_gov_fga] = get_live_openfga_client
    app.dependency_overrides[get_models_user] = require_verified_user
    app.dependency_overrides[get_models_session_factory] = get_live_session_factory
    app.dependency_overrides[get_models_fga] = get_live_openfga_client
    app.dependency_overrides[get_mcp_user] = require_verified_user
    app.dependency_overrides[get_mcp_repo] = get_live_pg_repo
    app.dependency_overrides[get_mcp_fga] = get_live_openfga_client
    app.dependency_overrides[get_ingest_credential] = get_live_m2m_credential
    app.dependency_overrides[get_optional_live_repo] = get_live_pg_repo
    app.dependency_overrides[get_optional_live_fga] = get_live_openfga_client


@app.get("/api/v1/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/v1/ready")
async def ready() -> dict[str, Any]:
    """依赖就绪检查（Readiness）：强校验必需配置、期望迁移版本及锁定的 OpenFGA store/model 可达性。"""
    import httpx
    from fastapi.responses import JSONResponse
    from sqlalchemy import text

    expected_head = os.environ.get("EXPECTED_ALEMBIC_VERSION", "0013_ingest_tombstones")
    checks: dict[str, Any] = {}
    ok = True

    if os.environ.get("DATABASE_URL"):
        try:
            sf = get_live_session_factory()
            async with sf() as session:
                await session.execute(text("SELECT 1"))
                ver_row = (
                    await session.execute(text("SELECT version_num FROM public.alembic_version LIMIT 1"))
                ).first()
            current_ver = str(ver_row[0]) if ver_row else None
            mig_ok = current_ver == expected_head
            if not mig_ok:
                ok = False
            checks["postgres"] = {
                "ok": mig_ok,
                "alembic_version": current_ver,
                "expected_version": expected_head,
            }
        except Exception as exc:  # noqa: BLE001
            ok = False
            checks["postgres"] = {"ok": False, "error": type(exc).__name__}
    else:
        ok = False
        checks["postgres"] = {"ok": False, "error": "unconfigured"}

    fga_url = os.environ.get("OPENFGA_API_URL", "").rstrip("/")
    fga_store = os.environ.get("OPENFGA_STORE_ID", "")
    fga_model = os.environ.get("OPENFGA_MODEL_ID", "")
    if fga_url and fga_store and fga_model:
        try:
            headers: dict[str, str] = {}
            psk = os.environ.get("OPENFGA_PRESHARED_KEYS", "").split(",")[0].strip()
            if psk:
                headers["Authorization"] = f"Bearer {psk}"
            async with httpx.AsyncClient(timeout=2.0) as client:
                store_resp = await client.get(f"{fga_url}/stores/{fga_store}", headers=headers)
                model_resp = (
                    await client.get(
                        f"{fga_url}/stores/{fga_store}/authorization-models/{fga_model}",
                        headers=headers,
                    )
                    if store_resp.status_code == 200
                    else None
                )
            store_ok = store_resp.status_code == 200
            model_ok = model_resp is not None and model_resp.status_code == 200
            fga_ok = store_ok and model_ok
            if not fga_ok:
                ok = False
            checks["openfga"] = {
                "ok": fga_ok,
                "store_status_code": store_resp.status_code,
                "model_status_code": model_resp.status_code if model_resp is not None else None,
            }
        except Exception as exc:  # noqa: BLE001
            ok = False
            checks["openfga"] = {"ok": False, "error": type(exc).__name__}
    else:
        ok = False
        checks["openfga"] = {"ok": False, "error": "unconfigured"}

    payload = {"status": "ready" if ok else "degraded", "checks": checks}
    if not ok:
        return JSONResponse(status_code=503, content=payload)  # type: ignore[return-value]
    return payload
