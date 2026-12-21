"""Keycloak Admin 客户端单元测试（自动绑定 tenant_id、跨租户拒绝与未配置 fail-closed）。"""

import json

import httpx
import pytest

from api.auth.keycloak_admin import (
    KeycloakAdminClient,
    KeycloakAdminNotConfigured,
    KeycloakTenantMismatch,
)


@pytest.mark.asyncio
async def test_keycloak_admin_unconfigured_fails_closed() -> None:
    kc = KeycloakAdminClient(admin_password="")
    assert not kc.is_configured
    with pytest.raises(KeycloakAdminNotConfigured):
        await kc.create_user(
            username="charlie",
            email="c@example.com",
            display_name="Charlie",
            password="StrongPassword1!",
            tenant_id="tenant_demo",
        )


@pytest.mark.asyncio
async def test_keycloak_admin_create_and_cross_tenant_block() -> None:
    captured_payloads: list[dict] = []

    def _handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/protocol/openid-connect/token"):
            return httpx.Response(200, json={"access_token": "adm_tok"})
        if req.method == "POST" and req.url.path.endswith("/users"):
            captured_payloads.append(json.loads(req.content))
            return httpx.Response(201)
        if req.method == "GET" and req.url.path.endswith("/users"):
            uname = req.url.params.get("username")
            if uname == "charlie":
                return httpx.Response(
                    200,
                    json=[{"id": "kc-1", "username": "charlie", "attributes": {"tenant_id": ["tenant_demo"]}}],
                )
            return httpx.Response(
                200,
                json=[{"id": "kc-other", "username": "eve", "attributes": {"tenant_id": ["tenant_other"]}}],
            )
        if req.method == "PUT" and req.url.path.endswith("/reset-password"):
            return httpx.Response(204)
        if req.method == "PUT" and req.url.path.endswith("/users/kc-1"):
            captured_payloads.append(json.loads(req.content))
            return httpx.Response(204)
        if req.method == "POST" and req.url.path.endswith("/users/kc-1/logout"):
            captured_payloads.append({"logout": True})
            return httpx.Response(204)
        return httpx.Response(404)

    kc = KeycloakAdminClient(
        base_url="http://kc.local/auth",
        realm="ai-kb",
        admin_user="admin",
        admin_password="secret",
        transport=httpx.MockTransport(_handler),
    )

    uid = await kc.create_user(
        username="charlie",
        email="charlie@example.com",
        display_name="Charlie Wu",
        password="StrongPassword1!",
        tenant_id="tenant_demo",
        temporary=True,
    )
    assert uid == "kc-1"
    assert captured_payloads[0]["attributes"] == {"tenant_id": ["tenant_demo"]}
    assert captured_payloads[0]["credentials"][0]["temporary"] is True

    # 同租户重置密码成功
    await kc.reset_password(
        username="charlie", tenant_id="tenant_demo", new_password="NewPassword2!", temporary=False
    )

    # 禁用账号必须同步调用 /logout 强制踢掉在线会话
    await kc.set_user_enabled(username="charlie", tenant_id="tenant_demo", enabled=False)
    assert {"logout": True} in captured_payloads

    # 跨租户操作必须拒绝
    with pytest.raises(KeycloakTenantMismatch):
        await kc.reset_password(
            username="eve", tenant_id="tenant_demo", new_password="NewPassword2!", temporary=False
        )
