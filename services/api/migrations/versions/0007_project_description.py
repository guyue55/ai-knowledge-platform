"""为 public.projects 增加可选 description 描述列。"""

from collections.abc import Sequence

from alembic import op

revision: str = "0007_project_description"
down_revision: str | None = "0006_chunk_ordinal"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE public.projects ADD COLUMN IF NOT EXISTS description TEXT NOT NULL DEFAULT '';"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE public.projects DROP COLUMN IF EXISTS description;")
