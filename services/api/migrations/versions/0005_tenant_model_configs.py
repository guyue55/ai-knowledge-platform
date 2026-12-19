"""新增租户级模型与服务配置表 public.tenant_model_configs（启用 FORCE RLS）。"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_tenant_model_configs"
down_revision: str | None = "0004_document_l0_l1_layers"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "tenant_model_configs",
        sa.Column("tenant_id", sa.String(64), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("model_type", sa.String(32), nullable=False),
        sa.Column("provider", sa.String(64), server_default="openai_compatible", nullable=False),
        sa.Column("base_url", sa.String(500), server_default="", nullable=False),
        sa.Column("model_name", sa.String(200), server_default="", nullable=False),
        sa.Column("api_key", sa.Text(), server_default="", nullable=False),
        sa.Column("dimensions", sa.Integer(), server_default="768", nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("updated_by", sa.String(128), server_default="", nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", "model_type", name="pk_tenant_model_configs"),
        sa.CheckConstraint("model_type IN ('llm', 'embedding', 'rerank')", name="ck_tenant_model_type"),
    )
    op.execute('ALTER TABLE "public"."tenant_model_configs" ENABLE ROW LEVEL SECURITY;')
    op.execute('ALTER TABLE "public"."tenant_model_configs" FORCE ROW LEVEL SECURITY;')
    op.execute(
        """
        CREATE POLICY tenant_isolation ON "public"."tenant_model_configs"
        USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), ''))
        WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), ''));
        """
    )


def downgrade() -> None:
    op.execute('DROP POLICY IF EXISTS tenant_isolation ON "public"."tenant_model_configs";')
    op.drop_table("tenant_model_configs")
