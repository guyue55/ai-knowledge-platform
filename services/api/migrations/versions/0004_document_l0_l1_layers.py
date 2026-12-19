"""为 public.documents 增加版本化 L0 摘要（abstract_l0）与 L1 结构化概览（overview_l1）列。"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004_document_l0_l1_layers"
down_revision: str | None = "0003_analytics_views"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE public.documents ADD COLUMN IF NOT EXISTS abstract_l0 TEXT NOT NULL DEFAULT '';"
    )
    op.execute(
        "ALTER TABLE public.documents ADD COLUMN IF NOT EXISTS overview_l1 TEXT NOT NULL DEFAULT '';"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE public.documents DROP COLUMN IF EXISTS overview_l1;")
    op.execute("ALTER TABLE public.documents DROP COLUMN IF EXISTS abstract_l0;")
