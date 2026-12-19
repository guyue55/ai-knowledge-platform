"""新增多租户持久化反馈表 public.qa_traces 与 public.qa_feedback（启用 FORCE RLS）。"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_qa_feedback"
down_revision: str | None = "0007_project_description"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "qa_traces",
        sa.Column("trace_id", sa.String(128), primary_key=True),
        sa.Column("tenant_id", sa.String(64), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("idx_qa_traces_tenant_user", "qa_traces", ["tenant_id", "user_id"])

    op.create_table(
        "qa_feedback",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("tenant_id", sa.String(64), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("trace_id", sa.String(128), nullable=False),
        sa.Column("user_id", sa.String(128), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("comment", sa.Text(), server_default="", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("tenant_id", "user_id", "trace_id", name="uq_qa_feedback_tenant_user_trace"),
    )

    for tbl in ("qa_traces", "qa_feedback"):
        fqn = f'"public"."{tbl}"'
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
    for tbl in ("qa_feedback", "qa_traces"):
        op.execute(f'DROP POLICY IF EXISTS tenant_isolation ON "public"."{tbl}";')
    op.drop_table("qa_feedback")
    op.drop_table("qa_traces")
