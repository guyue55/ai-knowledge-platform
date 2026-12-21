"""为 public.chat_messages 新增 meta JSONB 列，持久化检索步骤、思考过程、耗时与拒答状态。

Revision ID: 0014_chat_message_meta
Revises: 0013_ingest_tombstones
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0014_chat_message_meta"
down_revision: str | None = "0013_ingest_tombstones"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "chat_messages",
        sa.Column(
            "meta",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("chat_messages", "meta")
