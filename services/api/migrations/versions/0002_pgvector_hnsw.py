"""为 document_chunks 增加 pgvector 768 维向量列、HNSW 索引与 pg_bigm GIN 索引。"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002_pgvector_hnsw"
down_revision: str | None = "0001_initial_rls_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE public.document_chunks ADD COLUMN IF NOT EXISTS embedding vector(768);")
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_chunks_embedding_hnsw
        ON public.document_chunks USING hnsw (embedding vector_cosine_ops);
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_chunks_content_bigm
        ON public.document_chunks USING gin (content gin_bigm_ops);
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS public.idx_chunks_content_bigm;")
    op.execute("DROP INDEX IF EXISTS public.idx_chunks_embedding_hnsw;")
    op.execute("ALTER TABLE public.document_chunks DROP COLUMN IF EXISTS embedding;")
