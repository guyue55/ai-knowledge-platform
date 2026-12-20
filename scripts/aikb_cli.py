#!/usr/bin/env python3
"""Minimal zero-dependency CLI for AI Knowledge Platform (machine-readable JSON output).

Environment variables:
  AIKB_BASE_URL   Base URL of the running API (default: http://127.0.0.1:8000)
  AIKB_TOKEN      OIDC Bearer JWT for `projects` and `search`
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any


def _request(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    body: dict[str, Any] | None = None,
    timeout: float = 30.0,
) -> tuple[int, Any]:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req_headers = {"Accept": "application/json", **(headers or {})}
    if data is not None:
        req_headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            payload: Any = json.loads(raw)
        except ValueError:
            payload = {"error": raw}
        return exc.code, payload


def _emit(code: int, payload: Any) -> int:
    print(json.dumps({"http_status": code, "data": payload}, ensure_ascii=False, indent=2))
    return 0 if 200 <= code < 300 else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AI Knowledge Platform minimal CLI (--json)")
    parser.add_argument(
        "--base-url",
        default=os.environ.get("AIKB_BASE_URL", "http://127.0.0.1:8000"),
        help="API base URL (env: AIKB_BASE_URL)",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("ready", help="Check /api/v1/ready dependency readiness")
    sub.add_parser("projects", help="List visible knowledge bases (requires AIKB_TOKEN)")

    p_search = sub.add_parser("search", help="Run grounded QA search (requires AIKB_TOKEN)")
    p_search.add_argument("question", help="Question text")
    p_search.add_argument("--top-k", type=int, default=5, help="Top K citations (1-20)")
    p_search.add_argument("--project-id", default=None, help="Optional project filter")

    args = parser.parse_args(argv)
    base = args.base_url.rstrip("/")

    if args.cmd == "ready":
        code, payload = _request("GET", f"{base}/api/v1/ready", timeout=10.0)
        return _emit(code, payload)

    token = os.environ.get("AIKB_TOKEN", "").strip()
    if not token:
        return _emit(401, {"error": "AIKB_TOKEN environment variable is required"})

    auth_headers = {"Authorization": f"Bearer {token}"}
    if args.cmd == "projects":
        code, payload = _request("GET", f"{base}/api/v1/workspace/projects", headers=auth_headers)
        return _emit(code, payload)

    if args.cmd == "search":
        body: dict[str, Any] = {"question": args.question, "top_k": args.top_k}
        if args.project_id:
            body["project_id"] = args.project_id
        code, payload = _request(
            "POST", f"{base}/api/v1/qa/query", headers=auth_headers, body=body, timeout=60.0
        )
        return _emit(code, payload)

    return _emit(400, {"error": f"Unknown command: {args.cmd}"})


if __name__ == "__main__":
    sys.exit(main())
