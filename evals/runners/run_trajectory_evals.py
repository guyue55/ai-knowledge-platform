#!/usr/bin/env python3
"""静态校验黄金评测集（>=100 题，4 风险桶覆盖）与多轮工具轨迹仿真集完整性。"""

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = ROOT / "golden" / "seed_evals.jsonl"
TRAJ = ROOT / "trajectories" / "trajectory_evals.jsonl"


def main() -> None:
    golden_cases = [json.loads(x) for x in GOLDEN.read_text(encoding="utf-8").splitlines() if x.strip()]
    buckets = Counter(c["bucket"] for c in golden_cases)
    required_buckets = {
        "single_hop_fact",
        "multi_hop_synthesis",
        "out_of_scope_refusal",
        "unauthorized_isolation",
    }
    assert len(golden_cases) >= 100, f"Expected >= 100 golden cases, got {len(golden_cases)}"
    for b in required_buckets:
        assert buckets[b] >= 25, f"Bucket {b} has only {buckets[b]} cases (<25)"

    trajs = [json.loads(x) for x in TRAJ.read_text(encoding="utf-8").splitlines() if x.strip()]
    assert len(trajs) >= 10, f"Expected >= 10 trajectory cases, got {len(trajs)}"
    for t in trajs:
        assert t.get("id") and t.get("category"), f"Invalid trajectory: {t}"
        assert isinstance(t.get("turns"), list) and len(t["turns"]) >= 1
        assert isinstance(t.get("expected_constraints"), list) and len(t["expected_constraints"]) >= 1

    print(
        f"EVAL_DATASETS_VERIFIED: golden={len(golden_cases)} buckets={dict(buckets)} trajectories={len(trajs)}"
    )


if __name__ == "__main__":
    try:
        main()
    except AssertionError as exc:
        print(f"EVAL_DATASETS_CHECK_FAILED: {exc}", file=sys.stderr)
        sys.exit(1)
