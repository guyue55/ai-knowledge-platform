FROM pgvector/pgvector:0.8.7-pg17

ARG PG_BIGM_TAG=v1.2-20261118

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential postgresql-server-dev-17 git ca-certificates \
    && cd /tmp && git clone --depth 1 --branch "${PG_BIGM_TAG}" https://github.com/pgbigm/pg_bigm.git \
    && cd pg_bigm && make USE_PGXS=1 && make USE_PGXS=1 install \
    && rm -rf /tmp/pg_bigm \
    && apt-get purge -y --auto-remove build-essential postgresql-server-dev-17 git \
    && rm -rf /var/lib/apt/lists/*
