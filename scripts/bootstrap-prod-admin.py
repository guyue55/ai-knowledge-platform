#!/usr/bin/env python3
"""生产环境首个租户与管理员幂等引导脚本（零硬编码密码、默认关闭 Direct Access Grants）。

一键完成：
1. Keycloak 业务 Realm（ai-kb）+ 登录主题 ai-kb + 公开 SPA Client（PKCE S256，关闭 Direct Access Grants）
2. 注册 tenant_id User Profile 属性（仅 admin 可见/可改）与 JWT Protocol Mapper
3. 创建首个管理员账号（默认要求首次登录改密 temporary=True，自动绑定 tenant_id）
4. PostgreSQL 17 幂等写入 public.tenants 与 public.tenant_members（role='admin', status='active'）
5. OpenFGA 幂等写入 tenant:<tenant_id>#admin（on_duplicate=ignore）

用法（所有敏感值通过环境变量注入，勿写入版本库）：
  PUBLIC_DOMAIN=https://kb.example.com \
  KEYCLOAK_URL=https://kb.example.com/auth \
  KEYCLOAK_ADMIN=<管理员> KEYCLOAK_ADMIN_PASSWORD=<密码> \
  BOOTSTRAP_ADMIN_USERNAME=admin BOOTSTRAP_ADMIN_PASSWORD=<强初始密码> \
  DATABASE_URL=postgresql+asyncpg://app_runtime:<密码>@127.0.0.1:6432/app_db \
  OPENFGA_API_URL=http://127.0.0.1:8082 \
  OPENFGA_PRESHARED_KEYS=<密钥> \
  OPENFGA_STORE_ID=<store_id> OPENFGA_MODEL_ID=<model_id> \
  python3 scripts/bootstrap-prod-admin.py [--dry-run]
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys

import httpx


def _require_env(name: str) -> str:
    val = os.environ.get(name, "").strip()
    if not val:
        raise SystemExit(f"缺少必填环境变量: {name}")
    return val


def _parse_preshared_key(raw: str) -> str:
    for item in raw.split(","):
        cleaned = item.strip()
        if cleaned:
            return cleaned
    raise SystemExit("OPENFGA_PRESHARED_KEYS 不能为空")


def _kc_admin_token(client: httpx.Client, kc_admin: str, kc_pass: str) -> str:
    resp = client.post(
        "/realms/master/protocol/openid-connect/token",
        data={
            "grant_type": "password",
            "client_id": "admin-cli",
            "username": kc_admin,
            "password": kc_pass,
        },
    )
    resp.raise_for_status()
    return str(resp.json()["access_token"])


def _ensure_realm(client: httpx.Client, headers: dict[str, str], realm: str) -> None:
    realm_settings = {
        "realm": realm,
        "enabled": True,
        "loginTheme": "ai-kb",
        "registrationAllowed": False,
        "resetPasswordAllowed": False,
        "loginWithEmailAllowed": True,
        # 短命 AT + 长 SSO 空闲会话 + RT 轮换（reuse=2 防并发刷新误踢下线）
        "accessTokenLifespan": 600,
        "ssoSessionIdleTimeout": 86400,
        "ssoSessionMaxLifespan": 604800,
        "revokeRefreshToken": True,
        "refreshTokenMaxReuse": 2,
    }
    r = client.get(f"/admin/realms/{realm}", headers=headers)
    if r.status_code == 404:
        client.post("/admin/realms", headers=headers, json=realm_settings).raise_for_status()
    else:
        r.raise_for_status()
        client.put(f"/admin/realms/{realm}", headers=headers, json=realm_settings).raise_for_status()


def _ensure_tenant_profile_attr(client: httpx.Client, headers: dict[str, str], realm: str) -> None:
    prof = client.get(f"/admin/realms/{realm}/users/profile", headers=headers).raise_for_status().json()
    attrs = prof.get("attributes", [])
    desired_perms = {"view": ["admin"], "edit": ["admin"]}
    existing = next((a for a in attrs if a.get("name") == "tenant_id"), None)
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
        client.put(f"/admin/realms/{realm}/users/profile", headers=headers, json=prof).raise_for_status()
    elif existing.get("permissions") != desired_perms:
        existing["permissions"] = desired_perms
        client.put(f"/admin/realms/{realm}/users/profile", headers=headers, json=prof).raise_for_status()


def _ensure_spa_client(
    client: httpx.Client,
    headers: dict[str, str],
    *,
    realm: str,
    client_id: str,
    public_origin: str,
) -> None:
    payload = {
        "clientId": client_id,
        "enabled": True,
        "publicClient": True,
        "standardFlowEnabled": True,
        "implicitFlowEnabled": False,
        "directAccessGrantsEnabled": False,
        "redirectUris": [f"{public_origin}/*"],
        "webOrigins": [public_origin],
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
    items = client.get(
        f"/admin/realms/{realm}/clients",
        headers=headers,
        params={"clientId": client_id},
    ).raise_for_status().json()
    if items:
        cid = items[0]["id"]
        client.put(f"/admin/realms/{realm}/clients/{cid}", headers=headers, json=payload).raise_for_status()
    else:
        client.post(f"/admin/realms/{realm}/clients", headers=headers, json=payload).raise_for_status()


def _ensure_admin_user(
    client: httpx.Client,
    headers: dict[str, str],
    *,
    realm: str,
    username: str,
    password: str,
    tenant_id: str,
    email: str,
    display_name: str,
    temporary: bool,
) -> str:
    users = client.get(
        f"/admin/realms/{realm}/users",
        headers=headers,
        params={"username": username, "exact": "true"},
    ).raise_for_status().json()
    user_payload = {
        "username": username,
        "email": email,
        "firstName": display_name,
        "lastName": "",
        "emailVerified": True,
        "enabled": True,
        "attributes": {"tenant_id": [tenant_id]},
    }
    if users:
        uid = str(users[0]["id"])
        client.put(f"/admin/realms/{realm}/users/{uid}", headers=headers, json=user_payload).raise_for_status()
    else:
        client.post(f"/admin/realms/{realm}/users", headers=headers, json=user_payload).raise_for_status()
        users = client.get(
            f"/admin/realms/{realm}/users",
            headers=headers,
            params={"username": username, "exact": "true"},
        ).raise_for_status().json()
        uid = str(users[0]["id"])
        client.put(
            f"/admin/realms/{realm}/users/{uid}/reset-password",
            headers=headers,
            json={"type": "password", "value": password, "temporary": temporary},
        ).raise_for_status()
    return uid


async def _ensure_pg_tenant_admin(
    *,
    database_url: str,
    tenant_id: str,
    tenant_name: str,
    user_id: str,
    display_name: str,
    email: str,
) -> None:
    from shared_py.db.rls import tenant_transaction
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    engine = create_async_engine(database_url)
    sf = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with tenant_transaction(sf, tenant_id) as session:
            await session.execute(
                text(
                    "INSERT INTO public.tenants (id, name) VALUES (:id, :name) "
                    "ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name"
                ),
                {"id": tenant_id, "name": tenant_name},
            )
            await session.execute(
                text(
                    "INSERT INTO public.tenant_members (tenant_id, user_id, display_name, email, role, status) "
                    "VALUES (:t, :u, :dn, :em, 'admin', 'active') "
                    "ON CONFLICT (tenant_id, user_id) DO UPDATE SET "
                    "display_name = EXCLUDED.display_name, email = EXCLUDED.email, "
                    "role = 'admin', status = 'active', updated_at = NOW()"
                ),
                {"t": tenant_id, "u": user_id, "dn": display_name, "em": email},
            )
    finally:
        await engine.dispose()


def _ensure_openfga_admin(
    *,
    api_url: str,
    preshared_key: str,
    store_id: str,
    model_id: str,
    tenant_id: str,
    user_id: str,
) -> None:
    with httpx.Client(base_url=api_url.rstrip("/"), timeout=10.0) as client:
        resp = client.post(
            f"/stores/{store_id}/write",
            headers={"Authorization": f"Bearer {preshared_key}"},
            json={
                "authorization_model_id": model_id,
                "writes": {
                    "tuple_keys": [
                        {
                            "user": f"user:{user_id}",
                            "relation": "admin",
                            "object": f"tenant:{tenant_id}",
                        }
                    ],
                    "on_duplicate": "ignore",
                },
            },
        )
        resp.raise_for_status()


def main() -> int:
    parser = argparse.ArgumentParser(description="生产环境首个租户与管理员幂等引导脚本")
    parser.add_argument("--dry-run", action="store_true", help="仅校验环境变量并打印计划，不写入任何外部系统")
    args = parser.parse_args()

    public_origin = _require_env("PUBLIC_DOMAIN").rstrip("/")
    kc_url = _require_env("KEYCLOAK_URL").rstrip("/")
    kc_admin = _require_env("KEYCLOAK_ADMIN")
    kc_pass = _require_env("KEYCLOAK_ADMIN_PASSWORD")
    realm = os.environ.get("KEYCLOAK_REALM", "ai-kb").strip() or "ai-kb"
    spa_client_id = os.environ.get("KEYCLOAK_SPA_CLIENT_ID", "ai-kb-web").strip() or "ai-kb-web"

    tenant_id = os.environ.get("TENANT_ID", "default").strip() or "default"
    tenant_name = os.environ.get("TENANT_NAME", "默认空间").strip() or "默认空间"
    admin_user = _require_env("BOOTSTRAP_ADMIN_USERNAME")
    admin_pass = _require_env("BOOTSTRAP_ADMIN_PASSWORD")
    admin_email = os.environ.get("BOOTSTRAP_ADMIN_EMAIL", f"{admin_user}@local.invalid").strip()
    admin_display = os.environ.get("BOOTSTRAP_ADMIN_DISPLAY_NAME", admin_user).strip() or admin_user

    database_url = _require_env("DATABASE_URL")
    fga_url = _require_env("OPENFGA_API_URL").rstrip("/")
    fga_key = _parse_preshared_key(_require_env("OPENFGA_PRESHARED_KEYS"))
    fga_store = _require_env("OPENFGA_STORE_ID")
    fga_model = _require_env("OPENFGA_MODEL_ID")

    if args.dry_run:
        print(
            f"DRY_RUN_OK: origin={public_origin} realm={realm} client={spa_client_id} "
            f"tenant={tenant_id} ({tenant_name}) admin={admin_user} direct_access_grants=false "
            f"fga_store={fga_store} fga_model={fga_model}"
        )
        return 0

    with httpx.Client(base_url=kc_url, timeout=10.0) as client:
        token = _kc_admin_token(client, kc_admin, kc_pass)
        headers = {"Authorization": f"Bearer {token}"}
        _ensure_realm(client, headers, realm)
        _ensure_tenant_profile_attr(client, headers, realm)
        _ensure_spa_client(client, headers, realm=realm, client_id=spa_client_id, public_origin=public_origin)
        _ensure_admin_user(
            client,
            headers,
            realm=realm,
            username=admin_user,
            password=admin_pass,
            tenant_id=tenant_id,
            email=admin_email,
            display_name=admin_display,
            temporary=True,
        )

    asyncio.run(
        _ensure_pg_tenant_admin(
            database_url=database_url,
            tenant_id=tenant_id,
            tenant_name=tenant_name,
            user_id=admin_user,
            display_name=admin_display,
            email=admin_email,
        )
    )
    _ensure_openfga_admin(
        api_url=fga_url,
        preshared_key=fga_key,
        store_id=fga_store,
        model_id=fga_model,
        tenant_id=tenant_id,
        user_id=admin_user,
    )
    print(f"PROD_BOOTSTRAP_OK: realm={realm} tenant_id={tenant_id} admin={admin_user} (首次登录须改密)")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (httpx.HTTPError, KeyError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
