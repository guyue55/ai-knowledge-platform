"""初始多租户 Schema、复合外键与强制 Fail-Closed RLS 策略。"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial_rls_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# 所有启用 ENABLE + FORCE ROW LEVEL SECURITY 的多租户表
RLS_TABLES: tuple[tuple[str, str], ...] = (
    ("public", "projects"),
    ("public", "folders"),
    ("public", "documents"),
    ("public", "document_state"),
    ("public", "ingest_jobs"),
    ("public", "document_chunks"),
    ("public", "knowledge_reviews"),
    ("public", "authz_outbox"),
    ("audit", "audit_events"),
)


def upgrade() -> None:
    op.create_table(
        "tenants",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "projects",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("tenant_id", sa.String(64), sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("is_public", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("tenant_id", "id", name="uq_projects_tenant_id"),
    )
    op.create_index("idx_projects_tenant_created", "projects", ["tenant_id", "created_at"])

    op.create_table(
        "folders",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("project_id", sa.String(64), nullable=False),
        sa.Column("parent_id", sa.String(64), nullable=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("tenant_id", "project_id", "id", name="uq_folders_tenant_project_id"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id"],
            ["projects.tenant_id", "projects.id"],
            name="fk_folders_tenant_project",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id", "parent_id"],
            ["folders.tenant_id", "folders.project_id", "folders.id"],
            name="fk_folders_parent_same_project",
            ondelete="CASCADE",
        ),
    )
    op.create_index("idx_folders_tenant_project", "folders", ["tenant_id", "project_id"])

    op.create_table(
        "documents",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("project_id", sa.String(64), nullable=False),
        sa.Column("folder_id", sa.String(64), nullable=True),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("status", sa.String(32), server_default="active", nullable=False),
        sa.Column("authority_tier", sa.String(32), server_default="reference", nullable=False),
        sa.Column("current_version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("valid_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("superseded_by", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("tenant_id", "id", name="uq_documents_tenant_id"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id"],
            ["projects.tenant_id", "projects.id"],
            name="fk_documents_tenant_project",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id", "folder_id"],
            ["folders.tenant_id", "folders.project_id", "folders.id"],
            name="fk_documents_folder_same_project",
            ondelete="SET NULL",
        ),
    )
    op.create_index("idx_documents_tenant_updated", "documents", ["tenant_id", "updated_at"])
    op.create_index("idx_documents_tenant_container", "documents", ["tenant_id", "project_id", "folder_id"])

    op.create_table(
        "document_state",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("document_id", sa.String(64), nullable=False),
        sa.Column("source_system", sa.String(128), nullable=False),
        sa.Column("external_id", sa.String(256), nullable=False),
        sa.Column("source_updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("generation", sa.BigInteger(), server_default="1", nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("ingest_mode", sa.String(16), server_default="raw", nullable=False),
        sa.Column("authority_tier", sa.String(32), server_default="reference", nullable=False),
        sa.Column("provenance", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("metadata", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("extraction_version", sa.String(32), server_default="v1", nullable=False),
        sa.Column("status", sa.String(32), server_default="queued", nullable=False),
        sa.Column("last_job_id", sa.String(64), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("tenant_id", "source_system", "external_id", name="uq_doc_state_tenant_source_ext"),
    )
    op.create_index("idx_doc_state_tenant_status", "document_state", ["tenant_id", "status"])

    op.create_table(
        "ingest_jobs",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("source_system", sa.String(128), nullable=False),
        sa.Column("external_id", sa.String(256), nullable=False),
        sa.Column("generation", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(32), server_default="queued", nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_by_credential", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("idx_ingest_jobs_tenant_status", "ingest_jobs", ["tenant_id", "status"])

    op.create_table(
        "document_chunks",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("document_id", sa.String(64), nullable=False),
        sa.Column("document_version", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.String(64), nullable=False),
        sa.Column("folder_id", sa.String(64), nullable=True),
        sa.Column("heading_path", sa.String(500), server_default="", nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("embedding_model", sa.String(128), nullable=False),
        sa.Column("embedding_version", sa.String(64), nullable=False),
        sa.Column("chunker_version", sa.String(32), server_default="v1", nullable=False),
        sa.Column("context_version", sa.String(32), server_default="v1", nullable=False),
        sa.Column("status", sa.String(32), server_default="active", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "document_id"],
            ["documents.tenant_id", "documents.id"],
            name="fk_chunks_tenant_doc",
            ondelete="CASCADE",
        ),
    )
    op.create_index("idx_chunks_tenant_doc_ver", "document_chunks", ["tenant_id", "document_id", "document_version"])
    op.create_index("idx_chunks_tenant_container", "document_chunks", ["tenant_id", "project_id", "folder_id"])

    op.create_table(
        "knowledge_reviews",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("document_id", sa.String(64), nullable=False),
        sa.Column("candidate_generation", sa.BigInteger(), nullable=False),
        sa.Column("reason", sa.String(200), nullable=False),
        sa.Column("status", sa.String(32), server_default="pending", nullable=False),
        sa.Column("reviewer_id", sa.String(128), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("idx_reviews_tenant_status", "knowledge_reviews", ["tenant_id", "status"])

    op.create_table(
        "authz_outbox",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("aggregate_type", sa.String(64), nullable=False),
        sa.Column("aggregate_id", sa.String(64), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.String(32), server_default="pending", nullable=False),
        sa.Column("retry_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("idx_authz_outbox_tenant_status", "authz_outbox", ["tenant_id", "status"])

    op.create_table(
        "audit_events",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("actor_id", sa.String(128), nullable=False),
        sa.Column("action", sa.String(128), nullable=False),
        sa.Column("resource_type", sa.String(64), nullable=False),
        sa.Column("resource_id", sa.String(128), nullable=False),
        sa.Column("detail", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        schema="audit",
    )
    op.create_index("idx_audit_events_tenant_created", "audit_events", ["tenant_id", "created_at"], schema="audit")

    # 强制启用 ENABLE + FORCE ROW LEVEL SECURITY（缺失 app.tenant_id 时 Fail-Closed 全拒绝）
    for schema, table in RLS_TABLES:
        fqn = f'"{schema}"."{table}"'
        op.execute(f"ALTER TABLE {fqn} ENABLE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE {fqn} FORCE ROW LEVEL SECURITY;")
        op.execute(
            f"""
            CREATE POLICY tenant_isolation ON {fqn}
            USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), ''))
            WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), ''));
            """
        )


def downgrade() -> None:
    for schema, table in reversed(RLS_TABLES):
        fqn = f'"{schema}"."{table}"'
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {fqn};")
    op.drop_table("audit_events", schema="audit")
    op.drop_table("authz_outbox")
    op.drop_table("knowledge_reviews")
    op.drop_table("document_chunks")
    op.drop_table("ingest_jobs")
    op.drop_table("document_state")
    op.drop_table("documents")
    op.drop_table("folders")
    op.drop_table("projects")
    op.drop_table("tenants")
