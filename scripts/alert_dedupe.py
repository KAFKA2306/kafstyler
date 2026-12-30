#!/usr/bin/env python3
"""0-token state-transition alert deduplicator keyed by worker/task/state (Item 671).

Records the last observed state per (worker, task) in a JSON state file.
Only new entries and state transitions emit NOTIFY (exit 0).
Repeated identical states emit SUPPRESS (exit 1).
Invalid inputs or unreadable/corrupt state files fail closed with ERROR (exit 2).

Stdlib-only Python 3.12+. Supports human-readable text and `--json` output.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

EXIT_NOTIFY = 0
EXIT_SUPPRESS = 1
EXIT_ERROR = 2


def _parse_now(raw: str | None) -> str:
    if raw is None:
        return dt.datetime.now(tz=dt.timezone.utc).isoformat()
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = dt.datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc).isoformat()


def _make_key(worker: str, task: str) -> str:
    return f"{worker}|{task}"


def _load_state(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    if not path.exists():
        return {}, None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return None, f"failed to read state file ({path}): {exc}"
    if not isinstance(data, dict):
        return None, f"state file must be a JSON object: {path}"
    return data, None


def _save_state_atomic(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".alert_dedupe_", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2, sort_keys=True)
            fh.write("\n")
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def evaluate(
    *,
    worker: str,
    task: str,
    state: str,
    state_file: str,
    now: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Check whether (worker, task, state) is a transition and update state file."""
    w = worker.strip()
    t = task.strip()
    s = state.strip()
    if not w or not t or not s:
        return {
            "action": "ERROR",
            "notify": False,
            "exit_code": EXIT_ERROR,
            "error": "worker, task, and state must all be non-empty",
        }

    try:
        ts = _parse_now(now)
    except ValueError as exc:
        return {
            "action": "ERROR",
            "notify": False,
            "exit_code": EXIT_ERROR,
            "error": f"invalid --now timestamp: {exc}",
        }

    path = Path(state_file)
    db, err = _load_state(path)
    if err is not None or db is None:
        return {
            "action": "ERROR",
            "notify": False,
            "exit_code": EXIT_ERROR,
            "error": err or "failed to load state",
        }

    key = _make_key(w, t)
    prev_entry = db.get(key)
    prev_state = prev_entry.get("state") if isinstance(prev_entry, dict) else None

    if prev_entry is not None and prev_state == s:
        suppressed_count = int(prev_entry.get("suppressed_count", 0)) + 1
        updated_entry = {
            **prev_entry,
            "worker": w,
            "task": t,
            "state": s,
            "last_seen": ts,
            "suppressed_count": suppressed_count,
        }
        db[key] = updated_entry
        if not dry_run:
            _save_state_atomic(path, db)
        return {
            "action": "SUPPRESS",
            "notify": False,
            "exit_code": EXIT_SUPPRESS,
            "key": key,
            "worker": w,
            "task": t,
            "state": s,
            "previous_state": prev_state,
            "suppressed_count": suppressed_count,
            "transition_count": int(updated_entry.get("transition_count", 1)),
            "state_file": str(path),
        }

    transition_count = int(prev_entry.get("transition_count", 0)) + 1 if isinstance(prev_entry, dict) else 1
    first_seen = prev_entry.get("first_seen", ts) if isinstance(prev_entry, dict) else ts
    db[key] = {
        "worker": w,
        "task": t,
        "state": s,
        "previous_state": prev_state,
        "first_seen": first_seen,
        "last_seen": ts,
        "transition_count": transition_count,
        "suppressed_count": 0,
    }
    if not dry_run:
        _save_state_atomic(path, db)

    return {
        "action": "NOTIFY",
        "notify": True,
        "exit_code": EXIT_NOTIFY,
        "key": key,
        "worker": w,
        "task": t,
        "state": s,
        "previous_state": prev_state,
        "suppressed_count": 0,
        "transition_count": transition_count,
        "state_file": str(path),
    }


def format_text(result: dict[str, Any]) -> str:
    line = f"alert-dedupe: {result['action']} (exit {result['exit_code']})"
    if result.get("key"):
        line += (
            f" key={result['key']} "
            f"prev={result.get('previous_state')} -> state={result.get('state')}"
        )
    if result.get("error"):
        line += f"\n  ERROR: {result['error']}"
    return line


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="alert-dedupe",
        description="Suppress repeated identical worker/task/state notifications; notify only on transitions.",
    )
    parser.add_argument("--worker", required=True, help="Worker identifier.")
    parser.add_argument("--task", required=True, help="Task identifier.")
    parser.add_argument("--state", required=True, help="Current state string.")
    parser.add_argument("--state-file", required=True, help="Path to JSON state file.")
    parser.add_argument("--now", help="Override current time (ISO-8601) for deterministic testing.")
    parser.add_argument("--dry-run", action="store_true", help="Do not write state file updates.")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON output.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    result = evaluate(
        worker=args.worker,
        task=args.task,
        state=args.state,
        state_file=args.state_file,
        now=args.now,
        dry_run=args.dry_run,
    )
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(format_text(result))
    return int(result["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
