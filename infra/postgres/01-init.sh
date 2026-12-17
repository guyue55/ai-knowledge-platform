#!/bin/bash
set -euo pipefail

# 使用环境变量动态创建多服务逻辑库、受限运行时账号与 PgBouncer AUTH_QUERY 函数
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "postgres" <<-EOSQL
    CREATE DATABASE app_db;
    CREATE DATABASE openfga_db;
    CREATE DATABASE keycloak_db;
    CREATE DATABASE langfuse_db;
    CREATE DATABASE flagsmith_db;

    DO \$\$
    BEGIN
        IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'app_runtime') THEN
            CREATE ROLE app_runtime WITH LOGIN PASSWORD '${APP_RUNTIME_PASSWORD}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
        END IF;
        IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'pgbouncer_auth') THEN
            CREATE ROLE pgbouncer_auth WITH LOGIN PASSWORD '${PGBOUNCER_AUTH_PASSWORD}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
        END IF;
    END
    \$\$;
EOSQL

# 在业务库启用向量与中文二元全文检索扩展，并授予 app_runtime 最小权限
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "app_db" <<-EOSQL
    CREATE EXTENSION IF NOT EXISTS vector;
    CREATE EXTENSION IF NOT EXISTS pg_bigm;
    GRANT USAGE, CREATE ON SCHEMA public TO app_runtime;
    ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO app_runtime;
    ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO app_runtime;
EOSQL

# 为所有走 PgBouncer 的逻辑库安装 SECURITY DEFINER 的 user_search 函数，实现动态多用户认证
for db in postgres app_db openfga_db keycloak_db langfuse_db flagsmith_db; do
    psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$db" <<-EOSQL
        CREATE OR REPLACE FUNCTION public.user_search(uname TEXT)
        RETURNS TABLE (usename NAME, passwd TEXT) AS \$\$
            SELECT usename, passwd FROM pg_shadow WHERE usename = \$1;
        \$\$ LANGUAGE sql SECURITY DEFINER;
        REVOKE ALL ON FUNCTION public.user_search(TEXT) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION public.user_search(TEXT) TO pgbouncer_auth;
EOSQL
done
