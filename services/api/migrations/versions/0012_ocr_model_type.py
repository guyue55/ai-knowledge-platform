"""扩展 tenant_model_configs 的 model_type 约束以支持 ocr（自建 MinerU / 外部 OCR 服务）。

Revision ID: 0012_ocr_model_type
Revises: 0011_ingest_credentials
Create Date: 2026-12-19
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0012_ocr_model_type"
down_revision: str | None = "0011_ingest_credentials"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("ck_tenant_model_type", "tenant_model_configs", type_="check")
    op.create_check_constraint(
        "ck_tenant_model_type",
        "tenant_model_configs",
        "model_type IN ('llm', 'embedding', 'rerank', 'ocr')",
    )


def downgrade() -> None:
    op.execute("DELETE FROM public.tenant_model_configs WHERE model_type = 'ocr'")
    op.drop_constraint("ck_tenant_model_type", "tenant_model_configs", type_="check")
    op.create_check_constraint(
        "ck_tenant_model_type",
        "tenant_model_configs",
        "model_type IN ('llm', 'embedding', 'rerank')",
    )
