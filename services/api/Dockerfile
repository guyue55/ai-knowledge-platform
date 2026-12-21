FROM python:3.12-slim-bookworm AS builder
COPY --from=ghcr.io/astral-sh/uv:0.12.17 /uv /usr/local/bin/uv

WORKDIR /app
COPY packages/shared-py ./packages/shared-py
COPY services/api/pyproject.toml services/api/uv.lock ./services/api/
COPY services/api/src ./services/api/src
COPY services/api/alembic.ini ./services/api/
COPY services/api/migrations ./services/api/migrations

WORKDIR /app/services/api
RUN uv sync --frozen --no-dev --no-editable

FROM python:3.12-slim-bookworm
RUN groupadd --system --gid 10001 appuser && useradd --system --uid 10001 --gid appuser --no-create-home appuser
WORKDIR /app/services/api
COPY --from=builder --chown=appuser:appuser /app/services/api/.venv /app/services/api/.venv
COPY --from=builder --chown=appuser:appuser /app/services/api/alembic.ini ./alembic.ini
COPY --from=builder --chown=appuser:appuser /app/services/api/migrations ./migrations
ENV PATH="/app/services/api/.venv/bin:$PATH"
USER appuser
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --retries=5 --start-period=15s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3)" || exit 1
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
