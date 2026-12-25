#!/usr/bin/env python3
"""Deterministic, 0-token hygiene CLI for Claude-proof reproducibility.

Subcommands:
  preflight [--repo PATH] [--owner-targets PATH] [--fail-on-dirty-upstream PATH]
                                  Git status, real runtime + Orca CLI check, .agents/skills copy check, broken links
  quarantine --dest DIR [--dry-run] [--git-bundle] [--ledger PATH] TARGET...
                                  Repos whose HEAD is not in origin/main are refused (exit 2)
                                  Move files/repos with pre/post SHA-256, optional git bundle+patch, manifest.json & LEDGER.md
  vault-audit --root PATH [--top N] [--min-mb M]
                                  Fast os.scandir read-only vault/dir inventory (skips symlinks/junctions) and .duckdb check
  dbt-build [--project-dir DIR] [--profiles-dir DIR] [--target-db PATH]
                                  Atomic DuckDB dbt build via temp DB + os.replace on exit 0
                                  Refused (exit 2) outside a linked worktree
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
import stat
import subprocess
import sys

LINK_RE = re.compile(r"\]\(([^)#\s]+)(?:#[^)\s]*)?\)")
DATA_EXTS = {".csv", ".json", ".jsonl", ".sqlite", ".sqlite3", ".db", ".parquet"}
STUB_MARKERS = ("windowsapps", "system32\\python", "system32/python")
SKIP_DIRS = {".git", "node_modules", "target", ".venv"}
REPARSE_POINT_ATTR = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
DBT_DUCKDB_REQUIREMENT = "dbt-duckdb==1.12.0"


def is_link_or_junction(path: Path) -> bool:
    if os.path.islink(path):
        return True
    st = os.lstat(path)
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & REPARSE_POINT_ATTR)


def is_orca_gui_exe(path: Path) -> bool:
    if path.name.lower() != "orca.exe":
        return False
    parts = [p.lower() for p in path.parts]
    if "bin" in parts and "resources" in parts:
        return False
    return not (path.parent / "orca.cmd").is_file()


def resolve_orca_cli(env: dict[str, str] | None = None) -> tuple[str | None, list[str]]:
    environ = os.environ if env is None else env
    explicit = environ.get("ORCA_CLI_COMMAND", "").strip()
    if explicit:
        p = Path(explicit)
        if not p.is_file():
            return None, [f"ORCA_CLI_COMMAND not found: {explicit}"]
        if is_orca_gui_exe(p):
            return None, [f"ORCA_CLI_COMMAND points to desktop GUI Orca.exe (not CLI): {explicit}"]
        return str(p), []

    path_env = environ.get("PATH", "")
    for raw_dir in path_env.split(os.pathsep):
        if not raw_dir:
            continue
        d = Path(raw_dir)
        exe = d / "orca.exe"
        cmd = d / "orca.cmd"
        if exe.is_file() and cmd.is_file():
            return str(exe), []
        if exe.is_file() and is_orca_gui_exe(exe):
            return None, [f"PATH matched desktop GUI Orca.exe (not CLI): {exe}; set ORCA_CLI_COMMAND to resources\\bin\\orca.exe"]

    which_orca = shutil.which("orca", path=path_env) if path_env else None
    if which_orca:
        wp = Path(which_orca)
        if is_orca_gui_exe(wp):
            return None, [f"PATH matched desktop GUI Orca.exe (not CLI): {which_orca}; set ORCA_CLI_COMMAND to resources\\bin\\orca.exe"]
        return str(wp), []

    local_appdata = environ.get("LOCALAPPDATA", "")
    if local_appdata:
        candidate = Path(local_appdata) / "Programs" / "orca" / "resources" / "bin" / "orca.exe"
        if candidate.is_file():
            return str(candidate), []

    return None, ["orca CLI not found (set ORCA_CLI_COMMAND or install Orca CLI)"]


def find_skill_copies(repo: Path) -> list[str]:
    skills_dir = repo / ".agents" / "skills"
    if not skills_dir.is_dir():
        return []
    copies: list[str] = []
    with os.scandir(skills_dir) as it:
        for entry in sorted(it, key=lambda e: e.name):
            p = Path(entry.path)
            if p.is_dir() and not is_link_or_junction(p):
                copies.append(str(p))
    return copies


def load_owner_targets(path: Path) -> set[Path]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, dict):
        items = raw["repos"]
    elif isinstance(raw, list):
        items = raw
    else:
        raise ValueError(f"owner-targets must be a JSON list or object with 'repos': {path}")
    return {Path(item).resolve() for item in items}


def append_ledger_rows(ledger_path: Path, rows: list[tuple[str, str, str, str, str]]) -> None:
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    header = "| 対象 | サイズ | 退避先 | SHA-256 | 根拠 |\n| --- | --- | --- | --- | --- |\n"
    exists = ledger_path.is_file() and ledger_path.stat().st_size > 0
    with ledger_path.open("a", encoding="utf-8") as fh:
        if not exists:
            fh.write(header)
        for target, size, dest, sha, reason in rows:
            fh.write(f"| {target} | {size} | {dest} | {sha} | {reason} |\n")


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

    if args.owner_targets:
        owner_path = Path(args.owner_targets).resolve()
        if not owner_path.is_file():
            print(f"ERROR: owner-targets file not found: {owner_path}", file=sys.stderr)
            return 2
        owned = load_owner_targets(owner_path)
        if repo not in owned:
            print(json.dumps({
                "repo": str(repo),
                "skipped": True,
                "reason": "not in owner-targets",
                "issues": [],
            }, ensure_ascii=False, indent=2))
            return 0

    issues: list[str] = []
    if args.fail_on_dirty_upstream:
        up = Path(args.fail_on_dirty_upstream).resolve()
        if not up.is_dir():
            print(f"ERROR: upstream directory not found: {up}", file=sys.stderr)
            return 2
        up_st = subprocess.run(
            ["git", "-C", str(up), "status", "--porcelain"],
            capture_output=True, text=True, check=False,
        )
        if up_st.returncode != 0:
            issues.append(f"upstream git status failed (rc={up_st.returncode}): {up}")
        elif up_st.stdout.strip():
            issues.append(f"dirty upstream: {up}")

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
    orca_cli, orca_issues = resolve_orca_cli()

    if branch != "main":
        issues.append(f"branch={branch} (expected main)")
    if py_stub:
        issues.append(f"python on PATH is a Windows stub ({python_which}); use 'uv run --no-project --python 3.12' or 'py -3'")
    if not uv_which:
        issues.append("uv not found on PATH; install uv or run mise install")
    issues.extend(orca_issues)

    skill_copies = find_skill_copies(repo)
    if skill_copies:
        issues.append(f".agents/skills contains non-symlink/non-junction copies: {skill_copies}")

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
            "orca_cli": orca_cli,
        },
        "skill_copy_violations": skill_copies,
        "broken_links": broken_links,
        "issues": issues,
        "next_action": "mise run check" if not issues else "Fix listed issues before committing",
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if issues else 0


def cmd_quarantine(args: argparse.Namespace) -> int:
    dest = Path(args.dest).resolve()
    entries: list[dict[str, object]] = []
    ledger_rows: list[tuple[str, str, str, str, str]] = []
    # Check every repo before the first move so a refusal never leaves a partial quarantine.
    for raw in args.files:
        src = Path(raw).resolve()
        if not (src.is_dir() and (src / ".git").exists()):
            continue
        merged = subprocess.run(
            ["git", "-C", str(src), "merge-base", "--is-ancestor", "HEAD", "origin/main"],
            capture_output=True, text=True, check=False,
        )
        if merged.returncode != 0:
            reason = (
                "HEAD is not contained in origin/main"
                if merged.returncode == 1
                else f"cannot verify against origin/main (rc={merged.returncode}): {merged.stderr.strip()}"
            )
            print(f"ERROR: refusing to quarantine {src}: {reason}; nothing was moved", file=sys.stderr)
            return 2
    for raw in args.files:
        src = Path(raw).resolve()
        is_git_repo = src.is_dir() and (src / ".git").exists()
        if args.git_bundle and is_git_repo:
            bundle_path = dest / f"{src.name}.bundle"
            patch_path = dest / f"{src.name}.patch"
            entry = {
                "source": str(src),
                "target": str(dest / src.name),
                "git_bundle": str(bundle_path),
                "dry_run": bool(args.dry_run),
            }
            if not args.dry_run:
                dest.mkdir(parents=True, exist_ok=True)
                rc_b = subprocess.run(
                    ["git", "-C", str(src), "bundle", "create", str(bundle_path), "--all"],
                    capture_output=True, text=True, check=False,
                )
                if rc_b.returncode != 0:
                    print(f"ERROR: git bundle create failed for {src}: {rc_b.stderr}", file=sys.stderr)
                    return 2
                rc_v = subprocess.run(
                    ["git", "-C", str(src), "bundle", "verify", str(bundle_path)],
                    capture_output=True, text=True, check=False,
                )
                if rc_v.returncode != 0:
                    print(f"ERROR: git bundle verify failed for {bundle_path}: {rc_v.stderr}", file=sys.stderr)
                    return 2
                st_out = subprocess.run(
                    ["git", "-C", str(src), "status", "--porcelain"],
                    capture_output=True, text=True, check=False,
                )
                if st_out.stdout.strip():
                    diff_out = subprocess.run(
                        ["git", "-C", str(src), "diff", "HEAD"],
                        capture_output=True, text=True, check=False,
                    )
                    if diff_out.stdout:
                        patch_path.write_text(diff_out.stdout, encoding="utf-8")
                        entry["patch"] = str(patch_path)
                        entry["patch_sha256"] = sha256_file(patch_path)
                b_size = bundle_path.stat().st_size
                b_sha = sha256_file(bundle_path)
                entry["size_bytes"] = b_size
                entry["bundle_sha256"] = b_sha
                entry["verified"] = True
                shutil.move(str(src), str(dest / src.name))
                ledger_rows.append((
                    src.name,
                    f"{b_size} B",
                    str(bundle_path),
                    b_sha,
                    "git bundle + verify" + (" + patch" if "patch" in entry else ""),
                ))
            entries.append(entry)
            continue

        if not src.is_file():
            print(f"ERROR: source file not found: {src}", file=sys.stderr)
            return 2
        st = src.stat()
        size_bytes = st.st_size
        mtime_iso = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat()
        digest_before = sha256_file(src)
        target = dest / src.name
        entry = {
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
            ledger_rows.append((src.name, f"{size_bytes} B", str(target), digest_after, "quarantine move"))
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
        if args.ledger and ledger_rows:
            append_ledger_rows(Path(args.ledger).resolve(), ledger_rows)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


def _scan_dir_stats(directory: Path, duckdb_files: list[dict[str, object]]) -> tuple[int, int, float]:
    file_count = 0
    total_bytes = 0
    latest_mtime = 0.0
    stack = [directory]
    while stack:
        cur = stack.pop()
        with os.scandir(cur) as it:
            for entry in it:
                p = Path(entry.path)
                if entry.is_symlink() or is_link_or_junction(p):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if entry.name not in SKIP_DIRS:
                        stack.append(p)
                elif entry.is_file(follow_symlinks=False):
                    st = entry.stat(follow_symlinks=False)
                    file_count += 1
                    total_bytes += st.st_size
                    if st.st_mtime > latest_mtime:
                        latest_mtime = st.st_mtime
                    if entry.name.lower().endswith(".duckdb"):
                        duckdb_files.append({
                            "path": str(p),
                            "mb": round(st.st_size / (1024 * 1024), 2),
                        })
    return file_count, total_bytes, latest_mtime


def cmd_vault_audit(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"ERROR: root directory not found: {root}", file=sys.stderr)
        return 2

    vaults: list[dict[str, object]] = []
    loose_data: list[str] = []
    duckdb_files: list[dict[str, object]] = []
    for child in sorted(root.iterdir()):
        if child.is_file() and not is_link_or_junction(child):
            if child.suffix.lower() in DATA_EXTS:
                loose_data.append(child.name)
            if child.name.lower().endswith(".duckdb"):
                duckdb_files.append({
                    "path": str(child),
                    "mb": round(child.stat().st_size / (1024 * 1024), 2),
                })
            continue
        if not child.is_dir() or is_link_or_junction(child):
            continue
        file_count, total_bytes, latest_mtime = _scan_dir_stats(child, duckdb_files)
        mb = round(total_bytes / (1024 * 1024), 2)
        if args.min_mb is not None and mb < args.min_mb:
            continue
        has_dbt = (child / "dbt" / "dbt_project.yml").is_file() or (child / "dbt_project.yml").is_file()
        vaults.append({
            "name": child.name,
            "files": file_count,
            "mb": mb,
            "latest_mtime": datetime.fromtimestamp(latest_mtime, tz=timezone.utc).isoformat() if latest_mtime else None,
            "has_dbt": has_dbt,
        })

    if args.top is not None:
        vaults = sorted(vaults, key=lambda v: float(v["mb"]), reverse=True)[: args.top]

    print(json.dumps({
        "root": str(root),
        "vaults": vaults,
        "loose_data_files": loose_data,
        "duckdb_files": duckdb_files,
    }, ensure_ascii=False, indent=2))
    return 0


def dbt_build_refusal(project_dir: Path) -> str | None:
    """Return why dbt must not run for this project directory, or None inside a linked worktree."""
    res = subprocess.run(
        ["git", "-C", str(project_dir), "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir"],
        capture_output=True, text=True, encoding="utf-8", check=False,
    )
    if res.returncode != 0:
        return f"cannot tell whether {project_dir} is in a linked worktree (git rev-parse rc={res.returncode}): {res.stderr.strip()}"
    git_dir, common_dir = res.stdout.splitlines()
    if Path(git_dir).resolve() != Path(common_dir).resolve():
        return None
    return (
        f"{project_dir} is in the main checkout, not a linked worktree. "
        "A build writes target/, logs/ and the DuckDB file into the checkout, and the main checkout is shared. "
        "Run it in a worktree: git fetch origin; git worktree add --detach <DIR> origin/main; "
        "cd <DIR>; mise trust; mise run dbt-build"
    )


def cmd_dbt_build(args: argparse.Namespace) -> int:
    project_dir = Path(args.project_dir).resolve()
    profiles_dir = Path(args.profiles_dir).resolve()
    target_db = Path(args.target_db).resolve()
    refusal = dbt_build_refusal(project_dir)
    if refusal is not None:
        print(f"ERROR: dbt-build refused: {refusal}", file=sys.stderr)
        return 2
    target_db.parent.mkdir(parents=True, exist_ok=True)
    tmp_db = target_db.parent / f".{target_db.stem}.tmp.duckdb"
    if tmp_db.exists():
        tmp_db.unlink()
    env = dict(os.environ)
    env["KAFSTYLER_DUCKDB_PATH"] = str(tmp_db)
    cmd = [
        "uv", "run", "--no-project", "--python", "3.12", "--with", DBT_DUCKDB_REQUIREMENT,
        "dbt", "build", "--project-dir", str(project_dir), "--profiles-dir", str(profiles_dir),
    ]
    res = subprocess.run(cmd, env=env, check=False)
    if res.returncode != 0:
        if tmp_db.exists():
            tmp_db.unlink()
        print(f"ERROR: dbt build failed (rc={res.returncode}); previous DB kept untouched: {target_db}", file=sys.stderr)
        return res.returncode
    if not tmp_db.is_file():
        print(f"ERROR: dbt build exited 0 but temp DB missing: {tmp_db}", file=sys.stderr)
        return 2
    os.replace(tmp_db, target_db)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="0-token hygiene and reproducibility CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_pre = sub.add_parser("preflight", help="Check git state, real runtime, Orca CLI, .agents/skills, and broken links")
    p_pre.add_argument("--repo", default=".", help="Repository path")
    p_pre.add_argument("--owner-targets", default=None, help="JSON file listing owned repo paths")
    p_pre.add_argument("--fail-on-dirty-upstream", default=None, help="Fail (exit 1) if upstream repo has uncommitted changes")
    p_pre.set_defaults(func=cmd_preflight)

    p_q = sub.add_parser("quarantine", help="Safely move files/repos with SHA-256, optional git bundle, manifest.json, and LEDGER.md")
    p_q.add_argument("--dest", required=True, help="Quarantine directory")
    p_q.add_argument("--dry-run", action="store_true", help="Print plan without moving files")
    p_q.add_argument("--git-bundle", action="store_true", help="Bundle and verify git repos before moving")
    p_q.add_argument("--ledger", default=None, help="Append standard Markdown rows to LEDGER.md")
    p_q.add_argument("files", nargs="+", help="Files or git repos to quarantine")
    p_q.set_defaults(func=cmd_quarantine)

    p_v = sub.add_parser("vault-audit", help="Fast os.scandir read-only vault/dir inventory and .duckdb check")
    p_v.add_argument("--root", required=True, help="Root directory to scan")
    p_v.add_argument("--top", type=int, default=None, help="Show top N largest directories")
    p_v.add_argument("--min-mb", type=float, default=None, help="Exclude directories smaller than M MB")
    p_v.set_defaults(func=cmd_vault_audit)

    p_d = sub.add_parser("dbt-build", help="Atomic DuckDB dbt build via temp DB + os.replace on exit 0")
    p_d.add_argument("--project-dir", default="dbt", help="dbt project directory")
    p_d.add_argument("--profiles-dir", default="dbt", help="dbt profiles directory")
    p_d.add_argument("--target-db", default="dbt/target/kafstyler.duckdb", help="Target DuckDB path")
    p_d.set_defaults(func=cmd_dbt_build)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
