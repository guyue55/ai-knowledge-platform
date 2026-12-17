FROM pgvector/pgvector:0.8.7-pg17

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential postgresql-server-dev-17 git ca-certificates \
    && cd /tmp && git clone --depth 1 https://github.com/pgbigm/pg_bigm.git \
    && cd pg_bigm && make && make install \
    && rm -rf /tmp/pg_bigm \
    && apt-get purge -y --auto-remove build-essential postgresql-server-dev-17 git \
    && rm -rf /var/lib/apt/lists/*
