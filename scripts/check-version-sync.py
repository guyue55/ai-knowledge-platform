#!/usr/bin/env python3
"""校验仓库内所有版本声明、锁文件本地包、文档门户与发版日志保持一致。"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
import tomllib

ROOT = pathlib.Path(__file__).resolve().parent.parent
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")

UV_LOCK_LOCAL_PACKAGES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("services/api/uv.lock", ("api-orchestrator", "shared-py")),
    ("services/ingestion/uv.lock", ("ingestion-worker", "shared-py")),
)

SITE_VERSION_PATTERNS: tuple[tuple[str, str], ...] = (
    ("badge", r"Release v([0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?)"),
    (
        "release-link",
        r"/releases/tag/v([0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?)",
    ),
    (
        "ghcr-api",
        r"ghcr\.io/guyue55/ai-knowledge-platform/api:([0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?)",
    ),
    (
        "ghcr-web",
        r"ghcr\.io/guyue55/ai-knowledge-platform/web:([0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?)",
    ),
)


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
        raise SystemExit(f'未在 {main_rel} 中找到 FastAPI(..., version="...") 声明')
    versions[main_rel] = match.group(1)

    for lock_rel, pkg_names in UV_LOCK_LOCAL_PACKAGES:
        lock_data = tomllib.loads((ROOT / lock_rel).read_text(encoding="utf-8"))
        by_name = {pkg["name"]: str(pkg["version"]) for pkg in lock_data.get("package", [])}
        for name in pkg_names:
            if name not in by_name:
                raise SystemExit(f"未在 {lock_rel} 中找到本地包 {name}")
            versions[f"{lock_rel}:{name}"] = by_name[name]

    site_rel = "site/index.html"
    site_text = (ROOT / site_rel).read_text(encoding="utf-8")
    for label, pattern in SITE_VERSION_PATTERNS:
        matches = set(re.findall(pattern, site_text))
        if len(matches) != 1:
            raise SystemExit(
                f"{site_rel} 的 {label} 版本匹配异常（预期恰好 1 个值，实际: {sorted(matches)}）"
            )
        versions[f"{site_rel}:{label}"] = next(iter(matches))

    skill_rel = "skills/ai-knowledge-platform/SKILL.md"
    skill_text = (ROOT / skill_rel).read_text(encoding="utf-8")
    for label, pattern in (
        ("metadata-version", r'^\s*version:\s*"([^"]+)"'),
        ("app-version-env", r"APP_VERSION=([0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?)"),
    ):
        matches = set(re.findall(pattern, skill_text, re.MULTILINE))
        if len(matches) != 1:
            raise SystemExit(
                f"{skill_rel} 的 {label} 版本匹配异常（预期恰好 1 个值，实际: {sorted(matches)}）"
            )
        versions[f"{skill_rel}:{label}"] = next(iter(matches))

    query_skill_rel = "skills/ai-kb-query/SKILL.md"
    query_skill_text = (ROOT / query_skill_rel).read_text(encoding="utf-8")
    q_matches = set(re.findall(r'^\s*version:\s*"([^"]+)"', query_skill_text, re.MULTILINE))
    if len(q_matches) != 1:
        raise SystemExit(
            f"{query_skill_rel} 的 metadata-version 版本匹配异常（预期恰好 1 个值，实际: {sorted(q_matches)}）"
        )
    versions[f"{query_skill_rel}:metadata-version"] = next(iter(q_matches))

    server_json_rel = "server.json"
    server_data = json.loads((ROOT / server_json_rel).read_text(encoding="utf-8"))
    versions[server_json_rel] = str(server_data["version"])

    return versions


def check_changelog_section(version: str) -> None:
    changelog_path = ROOT / "CHANGELOG.md"
    text = changelog_path.read_text(encoding="utf-8")
    pattern = re.compile(
        rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## \[|\Z)",
        re.DOTALL | re.MULTILINE,
    )
    match = pattern.search(text)
    if not match or not match.group(1).strip():
        raise SystemExit(f"CHANGELOG.md 缺少非空的 [{version}] 章节")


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
        check_changelog_section(expected)

    print(f"VERSION_SYNC_OK: {current} ({len(versions)} targets)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
