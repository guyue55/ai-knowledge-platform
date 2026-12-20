"""新增 public.ingest_tombstones 墓碑表（FORCE RLS），拦截首次删除后晚到的旧入库事件。

Revision ID: 0013_ingest_tombstones
Revises: 0012_ocr_model_type
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013_ingest_tombstones"
down_revision: str | None = "0012_ocr_model_type"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ingest_tombstones",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("tenant_id", sa.String(64), sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("source_system", sa.String(128), nullable=False),
        sa.Column("external_id", sa.String(256), nullable=False),
        sa.Column("source_updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("credential_id", sa.String(128), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("tenant_id", "source_system", "external_id", name="uq_ingest_tombstones_source"),
    )
    fqn = '"public"."ingest_tombstones"'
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
    op.execute('DROP POLICY IF EXISTS tenant_isolation ON "public"."ingest_tombstones";')
    op.drop_table("ingest_tombstones")
