"""空间成员禁用运行时 403 拦截与移出成员级联撤销项目权限单元测试。"""

from contextlib import asynccontextmanager

import pytest
from fastapi import HTTPException

from api import runtime
from api.auth.jwt import VerifiedUser
from api.domains.governance import router as gov_router


@pytest.mark.asyncio
async def test_disabled_member_is_blocked_with_403(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://stub/stub")

    class _FakeResult:
        def __init__(self, row):
            self._row = row

        def first(self):
            return self._row

    class _FakeSession:
        def __init__(self, status_value: str | None):
            self._status = status_value

        async def execute(self, *_args, **_kwargs):
            return _FakeResult((self._status,) if self._status is not None else None)

    @asynccontextmanager
    async def _fake_tx(_sf, _tenant):
        yield _FakeSession("disabled")

    monkeypatch.setattr(runtime, "get_live_session_factory", lambda: object())
    monkeypatch.setattr(runtime, "tenant_transaction", _fake_tx)

    with pytest.raises(HTTPException) as exc:
        await runtime._assert_member_active(
            VerifiedUser(user_id="bob", tenant_id="tenant_demo", subject="sub-bob")
        )
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_remove_tenant_member_cascades_project_revocations(monkeypatch: pytest.MonkeyPatch) -> None:
    revoked: list[tuple[str, str, str]] = []

    class _FakeFGA:
        async def check_relation(self, **_kwargs) -> bool:
            return True

        async def revoke_relation(self, *, user_id: str, relation: str, object_ref: str) -> None:
            revoked.append((user_id, relation, object_ref))

    class _FakeResult:
        def all(self):
            return [("proj_a",), ("proj_b",)]

    class _FakeSession:
        async def execute(self, stmt, _params=None):
            if "SELECT id FROM public.projects" in str(stmt):
                return _FakeResult()
            return _FakeResult()

    @asynccontextmanager
    async def _fake_tx(_sf, _tenant):
        yield _FakeSession()

    monkeypatch.setattr(gov_router, "tenant_transaction", _fake_tx)

    res = await gov_router.remove_tenant_member(
        target_user_id="bob",
        user=VerifiedUser(user_id="alice", tenant_id="tenant_demo", subject="sub-alice"),
        sf=object(),  # type: ignore[arg-type]
        fga=_FakeFGA(),  # type: ignore[arg-type]
    )
    assert res["revoked_projects_count"] == 2
    assert ("bob", "admin", "tenant:tenant_demo") in revoked
    assert ("bob", "member", "tenant:tenant_demo") in revoked
    for pid in ("proj_a", "proj_b"):
        for rel in ("admin", "editor", "viewer"):
            assert ("bob", rel, f"project:{pid}") in revoked
