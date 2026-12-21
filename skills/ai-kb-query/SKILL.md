---
name: ai-kb-query
description: Query an AI Knowledge Platform instance using its read-only MCP tools (search_knowledge, list_projects, get_document, query_analytics) with strict citation grounding and refusal when evidence is insufficient. Use when an end user asks to look up internal SOPs, tickets, docs, or knowledge metrics from a running instance.
license: Apache-2.0
metadata:
  repository: https://github.com/guyue55/ai-knowledge-platform
  version: "0.1.14"
---

# AI Knowledge Platform — Query Skill (`ai-kb-query`)

Read-only skill for querying an existing AI Knowledge Platform instance via MCP (`POST /mcp`, Streamable HTTP JSON-RPC 2.0) or the minimal `scripts/aikb_cli.py --json` client.

> **Grounding Rule**: Only state conclusions supported by returned citations. If no authorized evidence is returned or the response indicates `refused: true`, report clearly that insufficient authorized evidence was found—never fabricate answers.

## Prerequisites

- Running instance URL (`AIKB_BASE_URL`, e.g. `https://kb.your-company.com`)
- Valid user OIDC Bearer token (`AIKB_TOKEN`), never hardcoded or committed

## MCP Tools (Read-Only, Server-Pinned Identity)

Do **not** pass `tenant_id` or `user_id`; the server pins identity from the Bearer token and rejects undeclared fields (`extra="forbid"`).

1. **`list_projects`** — Discover knowledge bases visible to the current user before scoping searches.
2. **`search_knowledge`** — Hybrid `pgvector` + `pg_bigm` search with `question` (required), `top_k` (`1`–`10`, default `5`), and optional `project_id`.
3. **`get_document`** — Read the full body and current version of a single authorized, active, published `document_id`.
4. **`query_analytics`** — Deterministic counts by `metric` (`by_status`, `by_product`, `by_authority`) and optional `project_id`.

## Workflow

1. Optionally call `list_projects` when the user names a specific knowledge base.
2. Call `search_knowledge` with the user's question (keep keywords concise).
3. Cite exact `document_id`, `document_version`, and `chunk_id` in your answer.
4. Call `get_document` when a preview snippet is truncated and full context is required.
5. Never expose credentials or raw tokens in output.
