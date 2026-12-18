FROM python:3.12-slim-bookworm AS builder
COPY --from=ghcr.io/astral-sh/uv:0.12.17 /uv /usr/local/bin/uv

WORKDIR /app
COPY packages/shared-py ./packages/shared-py
COPY services/ingestion/pyproject.toml services/ingestion/uv.lock ./services/ingestion/
COPY services/ingestion/src ./services/ingestion/src

WORKDIR /app/services/ingestion
RUN uv sync --frozen --no-dev --no-editable

FROM python:3.12-slim-bookworm
WORKDIR /app/services/ingestion
COPY --from=builder /app/services/ingestion/.venv /app/services/ingestion/.venv
ENV PATH="/app/services/ingestion/.venv/bin:$PATH"
CMD ["python", "-c", "import ingestion; print('ingestion-worker ready')"]
