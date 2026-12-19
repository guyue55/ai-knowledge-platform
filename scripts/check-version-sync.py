#!/usr/bin/env python3
"""校验仓库内所有版本声明文件保持一致，可选对照 Git Tag（如 v0.1.0）。"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
import tomllib

ROOT = pathlib.Path(__file__).resolve().parent.parent
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")


def collect_versions() -> dict[str, str]:
    versions: dict[str, str] = {}

    for rel in (
        "services/api/pyproject.toml",
        "services/ingestion/pyproject.toml",
        "packages/shared-py/pyproject.toml",
    ):
        data = tomllib.loads((ROOT / rel).read_text(encoding="utf-8"))
        versions[rel] = str(data["project"]["version"])

    pkg_rel = "apps/web/package.json"
    pkg_data = json.loads((ROOT / pkg_rel).read_text(encoding="utf-8"))
    versions[pkg_rel] = str(pkg_data["version"])

    main_rel = "services/api/src/api/main.py"
    main_text = (ROOT / main_rel).read_text(encoding="utf-8")
    match = re.search(r'FastAPI\([^)]*version="([^"]+)"', main_text)
    if not match:
        raise SystemExit(f"未在 {main_rel} 中找到 FastAPI(..., version=\"...\") 声明")
    versions[main_rel] = match.group(1)

    return versions


def main() -> int:
    parser = argparse.ArgumentParser(description="检查项目版本号一致性")
    parser.add_argument("--tag", help="待校验的 Git Tag（如 v0.1.0）")
    args = parser.parse_args()

    versions = collect_versions()
    unique = set(versions.values())
    if len(unique) != 1:
        print("VERSION_MISMATCH:", file=sys.stderr)
        for path, ver in versions.items():
            print(f"  {path}: {ver}", file=sys.stderr)
        return 1

    current = next(iter(unique))
    if not SEMVER_RE.match(current):
        print(f"INVALID_SEMVER: {current}", file=sys.stderr)
        return 1

    if args.tag:
        expected = args.tag.removeprefix("v")
        if not args.tag.startswith("v") or not SEMVER_RE.match(expected):
            print(f"INVALID_TAG_FORMAT: {args.tag}（要求 vX.Y.Z）", file=sys.stderr)
            return 1
        if current != expected:
            print(
                f"TAG_VERSION_MISMATCH: tag={args.tag} (expected {expected}), files={current}",
                file=sys.stderr,
            )
            return 1

    print(f"VERSION_SYNC_OK: {current} ({len(versions)} files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
