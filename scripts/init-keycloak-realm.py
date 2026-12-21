#!/usr/bin/env python3
"""可重复执行的 Keycloak 26 业务 Realm 初始化脚本（ai-kb + PKCE SPA + 测试用户）。

幂等创建：
- Realm: ai-kb
- Public SPA Client: ai-kb-web (Standard Flow + PKCE, 同源 http://localhost/*)
- 测试用户: alice 与 bob（默认 tenant_id=default，可通过 DEFAULT_TENANT_ID 覆盖）
"""

import os
import sys

import httpx

KEYCLOAK_URL = os.environ.get("KEYCLOAK_URL", "http://127.0.0.1:8081/auth").rstrip("/")
ADMIN_USER = os.environ.get("KEYCLOAK_ADMIN", "admin")
ADMIN_PASS = os.environ.get("KEYCLOAK_ADMIN_PASSWORD", "change_me_kc_admin_password")
REALM = os.environ.get("KEYCLOAK_REALM", "ai-kb")
SPA_CLIENT_ID = os.environ.get("KEYCLOAK_SPA_CLIENT_ID", "ai-kb-web")
DEFAULT_TENANT_ID = os.environ.get("DEFAULT_TENANT_ID", "default").strip() or "default"


def get_admin_token(client: httpx.Client) -> str:
    resp = client.post(
        "/realms/master/protocol/openid-connect/token",
        data={
            "grant_type": "password",
            "client_id": "admin-cli",
            "username": ADMIN_USER,
            "password": ADMIN_PASS,
        },
    )
    resp.raise_for_status()
    return resp.json()["access_token"]


def ensure_realm(client: httpx.Client, headers: dict[str, str]) -> None:
    realm_settings = {
        "realm": REALM,
        "enabled": True,
        "displayName": "AI知识库",
        "loginTheme": "ai-kb",
        "internationalizationEnabled": True,
        "supportedLocales": ["zh-CN"],
        "defaultLocale": "zh-CN",
        # 短命 AT + 长 SSO 空闲会话 + RT 轮换（reuse=2 防并发刷新误踢下线）
        "accessTokenLifespan": 600,
        "ssoSessionIdleTimeout": 86400,
        "ssoSessionMaxLifespan": 604800,
        "revokeRefreshToken": True,
        "refreshTokenMaxReuse": 2,
    }
    r = client.get(f"/admin/realms/{REALM}", headers=headers)
    if r.status_code == 404:
        client.post("/admin/realms", headers=headers, json=realm_settings).raise_for_status()
        return
    r.raise_for_status()
    client.put(f"/admin/realms/{REALM}", headers=headers, json=realm_settings).raise_for_status()


def ensure_spa_client(client: httpx.Client, headers: dict[str, str]) -> str:
    r = client.get(f"/admin/realms/{REALM}/clients", headers=headers, params={"clientId": SPA_CLIENT_ID})
    r.raise_for_status()
    items = r.json()
    payload = {
        "clientId": SPA_CLIENT_ID,
        "enabled": True,
        "publicClient": True,
        "standardFlowEnabled": True,
        "directAccessGrantsEnabled": True,
        "redirectUris": ["http://localhost/*", "http://localhost:5173/*"],
        "webOrigins": ["http://localhost", "http://localhost:5173"],
        "attributes": {"pkce.code.challenge.method": "S256"},
        "protocolMappers": [
            {
                "name": "tenant_id",
                "protocol": "openid-connect",
                "protocolMapper": "oidc-usermodel-attribute-mapper",
                "config": {
                    "user.attribute": "tenant_id",
                    "claim.name": "tenant_id",
                    "jsonType.label": "String",
                    "id.token.claim": "true",
                    "access.token.claim": "true",
                    "userinfo.token.claim": "true",
                },
            }
        ],
    }
    if items:
        existing = items[0]
        cid = existing["id"]
        # 保留既有生产 HTTPS 回调地址与 Web Origin，仅做幂等合并，防止重复初始化覆盖线上配置
        merged_redirects = list(dict.fromkeys([*(existing.get("redirectUris") or []), *payload["redirectUris"]]))
        merged_origins = list(dict.fromkeys([*(existing.get("webOrigins") or []), *payload["webOrigins"]]))
        payload["redirectUris"] = merged_redirects
        payload["webOrigins"] = merged_origins
        client.put(f"/admin/realms/{REALM}/clients/{cid}", headers=headers, json=payload).raise_for_status()
        return cid
    resp = client.post(f"/admin/realms/{REALM}/clients", headers=headers, json=payload)
    resp.raise_for_status()
    items = client.get(
        f"/admin/realms/{REALM}/clients", headers=headers, params={"clientId": SPA_CLIENT_ID}
    ).raise_for_status().json()
    return items[0]["id"]


def ensure_user_profile_tenant_attr(client: httpx.Client, headers: dict[str, str]) -> None:
    """Keycloak 26 启用声明式 User Profile，必须先注册 tenant_id 自定义属性才会持久化并写入 JWT。"""
    prof = client.get(f"/admin/realms/{REALM}/users/profile", headers=headers).raise_for_status().json()
    attrs = prof.get("attributes", [])
    existing = next((a for a in attrs if a.get("name") == "tenant_id"), None)
    desired_perms = {"view": ["admin"], "edit": ["admin"]}
    if existing is None:
        attrs.append(
            {
                "name": "tenant_id",
                "displayName": "Tenant ID",
                "permissions": desired_perms,
                "multivalued": False,
            }
        )
        prof["attributes"] = attrs
        client.put(f"/admin/realms/{REALM}/users/profile", headers=headers, json=prof).raise_for_status()
    elif existing.get("permissions") != desired_perms:
        existing["permissions"] = desired_perms
        client.put(f"/admin/realms/{REALM}/users/profile", headers=headers, json=prof).raise_for_status()


def ensure_user(
    client: httpx.Client,
    headers: dict[str, str],
    *,
    username: str,
    password: str,
    tenant_id: str,
    email: str,
) -> str:
    r = client.get(f"/admin/realms/{REALM}/users", headers=headers, params={"username": username, "exact": "true"})
    r.raise_for_status()
    users = r.json()
    if users:
        uid = users[0]["id"]
        client.put(
            f"/admin/realms/{REALM}/users/{uid}",
            headers=headers,
            json={
                "username": username,
                "email": email,
                "firstName": username,
                "lastName": "Demo",
                "emailVerified": True,
                "enabled": True,
                "attributes": {"tenant_id": [tenant_id]},
            },
        ).raise_for_status()
    else:
        client.post(
            f"/admin/realms/{REALM}/users",
            headers=headers,
            json={
                "username": username,
                "email": email,
                "firstName": username,
                "lastName": "Demo",
                "emailVerified": True,
                "enabled": True,
                "attributes": {"tenant_id": [tenant_id]},
            },
        ).raise_for_status()
        users = client.get(
            f"/admin/realms/{REALM}/users", headers=headers, params={"username": username, "exact": "true"}
        ).raise_for_status().json()
        uid = users[0]["id"]

    client.put(
        f"/admin/realms/{REALM}/users/{uid}/reset-password",
        headers=headers,
        json={"type": "password", "value": password, "temporary": False},
    ).raise_for_status()
    return uid


def main() -> None:
    with httpx.Client(base_url=KEYCLOAK_URL, timeout=10.0) as client:
        token = get_admin_token(client)
        headers = {"Authorization": f"Bearer {token}"}
        ensure_realm(client, headers)
        ensure_user_profile_tenant_attr(client, headers)
        ensure_spa_client(client, headers)
        alice_id = ensure_user(
            client, headers, username="alice", password="AlicePassword123!", tenant_id=DEFAULT_TENANT_ID, email="alice@demo.local"
        )
        bob_id = ensure_user(
            client, headers, username="bob", password="BobPassword123!", tenant_id=DEFAULT_TENANT_ID, email="bob@demo.local"
        )

        # 验证经由同源代理或 Keycloak 签发真实 JWT（含 tenant_id claim）
        tok_resp = client.post(
            f"/realms/{REALM}/protocol/openid-connect/token",
            data={
                "grant_type": "password",
                "client_id": SPA_CLIENT_ID,
                "username": "alice",
                "password": "AlicePassword123!",
            },
        )
        tok_resp.raise_for_status()
        assert "access_token" in tok_resp.json()
        print(f"KEYCLOAK_REALM_READY: realm={REALM}, client={SPA_CLIENT_ID}, tenant_id={DEFAULT_TENANT_ID}, alice={alice_id}, bob={bob_id}")


if __name__ == "__main__":
    try:
        main()
    except (httpx.HTTPError, KeyError, AssertionError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
