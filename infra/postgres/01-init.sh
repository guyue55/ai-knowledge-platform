#!/bin/bash
set -euo pipefail

# 1. 创建各服务独立最小权限非超级用户角色（全部 NOSUPERUSER NOBYPASSRLS）与各自独立逻辑库
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "postgres" <<-EOSQL
    DO \$\$
    BEGIN
        IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'app_migrator') THEN
            CREATE ROLE app_migrator WITH LOGIN PASSWORD '${APP_MIGRATOR_PASSWORD}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
        END IF;
        IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'app_runtime') THEN
            CREATE ROLE app_runtime WITH LOGIN PASSWORD '${APP_RUNTIME_PASSWORD}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
        END IF;
        IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'cube_readonly') THEN
            CREATE ROLE cube_readonly WITH LOGIN PASSWORD '${CUBE_READONLY_PASSWORD}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
        END IF;
        IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'openfga_user') THEN
            CREATE ROLE openfga_user WITH LOGIN PASSWORD '${OPENFGA_DB_PASSWORD}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
        END IF;
        IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'keycloak_user') THEN
            CREATE ROLE keycloak_user WITH LOGIN PASSWORD '${KEYCLOAK_DB_PASSWORD}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
        END IF;
        IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'langfuse_user') THEN
            CREATE ROLE langfuse_user WITH LOGIN PASSWORD '${LANGFUSE_DB_PASSWORD}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
        END IF;
        IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'flagsmith_user') THEN
            CREATE ROLE flagsmith_user WITH LOGIN PASSWORD '${FLAGSMITH_DB_PASSWORD}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
        END IF;
        IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'pgbouncer_auth') THEN
            CREATE ROLE pgbouncer_auth WITH LOGIN PASSWORD '${PGBOUNCER_AUTH_PASSWORD}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
        END IF;
    END
    \$\$;

    CREATE DATABASE app_db OWNER app_migrator;
    CREATE DATABASE openfga_db OWNER openfga_user;
    CREATE DATABASE keycloak_db OWNER keycloak_user;
    CREATE DATABASE langfuse_db OWNER langfuse_user;
    CREATE DATABASE flagsmith_db OWNER flagsmith_user;
EOSQL

# 2. 在业务库安装扩展，严格收口 app_runtime（无 CREATE 权限）与 cube_readonly（仅限 analytics schema 只读）
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "app_db" <<-EOSQL
    CREATE EXTENSION IF NOT EXISTS vector;
    CREATE EXTENSION IF NOT EXISTS pg_bigm;
    REVOKE CREATE ON SCHEMA public FROM PUBLIC;
    GRANT USAGE, CREATE ON SCHEMA public TO app_migrator;
    GRANT USAGE ON SCHEMA public TO app_runtime;
    CREATE SCHEMA IF NOT EXISTS analytics AUTHORIZATION app_migrator;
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

# 3. 为所有逻辑库安装 SECURITY DEFINER 的 user_search 函数供 PgBouncer AUTH_QUERY 动态认证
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
