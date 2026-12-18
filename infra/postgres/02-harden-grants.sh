#!/bin/bash
set -euo pipefail

# 幂等权限收口脚本（支持 2354e86 及之后创建的具备完整独立角色的卷）：
# 新卷初始化时由 /docker-entrypoint-initdb.d/ 自动执行；
# 已有兼容旧卷升级时可安全重复执行：
#   docker compose exec postgres bash /docker-entrypoint-initdb.d/02-harden-grants.sh
# 若旧卷缺少新版独立角色或逻辑库（如 43a3f30 早期测试卷），将在事务首步 Fail-Fast 拒绝，不留部分生效状态。

# 1. 单事务前置校验（扩展可用性 + 角色 + 逻辑库）+ 收回所有逻辑库 PUBLIC CONNECT 并显式授权 + 安全 PgBouncer 认证函数
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "postgres" <<'EOSQL'
BEGIN;

DO $$
DECLARE
    r TEXT;
    d TEXT;
    ext TEXT;
BEGIN
    FOREACH ext IN ARRAY ARRAY['vector', 'pg_bigm'] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_available_extensions WHERE name = ext) THEN
            RAISE EXCEPTION 'Precondition failed: PostgreSQL extension "%" is not installed on server. Aborting before any privilege changes.', ext;
        END IF;
    END LOOP;

    FOREACH r IN ARRAY ARRAY[
        'app_migrator', 'app_runtime', 'cube_readonly',
        'openfga_user', 'keycloak_user', 'langfuse_user',
        'flagsmith_user', 'pgbouncer_auth'
    ] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = r) THEN
            RAISE EXCEPTION 'Precondition failed: role "%" does not exist. Re-initialize volume or create missing roles before running 02-harden-grants.sh.', r;
        END IF;
    END LOOP;

    FOREACH d IN ARRAY ARRAY[
        'app_db', 'openfga_db', 'keycloak_db', 'langfuse_db', 'flagsmith_db'
    ] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_database WHERE datname = d) THEN
            RAISE EXCEPTION 'Precondition failed: database "%" does not exist.', d;
        END IF;
    END LOOP;
END
$$;

REVOKE CONNECT ON DATABASE postgres FROM PUBLIC;
GRANT CONNECT ON DATABASE postgres TO pgbouncer_auth;

REVOKE CONNECT ON DATABASE app_db FROM PUBLIC;
GRANT CONNECT ON DATABASE app_db TO app_migrator, app_runtime, cube_readonly;

REVOKE CONNECT ON DATABASE openfga_db FROM PUBLIC;
GRANT CONNECT ON DATABASE openfga_db TO openfga_user;

REVOKE CONNECT ON DATABASE keycloak_db FROM PUBLIC;
GRANT CONNECT ON DATABASE keycloak_db TO keycloak_user;

REVOKE CONNECT ON DATABASE langfuse_db FROM PUBLIC;
GRANT CONNECT ON DATABASE langfuse_db TO langfuse_user;

REVOKE CONNECT ON DATABASE flagsmith_db FROM PUBLIC;
GRANT CONNECT ON DATABASE flagsmith_db TO flagsmith_user;

-- PgBouncer AUTH_QUERY 安全认证函数：固定 search_path、校验 rolcanlogin 与密码有效期、限定允许经池登录的运行时角色
CREATE OR REPLACE FUNCTION public.user_search(uname TEXT)
RETURNS TABLE (usename NAME, passwd TEXT) AS $$
    SELECT rolname::name, rolpassword::text
    FROM pg_catalog.pg_authid
    WHERE rolname = $1
      AND rolcanlogin
      AND (rolvaliduntil IS NULL OR rolvaliduntil > now())
      AND rolname IN ('app_runtime', 'cube_readonly', 'openfga_user');
$$ LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp;

REVOKE ALL ON FUNCTION public.user_search(TEXT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.user_search(TEXT) TO pgbouncer_auth;

COMMIT;
EOSQL

# 2. 在 app_db 安装扩展，单事务收口 public / analytics / audit 三套 schema 权限边界
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "app_db" <<'EOSQL'
BEGIN;

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_bigm;

-- public：业务表（app_runtime 读写、无 CREATE；cube_readonly 零权限）
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM cube_readonly;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM cube_readonly;
ALTER DEFAULT PRIVILEGES FOR ROLE app_migrator IN SCHEMA public
    REVOKE SELECT ON TABLES FROM cube_readonly;

GRANT USAGE, CREATE ON SCHEMA public TO app_migrator;
GRANT USAGE ON SCHEMA public TO app_runtime;
ALTER DEFAULT PRIVILEGES FOR ROLE app_migrator IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO app_runtime;
ALTER DEFAULT PRIVILEGES FOR ROLE app_migrator IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO app_runtime;

-- analytics：语义分析专用 schema（cube_readonly 仅可在此只读受控表/视图）
CREATE SCHEMA IF NOT EXISTS analytics AUTHORIZATION app_migrator;
REVOKE ALL ON SCHEMA analytics FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA analytics TO app_migrator;
GRANT USAGE ON SCHEMA analytics TO app_runtime;
GRANT USAGE ON SCHEMA analytics TO cube_readonly;
ALTER DEFAULT PRIVILEGES FOR ROLE app_migrator IN SCHEMA analytics
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO app_runtime;
ALTER DEFAULT PRIVILEGES FOR ROLE app_migrator IN SCHEMA analytics
    GRANT SELECT ON TABLES TO cube_readonly;

-- audit：不可篡改审计专用 schema（app_runtime 仅可追加 INSERT 与查询 SELECT，禁止 UPDATE/DELETE）
CREATE SCHEMA IF NOT EXISTS audit AUTHORIZATION app_migrator;
REVOKE ALL ON SCHEMA audit FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA audit TO app_migrator;
GRANT USAGE ON SCHEMA audit TO app_runtime;
ALTER DEFAULT PRIVILEGES FOR ROLE app_migrator IN SCHEMA audit
    GRANT INSERT, SELECT ON TABLES TO app_runtime;
ALTER DEFAULT PRIVILEGES FOR ROLE app_migrator IN SCHEMA audit
    GRANT USAGE, SELECT ON SEQUENCES TO app_runtime;

COMMIT;
EOSQL
