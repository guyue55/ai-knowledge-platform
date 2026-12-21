"""Keycloak Admin REST API 客户端（严格按 tenant_id 隔离，凭据仅留后端环境变量）。"""

import os
from typing import Any

import httpx


class KeycloakAdminError(RuntimeError):
    """Keycloak 管理接口调用失败或未配置。"""


class KeycloakAdminNotConfigured(KeycloakAdminError):
    """未配置 KEYCLOAK_ADMIN_PASSWORD，无法创建/修改平台登录账号。"""


class KeycloakTenantMismatch(PermissionError):
    """目标账号不属于当前管理员所在租户，拒绝跨租户操作。"""


class KeycloakAdminClient:
    """面向单一业务 Realm 的受控用户管理客户端。"""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        realm: str | None = None,
        admin_user: str | None = None,
        admin_password: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = (base_url or os.environ.get("KEYCLOAK_URL", "http://127.0.0.1:8081/auth")).rstrip("/")
        self.realm = (realm or os.environ.get("KEYCLOAK_REALM", "ai-kb")).strip()
        self.admin_user = (admin_user or os.environ.get("KEYCLOAK_ADMIN", "admin")).strip()
        self.admin_password = (
            admin_password if admin_password is not None else os.environ.get("KEYCLOAK_ADMIN_PASSWORD", "")
        ).strip()
        self._transport = transport

    @property
    def is_configured(self) -> bool:
        return bool(self.base_url and self.realm and self.admin_user and self.admin_password)

    async def _admin_headers(self, client: httpx.AsyncClient) -> dict[str, str]:
        if not self.is_configured:
            raise KeycloakAdminNotConfigured("未配置 KEYCLOAK_ADMIN_PASSWORD，暂不支持直接管理登录账号。")
        resp = await client.post(
            f"{self.base_url}/realms/master/protocol/openid-connect/token",
            data={
                "grant_type": "password",
                "client_id": "admin-cli",
                "username": self.admin_user,
                "password": self.admin_password,
            },
        )
        if resp.status_code >= 400:
            raise KeycloakAdminError(f"Keycloak 管理员鉴权失败（HTTP {resp.status_code}）")
        token = resp.json().get("access_token", "")
        if not token:
            raise KeycloakAdminError("Keycloak 未返回管理员访问令牌。")
        return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    async def _get_owned_user(
        self, client: httpx.AsyncClient, headers: dict[str, str], *, username: str, tenant_id: str
    ) -> dict[str, Any]:
        resp = await client.get(
            f"{self.base_url}/admin/realms/{self.realm}/users",
            headers=headers,
            params={"username": username, "exact": "true"},
        )
        resp.raise_for_status()
        items = resp.json()
        if not items:
            raise KeycloakAdminError(f"未在认证服务中找到账号：{username}")
        user = items[0]
        attrs = user.get("attributes") or {}
        tenant_vals = attrs.get("tenant_id") or []
        if tenant_id not in tenant_vals:
            raise KeycloakTenantMismatch(f"账号 {username} 不属于当前空间，已拒绝跨空间操作。")
        return user

    async def create_user(
        self,
        *,
        username: str,
        email: str,
        display_name: str,
        password: str,
        tenant_id: str,
        temporary: bool = True,
    ) -> str:
        if len(password) < 8:
            raise ValueError("初始密码长度至少为 8 位。")
        parts = display_name.strip().split(maxsplit=1)
        first_name = parts[0] if parts else username
        last_name = parts[1] if len(parts) > 1 else ""
        payload: dict[str, Any] = {
            "username": username,
            "enabled": True,
            "emailVerified": bool(email),
            "email": email or f"{username}@local.invalid",
            "firstName": first_name,
            "lastName": last_name,
            "attributes": {"tenant_id": [tenant_id]},
            "credentials": [{"type": "password", "value": password, "temporary": temporary}],
        }
        async with httpx.AsyncClient(timeout=15.0, transport=self._transport) as client:
            headers = await self._admin_headers(client)
            resp = await client.post(
                f"{self.base_url}/admin/realms/{self.realm}/users",
                headers=headers,
                json=payload,
            )
            if resp.status_code == 409:
                raise KeycloakAdminError(f"认证服务中已存在同名账号：{username}")
            if resp.status_code >= 400:
                raise KeycloakAdminError(f"创建登录账号失败（HTTP {resp.status_code}）：{resp.text[:200]}")
            user = await self._get_owned_user(client, headers, username=username, tenant_id=tenant_id)
            return str(user["id"])

    async def set_user_enabled(self, *, username: str, tenant_id: str, enabled: bool) -> None:
        async with httpx.AsyncClient(timeout=15.0, transport=self._transport) as client:
            headers = await self._admin_headers(client)
            user = await self._get_owned_user(client, headers, username=username, tenant_id=tenant_id)
            uid = user["id"]
            updated = {**user, "enabled": enabled}
            resp = await client.put(
                f"{self.base_url}/admin/realms/{self.realm}/users/{uid}",
                headers=headers,
                json=updated,
            )
            if resp.status_code >= 400:
                raise KeycloakAdminError(f"更新账号启停状态失败（HTTP {resp.status_code}）")
            if not enabled:
                logout_resp = await client.post(
                    f"{self.base_url}/admin/realms/{self.realm}/users/{uid}/logout",
                    headers=headers,
                )
                if logout_resp.status_code >= 400:
                    raise KeycloakAdminError(
                        f"账号已禁用，但强制注销在线会话失败（HTTP {logout_resp.status_code}）"
                    )

    async def reset_password(
        self, *, username: str, tenant_id: str, new_password: str, temporary: bool = True
    ) -> None:
        if len(new_password) < 8:
            raise ValueError("新密码长度至少为 8 位。")
        async with httpx.AsyncClient(timeout=15.0, transport=self._transport) as client:
            headers = await self._admin_headers(client)
            user = await self._get_owned_user(client, headers, username=username, tenant_id=tenant_id)
            uid = user["id"]
            resp = await client.put(
                f"{self.base_url}/admin/realms/{self.realm}/users/{uid}/reset-password",
                headers=headers,
                json={"type": "password", "value": new_password, "temporary": temporary},
            )
            if resp.status_code >= 400:
                raise KeycloakAdminError(f"重置密码失败（HTTP {resp.status_code}）")

    async def delete_user(self, *, username: str, tenant_id: str) -> None:
        async with httpx.AsyncClient(timeout=15.0, transport=self._transport) as client:
            headers = await self._admin_headers(client)
            user = await self._get_owned_user(client, headers, username=username, tenant_id=tenant_id)
            resp = await client.delete(
                f"{self.base_url}/admin/realms/{self.realm}/users/{user['id']}",
                headers=headers,
            )
            if resp.status_code >= 400:
                raise KeycloakAdminError(f"删除登录账号失败（HTTP {resp.status_code}）")
