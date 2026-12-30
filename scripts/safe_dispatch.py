#!/usr/bin/env python3
"""0-token deterministic fail-closed pre-dispatch checks for safe-dispatch (Item 671).

Checks:
  1. Local LLM reserved window (daily 02:00-03:00, 10:00-11:00, 16:00-17:00 JST -> exit 2 / BLOCKED_WINDOW)
  2. Git status (dirty/untracked) and ahead/behind for target --repo / --worktree (WARN, or exit 2 with --strict)
  3. default-models.json integrity and hardcoded model detection for --scan-file
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

JST = dt.timezone(dt.timedelta(hours=9), name="JST")
BLOCKED_HOURS_JST = (2, 10, 16)

EXIT_OK = 0
EXIT_BLOCKED = 2

# Patterns matching common hardcoded provider/model identifiers.
HARDCODED_MODEL_RE = re.compile(
    r"""(?ix)
    \b(
        claude-(?:3|4|opus|sonnet|haiku)[a-z0-9._-]*
      | gpt-(?:3\.5|4|4o|4\.1|5)[a-z0-9._-]*
      | gemini-(?:1\.5|2\.0|2\.5|3)[a-z0-9._-]*
      | deepseek-(?:chat|reasoner|r1|v[23])[a-z0-9._-]*
      | qwen(?:2|2\.5|3)-[a-z0-9._-]*
      | llama-(?:3|3\.[123]|4)-[a-z0-9._-]*
      | o[134]-(?:mini|preview|pro)?[a-z0-9._-]*
      | (?:anthropic|openai|google|openrouter)/[a-z0-9._-]+
    )\b
    """
)


def parse_now(raw: str | None) -> dt.datetime:
    """Parse an optional ISO-8601 timestamp into a timezone-aware JST datetime."""
    if raw is None:
        return dt.datetime.now(tz=JST)
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = dt.datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=JST)
    return parsed.astimezone(JST)


def check_llm_window(now_jst: dt.datetime) -> dict[str, Any]:
    """Return check result for the daily JST local-LLM reserved windows."""
    if now_jst.tzinfo is None:
        raise ValueError("now_jst must be timezone-aware")
    jst_dt = now_jst.astimezone(JST)
    blocked = jst_dt.hour in BLOCKED_HOURS_JST
    window_label = f"{jst_dt.hour:02d}:00-{jst_dt.hour + 1:02d}:00 JST" if blocked else None
    return {
        "check": "llm_window",
        "status": "BLOCKED_WINDOW" if blocked else "OK",
        "now_jst": jst_dt.isoformat(),
        "blocked_windows_jst": ["02:00-03:00", "10:00-11:00", "16:00-17:00"],
        "active_window": window_label,
        "exit_code": EXIT_BLOCKED if blocked else EXIT_OK,
    }


def _parse_porcelain_v2(output: str) -> dict[str, Any]:
    branch = None
    upstream = None
    ahead = None
    behind = None
    dirty = 0
    untracked = 0
    for line in output.splitlines():
        if line.startswith("# branch.head "):
            branch = line[len("# branch.head ") :].strip()
        elif line.startswith("# branch.upstream "):
            upstream = line[len("# branch.upstream ") :].strip()
        elif line.startswith("# branch.ab "):
            parts = line[len("# branch.ab ") :].split()
            for part in parts:
                if part.startswith("+"):
                    ahead = int(part[1:])
                elif part.startswith("-"):
                    behind = int(part[1:])
        elif line.startswith("? "):
            untracked += 1
        elif line and not line.startswith("#"):
            dirty += 1
    return {
        "branch": branch,
        "upstream": upstream,
        "ahead": ahead,
        "behind": behind,
        "dirty_count": dirty,
        "untracked_count": untracked,
    }


def check_git_status(target: str | None, strict: bool = False) -> dict[str, Any]:
    """Check git dirty/untracked and ahead/behind for target repo/worktree."""
    if target is None:
        return {
            "check": "git_status",
            "status": "SKIPPED",
            "exit_code": EXIT_OK,
        }
    target_path = Path(target)
    if not target_path.exists():
        return {
            "check": "git_status",
            "status": "ERROR",
            "target": str(target_path),
            "error": f"path does not exist: {target_path}",
            "exit_code": EXIT_BLOCKED,
        }
    proc = subprocess.run(
        ["git", "-C", str(target_path), "status", "--porcelain=v2", "--branch"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        return {
            "check": "git_status",
            "status": "ERROR",
            "target": str(target_path),
            "error": proc.stderr.strip() or f"git exited {proc.returncode}",
            "exit_code": EXIT_BLOCKED,
        }
    parsed = _parse_porcelain_v2(proc.stdout)
    is_dirty = parsed["dirty_count"] > 0 or parsed["untracked_count"] > 0
    if is_dirty:
        status = "BLOCKED_DIRTY" if strict else "WARN"
        exit_code = EXIT_BLOCKED if strict else EXIT_OK
    else:
        status = "OK"
        exit_code = EXIT_OK
    return {
        "check": "git_status",
        "status": status,
        "target": str(target_path),
        **parsed,
        "strict": strict,
        "exit_code": exit_code,
    }


def _load_default_models(path: str) -> tuple[dict[str, Any] | None, str | None]:
    p = Path(path)
    if not p.exists():
        return None, f"default-models.json not found: {p}"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return None, f"failed to read default-models.json ({p}): {exc}"
    if not isinstance(data, dict):
        return None, f"default-models.json must be a JSON object: {p}"
    providers = data.get("providers")
    if not isinstance(providers, dict) or not providers:
        return None, f"default-models.json missing non-empty 'providers' object: {p}"
    for name, cfg in providers.items():
        if not isinstance(cfg, dict) or not isinstance(cfg.get("model"), str) or not cfg["model"].strip():
            return None, f"provider '{name}' missing valid non-empty 'model' string"
    return data, None


def check_default_models(
    default_models_path: str | None,
    scan_files: list[str] | None,
) -> dict[str, Any]:
    """Validate default-models.json integrity and scan files for hardcoded model IDs."""
    files = list(scan_files or [])
    if default_models_path is None and not files:
        return {
            "check": "default_models",
            "status": "SKIPPED",
            "exit_code": EXIT_OK,
        }

    known_models: set[str] = set()
    errors: list[str] = []
    if default_models_path is not None:
        data, err = _load_default_models(default_models_path)
        if err is not None:
            errors.append(err)
        elif data is not None:
            for cfg in data["providers"].values():
                known_models.add(cfg["model"].strip())

    findings: list[dict[str, Any]] = []
    for file_str in files:
        fp = Path(file_str)
        if not fp.exists():
            errors.append(f"scan file not found: {fp}")
            continue
        try:
            content = fp.read_text(encoding="utf-8")
        except OSError as exc:
            errors.append(f"failed to read scan file ({fp}): {exc}")
            continue
        for lineno, line in enumerate(content.splitlines(), start=1):
            # Ignore comments mentioning the canonical file name only if no model match.
            matched: set[str] = {m.group(0) for m in HARDCODED_MODEL_RE.finditer(line)}
            for model_id in known_models:
                if model_id and model_id in line:
                    matched.add(model_id)
            if matched:
                findings.append(
                    {
                        "file": str(fp),
                        "line": lineno,
                        "matches": sorted(matched),
                    }
                )

    if errors:
        return {
            "check": "default_models",
            "status": "ERROR",
            "default_models": default_models_path,
            "scan_files": files,
            "errors": errors,
            "findings": findings,
            "exit_code": EXIT_BLOCKED,
        }
    if findings:
        return {
            "check": "default_models",
            "status": "HARDCODED_MODEL_DETECTED",
            "default_models": default_models_path,
            "scan_files": files,
            "findings": findings,
            "exit_code": EXIT_BLOCKED,
        }
    return {
        "check": "default_models",
        "status": "OK",
        "default_models": default_models_path,
        "scan_files": files,
        "findings": [],
        "exit_code": EXIT_OK,
    }


def format_text(result: dict[str, Any]) -> str:
    lines = [f"safe-dispatch: {result['overall_status']} (exit {result['exit_code']})"]
    for chk in result["checks"]:
        name = chk["check"]
        status = chk["status"]
        detail = ""
        if name == "llm_window":
            detail = f"now={chk['now_jst']}"
            if chk.get("active_window"):
                detail += f" window={chk['active_window']}"
        elif name == "git_status" and status != "SKIPPED":
            if status == "ERROR":
                detail = f"target={chk.get('target')} error={chk.get('error')}"
            else:
                detail = (
                    f"target={chk.get('target')} branch={chk.get('branch')} "
                    f"dirty={chk.get('dirty_count')} untracked={chk.get('untracked_count')} "
                    f"ahead={chk.get('ahead')} behind={chk.get('behind')}"
                )
        elif name == "default_models" and status != "SKIPPED":
            if chk.get("errors"):
                detail = f"errors={'; '.join(chk['errors'])}"
            elif chk.get("findings"):
                detail = f"hardcoded_matches={len(chk['findings'])}"
            else:
                detail = f"scanned={len(chk.get('scan_files', []))}"
        lines.append(f"  [{status}] {name}" + (f": {detail}" if detail else ""))
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="safe-dispatch",
        description="0-token deterministic fail-closed pre-dispatch checks (Item 671).",
    )
    parser.add_argument("--repo", help="Target git repository path.")
    parser.add_argument("--worktree", help="Target git worktree path (takes precedence over --repo).")
    parser.add_argument("--strict", action="store_true", help="Exit 2 when git repo/worktree is dirty or untracked.")
    parser.add_argument("--default-models", dest="default_models", help="Path to default-models.json to validate.")
    parser.add_argument(
        "--scan-file",
        dest="scan_files",
        action="append",
        help="File to scan for hardcoded model IDs (repeatable).",
    )
    parser.add_argument("--now", help="Override current time (ISO-8601) for deterministic testing.")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        now_jst = parse_now(args.now)
    except ValueError as exc:
        err_result = {
            "overall_status": "ERROR",
            "exit_code": EXIT_BLOCKED,
            "error": f"invalid --now value: {exc}",
            "checks": [],
        }
        print(json.dumps(err_result, ensure_ascii=False) if args.as_json else err_result["error"])
        return EXIT_BLOCKED

    target = args.worktree or args.repo
    checks = [
        check_llm_window(now_jst),
        check_git_status(target, strict=args.strict),
        check_default_models(args.default_models, args.scan_files),
    ]
    exit_code = max(c["exit_code"] for c in checks)
    if exit_code != EXIT_OK:
        overall = "BLOCKED"
    elif any(c["status"] == "WARN" for c in checks):
        overall = "WARN"
    else:
        overall = "OK"

    result = {
        "overall_status": overall,
        "exit_code": exit_code,
        "checks": checks,
    }
    if args.as_json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(format_text(result))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
