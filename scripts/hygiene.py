#!/usr/bin/env python3
"""Deterministic, 0-token hygiene CLI for Claude-proof reproducibility.

Subcommands:
  preflight [--repo PATH]         Git status, real runtime check (flags System32/WindowsApps stubs), broken markdown links
  quarantine --dest DIR [--dry-run] FILE...
                                  Move files with pre/post SHA-256, real size_bytes, ISO-8601 mtime, and manifest.json
  vault-audit --root PATH         Read-only vault summary (files, MB, latest mtime, dbt presence) and loose data files
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

LINK_RE = re.compile(r"\]\(([^)#\s]+)(?:#[^)\s]*)?\)")
DATA_EXTS = {".csv", ".json", ".jsonl", ".sqlite", ".sqlite3", ".db", ".parquet"}
STUB_MARKERS = ("windowsapps", "system32\\python", "system32/python")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def is_stub_binary(path_str: str | None) -> bool:
    if not path_str:
        return False
    low = path_str.lower()
    return any(m in low for m in STUB_MARKERS)


def find_broken_links(repo: Path) -> list[str]:
    broken: list[str] = []
    for doc_name in ("AGENTS.md", "COMMANDS.md", "README.md", "MISSION.md"):
        doc = repo / doc_name
        if not doc.is_file():
            continue
        text = doc.read_text(encoding="utf-8")
        for target in LINK_RE.findall(text):
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            if not (doc.parent / target).exists():
                broken.append(f"{doc_name} -> {target}")
    return broken


def cmd_preflight(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    if not repo.is_dir():
        print(f"ERROR: repo directory not found: {repo}", file=sys.stderr)
        return 2

    issues: list[str] = []
    git_branch = subprocess.run(
        ["git", "-C", str(repo), "branch", "--show-current"],
        capture_output=True, text=True, check=False,
    )
    branch = git_branch.stdout.strip() if git_branch.returncode == 0 else "UNKNOWN"
    git_status = subprocess.run(
        ["git", "-C", str(repo), "status", "-sb"],
        capture_output=True, text=True, check=False,
    )
    status_lines = [ln for ln in git_status.stdout.splitlines() if ln.strip()]
    dirty = [ln for ln in status_lines[1:] if ln.strip()]

    python_which = shutil.which("python")
    uv_which = shutil.which("uv")
    dbt_which = shutil.which("dbt")
    py_stub = is_stub_binary(python_which)

    if branch != "main":
        issues.append(f"branch={branch} (expected main)")
    if py_stub:
        issues.append(f"python on PATH is a Windows stub ({python_which}); use 'uv run --no-project --python 3.12' or 'py -3'")
    if not uv_which:
        issues.append("uv not found on PATH; install uv or run mise install")

    broken_links = find_broken_links(repo)
    if broken_links:
        issues.append(f"broken markdown links: {broken_links}")

    report = {
        "repo": str(repo),
        "branch": branch,
        "dirty_files": dirty,
        "runtime": {
            "python_on_path": python_which,
            "python_is_stub": py_stub,
            "uv": uv_which,
            "dbt": dbt_which,
        },
        "broken_links": broken_links,
        "issues": issues,
        "next_action": "mise run check" if not issues else "Fix listed issues before committing",
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if issues else 0


def cmd_quarantine(args: argparse.Namespace) -> int:
    dest = Path(args.dest).resolve()
    entries: list[dict[str, object]] = []
    for raw in args.files:
        src = Path(raw).resolve()
        if not src.is_file():
            print(f"ERROR: source file not found: {src}", file=sys.stderr)
            return 2
        st = src.stat()
        size_bytes = st.st_size
        mtime_iso = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat()
        digest_before = sha256_file(src)
        target = dest / src.name
        entry: dict[str, object] = {
            "source": str(src),
            "target": str(target),
            "size_bytes": size_bytes,
            "mtime": mtime_iso,
            "sha256_before": digest_before,
            "dry_run": bool(args.dry_run),
        }
        if not args.dry_run:
            dest.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(target))
            digest_after = sha256_file(target)
            if digest_after != digest_before:
                print(
                    f"ERROR: SHA-256 mismatch after move for {target}: {digest_before} != {digest_after}",
                    file=sys.stderr,
                )
                return 2
            entry["sha256_after"] = digest_after
            entry["verified"] = True
        entries.append(entry)

    manifest = {
        "created_at": datetime.now(tz=timezone.utc).isoformat(),
        "dry_run": bool(args.dry_run),
        "count": len(entries),
        "entries": entries,
    }
    if not args.dry_run:
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


def cmd_vault_audit(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"ERROR: root directory not found: {root}", file=sys.stderr)
        return 2

    vaults: list[dict[str, object]] = []
    loose_data: list[str] = []
    for child in sorted(root.iterdir()):
        if child.is_file() and child.suffix.lower() in DATA_EXTS:
            loose_data.append(child.name)
            continue
        if not child.is_dir():
            continue
        file_count = 0
        total_bytes = 0
        latest_mtime = 0.0
        for dirpath, dirnames, filenames in os.walk(child):
            dirnames[:] = [d for d in dirnames if d not in (".git", "node_modules", "target", ".venv")]
            for name in filenames:
                p = Path(dirpath) / name
                st = p.stat()
                file_count += 1
                total_bytes += st.st_size
                if st.st_mtime > latest_mtime:
                    latest_mtime = st.st_mtime
        has_dbt = (child / "dbt" / "dbt_project.yml").is_file() or (child / "dbt_project.yml").is_file()
        vaults.append({
            "name": child.name,
            "files": file_count,
            "mb": round(total_bytes / (1024 * 1024), 2),
            "latest_mtime": datetime.fromtimestamp(latest_mtime, tz=timezone.utc).isoformat() if latest_mtime else None,
            "has_dbt": has_dbt,
        })

    print(json.dumps({"root": str(root), "vaults": vaults, "loose_data_files": loose_data}, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="0-token hygiene and reproducibility CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_pre = sub.add_parser("preflight", help="Check git state, real runtime, and broken markdown links")
    p_pre.add_argument("--repo", default=".", help="Repository path")
    p_pre.set_defaults(func=cmd_preflight)

    p_q = sub.add_parser("quarantine", help="Safely move files with pre/post SHA-256 and manifest.json")
    p_q.add_argument("--dest", required=True, help="Quarantine directory")
    p_q.add_argument("--dry-run", action="store_true", help="Print plan without moving files")
    p_q.add_argument("files", nargs="+", help="Files to quarantine")
    p_q.set_defaults(func=cmd_quarantine)

    p_v = sub.add_parser("vault-audit", help="Read-only vault inventory and loose data check")
    p_v.add_argument("--root", required=True, help="Root directory to scan")
    p_v.set_defaults(func=cmd_vault_audit)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
