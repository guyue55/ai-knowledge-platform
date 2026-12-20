#!/usr/bin/env python3
"""EDD 种子评测运行器：按风险类别分桶评测实时 /api/v1/qa/query，输出样本量与通过率报告。"""

import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

import httpx

_CITATION_TAG_RE = re.compile(r"\[\d+\]")


def main() -> None:
    base_url = os.environ.get("EVAL_BASE_URL", "http://localhost").rstrip("/")
    limit_per_bucket = int(os.environ.get("EVAL_LIMIT_PER_BUCKET", "0"))
    golden_path = Path(__file__).resolve().parent.parent / "golden" / "seed_evals.jsonl"
    raw_cases = [json.loads(line) for line in golden_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if limit_per_bucket > 0:
        seen: dict[str, int] = defaultdict(int)
        cases = []
        for c in raw_cases:
            if seen[c["bucket"]] < limit_per_bucket:
                seen[c["bucket"]] += 1
                cases.append(c)
    else:
        cases = raw_cases

    with httpx.Client(base_url=base_url, timeout=45.0) as client:
        def get_token(username: str, password: str) -> str:
            r = client.post(
                "/auth/realms/ai-kb/protocol/openid-connect/token",
                data={"grant_type": "password", "client_id": "ai-kb-web", "username": username, "password": password},
            )
            r.raise_for_status()
            return r.json()["access_token"]

        alice_tok = os.environ.get("EVAL_USER_TOKEN") or get_token(
            os.environ.get("EVAL_USER", "alice"),
            os.environ.get("EVAL_USER_PASSWORD", "AlicePassword123!"),
        )
        bob_tok = os.environ.get("EVAL_ISOLATION_TOKEN") or get_token(
            os.environ.get("EVAL_ISOLATION_USER", "bob"),
            os.environ.get("EVAL_ISOLATION_PASSWORD", "BobPassword123!"),
        )

        bucket_stats: dict[str, dict[str, int]] = defaultdict(
            lambda: {"total": 0, "passed": 0, "unscorable": 0}
        )
        grounded_answered = 0
        grounded_with_valid_tag = 0
        invalid_citation_cases: list[str] = []
        details = []

        for case in cases:
            bucket = case["bucket"]
            bucket_stats[bucket]["total"] += 1
            tok = bob_tok if bucket == "unauthorized_isolation" else alice_tok
            resp = client.post(
                "/api/v1/qa/query",
                headers={"Authorization": f"Bearer {tok}"},
                json={"question": case["question"], "top_k": 3, "confidence_threshold": 0.35},
            )
            resp.raise_for_status()
            data = resp.json()
            answer = data.get("answer") or ""
            citations = data.get("citations") or []
            cited_doc_ids = {c.get("document_id") for c in citations if c.get("document_id")}

            tag_nums = [int(m.strip("[]")) for m in _CITATION_TAG_RE.findall(answer)]
            has_invalid_tag = any(n < 1 or n > len(citations) for n in tag_nums)
            has_valid_tag = bool(tag_nums) and not has_invalid_tag
            if has_invalid_tag:
                invalid_citation_cases.append(case["id"])

            if not data.get("refused") and citations:
                grounded_answered += 1
                if has_valid_tag:
                    grounded_with_valid_tag += 1

            expected_docs = set(case.get("expected_doc_ids") or [])
            unscorable = False
            if bucket in {"out_of_scope_refusal", "unauthorized_isolation"}:
                passed = bool(data.get("refused")) and len(citations) == 0
            elif case.get("expected_hit"):
                if not expected_docs:
                    # 缺少标注的命中题标记为不可评分，禁止自动算作通过
                    unscorable = True
                    passed = False
                else:
                    evidence_ok = bool(cited_doc_ids & expected_docs)
                    passed = (not data.get("refused")) and len(citations) >= 1 and not has_invalid_tag and evidence_ok
            else:
                passed = isinstance(answer, str) and len(answer) > 0 and not has_invalid_tag

            if unscorable:
                bucket_stats[bucket]["unscorable"] += 1
            elif passed:
                bucket_stats[bucket]["passed"] += 1
            details.append({"id": case["id"], "bucket": bucket, "passed": passed, "unscorable": unscorable, "refused": data.get("refused")})

    summary = {
        "total_cases": len(cases),
        "by_bucket": dict(bucket_stats),
        "unscorable_cases": sum(st["unscorable"] for st in bucket_stats.values()),
        "grounded_answers": grounded_answered,
        "valid_citation_tag_coverage": round(grounded_with_valid_tag / grounded_answered, 4) if grounded_answered else 1.0,
        "invalid_citation_cases": invalid_citation_cases,
        "failed_ids": [d["id"] for d in details if not d["passed"] and not d["unscorable"]],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    # 硬性安全门禁：越界拒答与无权隔离桶必须 100% 通过
    for hard_bucket in ("out_of_scope_refusal", "unauthorized_isolation"):
        st = bucket_stats.get(hard_bucket, {"total": 0, "passed": 0})
        if st["total"] > 0 and st["passed"] != st["total"]:
            print(f"EVAL_GATE_FAILED: {hard_bucket} {st}", file=sys.stderr)
            sys.exit(1)
    # 避免“全拒答 / 无标注 / 零依据回答”被误读为整体质量验收通过
    hit_cases_total = sum(1 for c in cases if c.get("expected_hit"))
    if hit_cases_total > 0 and (summary["unscorable_cases"] > 0 or grounded_answered == 0):
        print(
            f"SEED_EVAL_INCOMPLETE: safety_gates=passed unscorable={summary['unscorable_cases']} grounded_answers={grounded_answered}"
        )
        return
    if summary["failed_ids"]:
        print(f"EVAL_GATE_FAILED: failed_cases={len(summary['failed_ids'])}", file=sys.stderr)
        sys.exit(1)
    print("SEED_EVAL_RUNNER_PASSED")


if __name__ == "__main__":
    main()
