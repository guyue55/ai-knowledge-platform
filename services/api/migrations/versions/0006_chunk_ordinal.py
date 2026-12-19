"""为 public.document_chunks 增加 ordinal 段落序号列，保障详情回读严格保序。"""

from collections.abc import Sequence

from alembic import op

revision: str = "0006_chunk_ordinal"
down_revision: str | None = "0005_tenant_model_configs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE public.document_chunks ADD COLUMN IF NOT EXISTS ordinal INTEGER NOT NULL DEFAULT 0;"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE public.document_chunks DROP COLUMN IF EXISTS ordinal;")
