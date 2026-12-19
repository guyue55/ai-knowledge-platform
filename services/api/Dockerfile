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
WORKDIR /app/services/api
COPY --from=builder /app/services/api/.venv /app/services/api/.venv
COPY --from=builder /app/services/api/alembic.ini ./alembic.ini
COPY --from=builder /app/services/api/migrations ./migrations
ENV PATH="/app/services/api/.venv/bin:$PATH"
EXPOSE 8000
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
