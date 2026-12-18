#!/bin/bash
set -euo pipefail

# 幂等权限收口脚本：新卷初始化时由 /docker-entrypoint-initdb.d/ 自动执行；
# 已有旧数据卷升级时可安全重复执行：
#   docker compose exec postgres bash /docker-entrypoint-initdb.d/02-harden-grants.sh

# 1. 收回所有逻辑库的 PUBLIC CONNECT，按最小权限显式授权（防止服务间跨库连接）
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "postgres" <<-EOSQL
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
EOSQL

# 2. 在 app_db 安装扩展，严格收口 app_runtime（无 CREATE）与 cube_readonly（仅限 analytics schema 只读）
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "app_db" <<-EOSQL
    CREATE EXTENSION IF NOT EXISTS vector;
    CREATE EXTENSION IF NOT EXISTS pg_bigm;

    REVOKE CREATE ON SCHEMA public FROM PUBLIC;
    REVOKE ALL ON SCHEMA public FROM cube_readonly;
    REVOKE ALL ON ALL TABLES IN SCHEMA public FROM cube_readonly;
    ALTER DEFAULT PRIVILEGES FOR ROLE app_migrator IN SCHEMA public
        REVOKE SELECT ON TABLES FROM cube_readonly;

    GRANT USAGE, CREATE ON SCHEMA public TO app_migrator;
    GRANT USAGE ON SCHEMA public TO app_runtime;

    CREATE SCHEMA IF NOT EXISTS analytics AUTHORIZATION app_migrator;
    REVOKE ALL ON SCHEMA analytics FROM PUBLIC;
    GRANT USAGE, CREATE ON SCHEMA analytics TO app_migrator;
    GRANT USAGE ON SCHEMA analytics TO app_runtime;
    GRANT USAGE ON SCHEMA analytics TO cube_readonly;

    ALTER DEFAULT PRIVILEGES FOR ROLE app_migrator IN SCHEMA public
        GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO app_runtime;
    ALTER DEFAULT PRIVILEGES FOR ROLE app_migrator IN SCHEMA public
        GRANT USAGE, SELECT ON SEQUENCES TO app_runtime;
    ALTER DEFAULT PRIVILEGES FOR ROLE app_migrator IN SCHEMA analytics
        GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO app_runtime;
    ALTER DEFAULT PRIVILEGES FOR ROLE app_migrator IN SCHEMA analytics
        GRANT SELECT ON TABLES TO cube_readonly;
EOSQL

# 3. 为 PgBouncer AUTH_QUERY 安装 SECURITY DEFINER 的 user_search 函数（postgres 为 AUTH_DBNAME）
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "postgres" <<-EOSQL
    CREATE OR REPLACE FUNCTION public.user_search(uname TEXT)
    RETURNS TABLE (usename NAME, passwd TEXT) AS \$\$
        SELECT usename, passwd FROM pg_shadow WHERE usename = \$1;
    \$\$ LANGUAGE sql SECURITY DEFINER;
    REVOKE ALL ON FUNCTION public.user_search(TEXT) FROM PUBLIC;
    GRANT EXECUTE ON FUNCTION public.user_search(TEXT) TO pgbouncer_auth;
EOSQL
