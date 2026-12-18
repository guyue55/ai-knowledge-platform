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

# 2. 权限收口与扩展初始化统一由幂等脚本 02-harden-grants.sh 完成（新卷自动顺序执行，旧卷可手工重复执行）
