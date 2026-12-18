#!/bin/bash
set -euo pipefail

# 1. 创建各服务独立最小权限非超级用户角色（全部 NOSUPERUSER NOBYPASSRLS）与各自独立逻辑库
# 使用 psql -q -v + :'var' + format('%L') 安全传参，且不向 stdout 返回任何密码值（避免容器初始化日志泄露明文）
psql -q -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "postgres" \
    -v app_migrator_pw="$APP_MIGRATOR_PASSWORD" \
    -v app_runtime_pw="$APP_RUNTIME_PASSWORD" \
    -v cube_readonly_pw="$CUBE_READONLY_PASSWORD" \
    -v openfga_db_pw="$OPENFGA_DB_PASSWORD" \
    -v keycloak_db_pw="$KEYCLOAK_DB_PASSWORD" \
    -v langfuse_db_pw="$LANGFUSE_DB_PASSWORD" \
    -v flagsmith_db_pw="$FLAGSMITH_DB_PASSWORD" \
    -v pgbouncer_auth_pw="$PGBOUNCER_AUTH_PASSWORD" <<'EOSQL'
SELECT 1 WHERE set_config('init.app_migrator_pw', :'app_migrator_pw', false) IS NULL;
SELECT 1 WHERE set_config('init.app_runtime_pw', :'app_runtime_pw', false) IS NULL;
SELECT 1 WHERE set_config('init.cube_readonly_pw', :'cube_readonly_pw', false) IS NULL;
SELECT 1 WHERE set_config('init.openfga_db_pw', :'openfga_db_pw', false) IS NULL;
SELECT 1 WHERE set_config('init.keycloak_db_pw', :'keycloak_db_pw', false) IS NULL;
SELECT 1 WHERE set_config('init.langfuse_db_pw', :'langfuse_db_pw', false) IS NULL;
SELECT 1 WHERE set_config('init.flagsmith_db_pw', :'flagsmith_db_pw', false) IS NULL;
SELECT 1 WHERE set_config('init.pgbouncer_auth_pw', :'pgbouncer_auth_pw', false) IS NULL;

DO $$
DECLARE
    role_spec RECORD;
BEGIN
    FOR role_spec IN
        SELECT * FROM (VALUES
            ('app_migrator',   'init.app_migrator_pw'),
            ('app_runtime',    'init.app_runtime_pw'),
            ('cube_readonly',  'init.cube_readonly_pw'),
            ('openfga_user',   'init.openfga_db_pw'),
            ('keycloak_user',  'init.keycloak_db_pw'),
            ('langfuse_user',  'init.langfuse_db_pw'),
            ('flagsmith_user', 'init.flagsmith_db_pw'),
            ('pgbouncer_auth', 'init.pgbouncer_auth_pw')
        ) AS t(role_name, guc_name)
    LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = role_spec.role_name) THEN
            EXECUTE format(
                'CREATE ROLE %I WITH LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS',
                role_spec.role_name,
                current_setting(role_spec.guc_name)
            );
        END IF;
    END LOOP;
END
$$;

CREATE DATABASE app_db OWNER app_migrator;
CREATE DATABASE openfga_db OWNER openfga_user;
CREATE DATABASE keycloak_db OWNER keycloak_user;
CREATE DATABASE langfuse_db OWNER langfuse_user;
CREATE DATABASE flagsmith_db OWNER flagsmith_user;
EOSQL

# 2. 权限收口与扩展初始化统一由幂等脚本 02-harden-grants.sh 完成（新卷自动顺序执行，旧卷可手工重复执行）
