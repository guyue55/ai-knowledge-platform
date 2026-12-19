"""Step A/B 审核台权限与版本校验、统计看板可见范围与按库筛选回归测试。"""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from api.auth.jwt import VerifiedUser
from api.authz.openfga_client import VisibleContainers
from api.domains.analytics.router import (
    AnalyticsQueryRequest,
    run_deterministic_analytics,
)
from api.domains.qa.router import QAQueryRequest, QAUser, _retrieve_authorized
from api.domains.reviews.router import approve_review


@pytest.mark.asyncio
async def test_analytics_rejects_unauthorized_project_filter() -> None:
    user = VerifiedUser(user_id="bob", tenant_id="tenant_demo", subject="sub-bob")
    fga = AsyncMock()
    fga.list_visible_containers.return_value = VisibleContainers(
        project_ids=frozenset(["proj_allowed"]), folder_ids=frozenset()
    )
    with pytest.raises(HTTPException) as exc:
        await run_deterministic_analytics(
            AnalyticsQueryRequest(metric="by_product", project_id="proj_secret"),
            user=user,
            sf=AsyncMock(),
            fga=fga,
        )
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_qa_rejects_unauthorized_project_filter() -> None:
    user = QAUser(user_id="bob", tenant_id="tenant_demo")
    fga = AsyncMock()
    fga.list_visible_containers.return_value = VisibleContainers(
        project_ids=frozenset(["proj_allowed"]), folder_ids=frozenset()
    )
    with pytest.raises(HTTPException) as exc:
        await _retrieve_authorized(
            body=QAQueryRequest(question="秘密项目里有什么？", project_id="proj_secret"),
            user=user,
            repo=AsyncMock(),
            fga=fga,
        )
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_review_approve_rejects_viewer_without_editor_relation() -> None:
    user = VerifiedUser(user_id="bob", tenant_id="tenant_demo", subject="sub-bob")
    rev = SimpleNamespace(
        id="rev_1",
        tenant_id="tenant_demo",
        document_id="doc_secret",
        candidate_generation=1,
        status="pending",
    )
    fake_session = AsyncMock()
    fake_session.get.return_value = rev

    class _FakeCtx:
        async def __aenter__(self):
            return fake_session

        async def __aexit__(self, *args):
            return False

    fga = AsyncMock()
    fga.check_relation.return_value = False

    from unittest.mock import patch

    with (
        patch("api.domains.reviews.router.tenant_transaction", return_value=_FakeCtx()),
        pytest.raises(HTTPException) as exc,
    ):
        await approve_review("rev_1", user=user, sf=AsyncMock(), fga=fga)
    assert exc.value.status_code == 403
