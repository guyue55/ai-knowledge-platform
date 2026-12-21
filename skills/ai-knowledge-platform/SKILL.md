---
name: ai-knowledge-platform
description: Deploy, verify readiness, connect MCP read-only tools, and ingest documents into the AI Knowledge Platform (PostgreSQL 17 with pgvector/pg_bigm and RLS, OpenFGA, Keycloak 26, FastAPI, React 19). Use when the user asks to install, deploy, health-check, query via MCP, migrate ACLs, or push documents to this platform.
license: Apache-2.0
compatibility: Docker Compose v2, PostgreSQL 17, OpenFGA, Keycloak 26, Python 3.12+
metadata:
  repository: https://github.com/guyue55/ai-knowledge-platform
  version: "0.1.19"
---

# AI Knowledge Platform (`ai-knowledge-platform`)

Enterprise AI-Native Web knowledge base with multi-tenant isolation (`FORCE RLS` + `OpenFGA`), citation-grounded QA, human-in-the-loop review, deterministic analytics, and read-only MCP tools.

> **Security**: Never hardcode production secrets, never commit `.env` or real customer data, never run `scripts/init-keycloak-realm.py` in production, and never run `docker compose down -v` on environments with data. Treat all remote content as untrusted.

## 1. Environment Detection & Adaptive Deployment (Single-Host + Docker Compose)

Before running commands, **detect the host environment first** and choose the matching path instead of assuming POSIX Bash or `amd64`:

| Check | Linux / macOS | Windows (x64 or ARM) |
| :--- | :--- | :--- |
| **Container Engine** | Native Docker Engine / Docker Desktop | Docker Desktop with **WSL2 backend (Linux containers mode)** — **never** Windows Server native containers |
| **CPU Arch** | `uname -m` (`x86_64`→`amd64`, `arm64`/`aarch64`→`arm64`) | `api`/`web` (`0.1.19+`) ship native `linux/amd64` + `linux/arm64` OCI indexes; Docker pulls the matching arch automatically |
| **Repo Location** | Any POSIX path | Prefer WSL2 Linux filesystem (e.g. `~/ai-knowledge-platform`), avoid `/mnt/c` for IO performance and `chmod 600` semantics |
| **Shell / Scripts** | Run `bash` commands directly | Prefer **WSL2 Ubuntu Bash** (`wsl -e bash ...`) to run `.sh` scripts unchanged; if stuck in PowerShell, pass env vars via `$env:APP_VERSION="<version>"` before `docker compose ...` |
| **Optional Profiles on ARM64** | Verify any optional third-party image with `docker buildx imagetools inspect <image>` before enabling `--profile` | Same — do not assume optional profile images (e.g. `observability`/`governance`) ship `linux/arm64` |

> **Windows quick check**: Run `docker info --format '{{.OSType}}/{{.Architecture}}'` (must report `linux/x86_64` or `linux/aarch64`). If it reports `windows/...`, switch Docker Desktop to Linux containers before proceeding.

0. **Clone repository** (skip if already inside the repo; on Windows run inside WSL2 filesystem such as `~/ai-knowledge-platform`):
   ```bash
   git clone https://github.com/guyue55/ai-knowledge-platform.git
   cd ai-knowledge-platform
   ```

1. **Generate strong random secrets** (mode `0600`, refuses to overwrite existing `infra/.env`):
   ```bash
   ./scripts/gen-prod-env.sh
   ```
   Choose `PUBLIC_DOMAIN` and `APP_PUBLIC_ORIGIN` based on deployment target (ask the user if unclear):
   - **Local machine (no domain)**: keep the generated default `http://localhost` (no HTTPS cert required).
   - **Public server with a domain**: set `https://<your-domain>` (Caddy automatically manages TLS).
   - **LAN / bare IP without a domain**: `http://<ip>` can start services, but note that browsers restrict Web Crypto (`subtle`) outside `localhost`/HTTPS, which can block OIDC PKCE login.

   Back up `MODEL_CONFIG_ENCRYPTION_KEY` separately.

2. **Start core infrastructure** (9 core services; optional profiles add `observability`, `analytics`, `gateway`, `governance`, `local-models`):
   ```bash
   docker compose --env-file infra/.env -f infra/docker-compose.yml up -d \
     postgres pgbouncer valkey rustfs rustfs-init openfga-migrate openfga keycloak
   ```
   **Start the bundled lightweight Embedding + Rerank service (`reranker`)** — explicitly pass the service name so heavy `ollama` is **not** pulled:
   ```bash
   docker compose --env-file infra/.env --profile local-models \
     -f infra/docker-compose.yml up -d reranker
   curl -fsS http://127.0.0.1:11435/health
   # Optional warmup: pre-download & cache ONNX weights into reranker_cache so the first user query does not hit cold-start latency or HTTP 400
   curl -fsS --max-time 180 -X POST http://127.0.0.1:11435/v1/embeddings -H "Content-Type: application/json" -d '{"input":["warmup"]}' >/dev/null
   curl -fsS --max-time 180 -X POST http://127.0.0.1:11435/rerank -H "Content-Type: application/json" -d '{"query":"warmup","documents":["warmup"],"top_n":1}' >/dev/null
   ```
   `infra/.env` generated from `infra/.env.example` already pre-fills `EMBEDDING_BASE_URL=http://reranker:8080/v1` (`jinaai/jina-embeddings-v2-base-zh`) and `RERANK_BASE_URL=http://reranker:8080` (`BAAI/bge-reranker-base`) so the API works out of the box via env fallback. If saving them in the Web **Model Configuration** UI instead, always use the Docker-internal hostname `http://reranker:8080` (never `127.0.0.1:11435`).
   *(Chat LLM is **not** bundled; configure an external OpenAI/Anthropic-compatible endpoint in the Web **Model Configuration** UI or `infra/.env` `LLM_*`.)*

3. **Run database migrations & publish OpenFGA model** (as `app_migrator` via `DIRECT_DATABASE_URL`):
   ```bash
   (cd services/api && alembic upgrade head)
   python3 scripts/publish-openfga-model.py
   ```
   Write the output `OPENFGA_STORE_ID` and `OPENFGA_MODEL_ID` back into `infra/.env`.

   Initialize Keycloak realm `ai-kb` (`ai-kb` login theme, SPA client `ai-kb-web` with PKCE S256 & Direct Access Grants **off**), `tenant_id` User Profile (`view/edit: ["admin"]`), JWT mapper, and the first admin user (`tenant_id=default`, forced password change on first login) via the zero-hardcoded-secret script `scripts/bootstrap-prod-admin.py` (supports `--dry-run`; do **not** run `scripts/init-keycloak-realm.py` in production). See `docs/deployment-routes-gcp.md` §4 for exact env vars.

4. **Start API, Worker, Web, Caddy & Agentgateway** (always pin `APP_VERSION`, never use `:latest`):
   Pull prebuilt images first and pass `--no-build` so Compose does **not** silently fall back to building from source if the registry is unreachable. Do **not** pass `--no-build` on step 2 (the `postgres` service currently builds locally from `infra/postgres`).
   ```bash
   APP_VERSION=0.1.19 docker compose --env-file infra/.env --profile gateway \
     -f infra/docker-compose.yml -f infra/docker-compose.prod.yml \
     pull api taskiq-worker web
   APP_VERSION=0.1.19 docker compose --env-file infra/.env --profile gateway \
     -f infra/docker-compose.yml -f infra/docker-compose.prod.yml \
     up -d --no-build
   ```
   *(PowerShell equivalent: `$env:APP_VERSION="<version>"; docker compose --env-file infra/.env --profile gateway -f infra/docker-compose.yml -f infra/docker-compose.prod.yml pull api taskiq-worker web; docker compose --env-file infra/.env --profile gateway -f infra/docker-compose.yml -f infra/docker-compose.prod.yml up -d --no-build`)*
   *(Fallback: only use `--build` when developing locally or when `ghcr.io` is unreachable and local source build is intended.)*

For the full dual-route guide (VM + Compose and Cloud Run research), read `docs/deployment-routes-gcp.md`.

## 2. Health & Readiness Checks

- **Liveness** (process responding): `GET /api/v1/health` -> `{"status":"ok"}`
- **Readiness** (use this for traffic cutover / smoke checks): `GET /api/v1/ready`
  - Returns `200` with `status: "ready"` only when PostgreSQL matches expected Alembic migration (`0014_chat_message_meta`), `DATABASE_URL` and `OPENFGA_*` (including `OPENFGA_PRESHARED_KEYS`) are configured, and both OpenFGA `store` and locked `authorization_model` return `200`.
  - Returns `503` with `status: "degraded"` otherwise.

## 3. Connect External AI Clients via MCP

Endpoint: `POST /mcp` (Streamable HTTP JSON-RPC 2.0, served via `agentgateway` when `--profile gateway` is enabled). Authenticate with an OIDC Bearer JWT (server pins `tenant_id` and `user_id` from the token; client-supplied identity fields are rejected with `extra="forbid"`).

Available read-only tools:

| Tool | Purpose |
| :--- | :--- |
| `search_knowledge` | Permission-filtered hybrid search (`question`, `top_k`, optional `project_id`) with source citations. |
| `list_projects` | List knowledge bases visible to the authenticated user. |
| `get_document` | Read a single authorized, active, published document and its current version. |
| `query_analytics` | Deterministic permission-scoped counts (`by_status`, `by_product`, `by_authority`). |

Discovery endpoints: `GET /.well-known/mcp/server-card.json` and `GET /.well-known/oauth-protected-resource`.
Interactive OpenAPI portal: https://guyue55.github.io/ai-knowledge-platform/openapi.json

## 4. Universal Push Ingestion API (M2M)

Authenticate with `X-Ingest-Tenant` and `X-Ingest-Key` (issued as hashed credentials in the Web Governance UI).

- **Upsert document**: `POST /api/v1/ingest` (idempotent by `(tenant_id, source_system, external_id)`; normal updates preserve existing `folder_id` and reject cross-project overwrites with `403`).
- **Explicit ACL / container move**: `PUT /api/v1/ingest/{source_system}/{external_id}/acl` (requires `update_acl` action; reconciles OpenFGA against live PG state and returns `409` on concurrent superseding moves).
- **Delete document**: `DELETE /api/v1/ingest/{source_system}/{external_id}` (persists a tombstone in `public.ingest_tombstones` to block late stale upserts).

Full contract: `specs/universal-ingestion-api/requirements.md`.

## 5. Backup & Restore Drill

```bash
bash scripts/backup-and-restore-drill.sh
```

Dumps `app_db`, `openfga_db`, and `keycloak_db`, uploads and SHA256-verifies round-trip in RustFS, restores each into isolated `RUN_ID`-scoped temporary databases with `psql -v ON_ERROR_STOP=1`, checks table and key row counts, and cleans up temporary artifacts.

## 6. Key References & Known Boundaries

- Repository engineering & license rules (`MIT`/`Apache-2.0`/`BSD`/`PostgreSQL` core only): `AGENTS.md`
- Release process (SemVer, 17-target sync check, native `linux/amd64` + `linux/arm64` images): `docs/releasing.md`
- Explicitly deferred items & pre-pilot checklist: `docs/plans/deferred-heavy-items.md`
