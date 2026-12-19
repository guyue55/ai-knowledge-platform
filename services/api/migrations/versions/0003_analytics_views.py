"""创建 analytics.knowledge_metrics 受控分析视图（security_invoker=true 严格继承底表 PG17 RLS）。"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003_analytics_views"
down_revision: str | None = "0002_pgvector_hnsw"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE VIEW analytics.knowledge_metrics
        WITH (security_invoker = true) AS
        SELECT
            ds.id AS state_id,
            ds.tenant_id,
            ds.document_id,
            ds.source_system,
            ds.ingest_mode,
            ds.status,
            COALESCE(d.authority_tier, ds.authority_tier, 'reference') AS authority_tier,
            COALESCE(NULLIF(ds.metadata->>'product', ''), '未分类') AS product_module,
            ds.source_updated_at,
            ds.updated_at
        FROM public.document_state ds
        LEFT JOIN public.documents d
          ON d.tenant_id = ds.tenant_id AND d.id = ds.document_id;
        """
    )
    # 仅向 cube_readonly 授予分析视图与受 FORCE RLS 保护的最小底表只读权限；chunk 正文与审计表仍完全不可见
    op.execute("GRANT USAGE ON SCHEMA analytics TO cube_readonly;")
    op.execute("GRANT SELECT ON analytics.knowledge_metrics TO cube_readonly;")
    op.execute("GRANT SELECT ON public.document_state, public.documents TO cube_readonly;")


def downgrade() -> None:
    op.execute("REVOKE SELECT ON public.document_state, public.documents FROM cube_readonly;")
    op.execute("REVOKE SELECT ON analytics.knowledge_metrics FROM cube_readonly;")
    op.execute("DROP VIEW IF EXISTS analytics.knowledge_metrics;")
