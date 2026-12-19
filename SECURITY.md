# 安全政策（Security Policy）

## 报告安全漏洞

如果你在本项目中发现了安全漏洞（例如多租户隔离绕过、RLS / OpenFGA 授权缺陷、注入风险或凭据泄露），**请不要直接提交公开 Issue**。

请通过以下方式私密反馈：

1. 使用 GitHub 仓库的 **Security → Report a vulnerability**（Private Vulnerability Reporting）提交报告；
2. 说明复现步骤、受影响版本/提交、可能的影响面及建议修复方向（如有）。

我们会尽快确认并协同修复。

## 本地开发默认凭据说明

- `infra/.env.example`、`scripts/init-keycloak-realm.py` 及部分本地联调文档中包含的密码、密钥与演示账号**仅用于本地开发与回归测试**。
- 任何非本地（预发 / 生产）部署前，**必须**替换所有数据库、Keycloak、OpenFGA、RustFS、JWT 与 M2M 凭据，并按最小权限配置网络暴露面（仅对外暴露 Caddy 入口）。
- 本仓库严禁提交真实的 `.env`、私钥（`*.pem`/`*.key`）或第三方 API Key。

## 安全边界基线

- 数据库表采用 PostgreSQL `FORCE ROW LEVEL SECURITY` 按租户隔离（Alembic 迁移 `0001`–`0012` 共 16 处声明）。
- 文档与知识库访问执行两段式权限过滤（数据库 RLS + OpenFGA）。
- 外部入库 M2M 凭据仅存储哈希值，且受 `allowed_source_systems`、`allowed_project_ids` 与 `max_authority_tier` 约束。
