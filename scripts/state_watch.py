#!/usr/bin/env python3
"""0-token 3-state change watcher with canonical SHA-256 (Item 671).

States and exit codes (fail-closed):
  CHANGED     -> exit 0 (canonical_sha256 differs from previous state, or no previous state)
  NO_DIFF     -> exit 1 (canonical_sha256 matches previous state)
  FETCH_ERROR -> exit 2 (failed to read/fetch source or invalid state file)

Stdlib-only Python 3.12+. Supports human-readable text and `--json` output.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

EXIT_CHANGED = 0
EXIT_NO_DIFF = 1
EXIT_FETCH_ERROR = 2


def compute_canonical_sha256(raw: bytes, *, mode: str = "auto") -> str:
    """Compute SHA-256 over canonicalized content."""
    if mode not in ("auto", "json", "text", "raw"):
        raise ValueError(f"unsupported canonical mode: {mode}")

    if mode == "raw":
        return hashlib.sha256(raw).hexdigest()

    text = raw.decode("utf-8", errors="replace")
    if mode in ("auto", "json"):
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            if mode == "json":
                raise
        else:
            canonical = json.dumps(parsed, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
            return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    normalized_lines = [line.rstrip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    canonical_text = "\n".join(normalized_lines).strip()
    return hashlib.sha256(canonical_text.encode("utf-8")).hexdigest()


def _load_source_bytes(
    *,
    file_path: str | None = None,
    url: str | None = None,
    text: str | None = None,
    timeout: float = 15.0,
) -> tuple[bytes | None, str | None, str | None]:
    """Return (raw_bytes, source_label, error_message)."""
    if file_path is not None:
        p = Path(file_path)
        if not p.is_file():
            return None, f"file:{file_path}", f"source file not found: {file_path}"
        try:
            return p.read_bytes(), f"file:{file_path}", None
        except OSError as exc:
            return None, f"file:{file_path}", f"failed to read source file: {exc}"

    if url is not None:
        req = urllib.request.Request(url, headers={"User-Agent": "kafstyler-state-watch/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = getattr(resp, "status", 200)
                if status >= 400:
                    return None, f"url:{url}", f"HTTP {status} fetching {url}"
                return resp.read(), f"url:{url}", None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return None, f"url:{url}", f"failed to fetch {url}: {exc}"

    if text is not None:
        return text.encode("utf-8"), "text", None

    try:
        return sys.stdin.buffer.read(), "stdin", None
    except OSError as exc:
        return None, "stdin", f"failed to read stdin: {exc}"


def _read_prev_sha256(state_path: Path) -> tuple[str | None, str | None]:
    if not state_path.exists():
        return None, None
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return None, f"failed to read state file ({state_path}): {exc}"
    if not isinstance(data, dict):
        return None, f"state file must be a JSON object: {state_path}"
    prev = data.get("canonical_sha256")
    if prev is not None and (not isinstance(prev, str) or not prev.strip()):
        return None, f"invalid canonical_sha256 in state file: {state_path}"
    return (prev.strip() if isinstance(prev, str) else None), None


def _write_state_atomic(state_path: Path, payload: dict[str, Any]) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".state_watch_", suffix=".tmp", dir=str(state_path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2, sort_keys=True)
            fh.write("\n")
        os.replace(tmp_name, state_path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def evaluate(
    raw: bytes | None,
    *,
    source: str,
    fetch_error: str | None = None,
    state_file: str | None = None,
    prev_sha256: str | None = None,
    mode: str = "auto",
    dry_run: bool = False,
) -> dict[str, Any]:
    """Evaluate 3-state watch status and optionally persist updated state."""
    if fetch_error is not None or raw is None:
        return {
            "status": "FETCH_ERROR",
            "exit_code": EXIT_FETCH_ERROR,
            "source": source,
            "canonical_sha256": None,
            "previous_sha256": prev_sha256,
            "error": fetch_error or "no source data",
        }

    try:
        current_sha = compute_canonical_sha256(raw, mode=mode)
    except (ValueError, json.JSONDecodeError) as exc:
        return {
            "status": "FETCH_ERROR",
            "exit_code": EXIT_FETCH_ERROR,
            "source": source,
            "canonical_sha256": None,
            "previous_sha256": prev_sha256,
            "error": f"canonicalization failed: {exc}",
        }

    effective_prev = prev_sha256.strip() if isinstance(prev_sha256, str) and prev_sha256.strip() else None
    state_path = Path(state_file) if state_file else None

    if effective_prev is None and state_path is not None:
        loaded_prev, state_err = _read_prev_sha256(state_path)
        if state_err is not None:
            return {
                "status": "FETCH_ERROR",
                "exit_code": EXIT_FETCH_ERROR,
                "source": source,
                "canonical_sha256": current_sha,
                "previous_sha256": None,
                "error": state_err,
            }
        effective_prev = loaded_prev

    if effective_prev is not None and current_sha == effective_prev:
        return {
            "status": "NO_DIFF",
            "exit_code": EXIT_NO_DIFF,
            "source": source,
            "canonical_sha256": current_sha,
            "previous_sha256": effective_prev,
            "state_file": str(state_path) if state_path else None,
        }

    if state_path is not None and not dry_run:
        _write_state_atomic(
            state_path,
            {
                "source": source,
                "mode": mode,
                "canonical_sha256": current_sha,
            },
        )

    return {
        "status": "CHANGED",
        "exit_code": EXIT_CHANGED,
        "source": source,
        "canonical_sha256": current_sha,
        "previous_sha256": effective_prev,
        "state_file": str(state_path) if state_path else None,
        "state_updated": bool(state_path is not None and not dry_run),
    }


def format_text(result: dict[str, Any]) -> str:
    line = f"state-watch: {result['status']} (exit {result['exit_code']})"
    if result.get("canonical_sha256"):
        line += f" sha256={result['canonical_sha256']}"
    if result.get("error"):
        line += f"\n  ERROR: {result['error']}"
    return line


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="state-watch",
        description="0-token 3-state watcher (CHANGED=0, NO_DIFF=1, FETCH_ERROR=2) with canonical_sha256.",
    )
    src = parser.add_mutually_exclusive_group()
    src.add_argument("--file", help="Path to local file to watch.")
    src.add_argument("--url", help="HTTP/HTTPS URL to fetch and watch.")
    src.add_argument("--text", help="Inline text payload to hash and watch.")
    parser.add_argument("--state", dest="state_file", help="Path to JSON state file storing canonical_sha256.")
    parser.add_argument("--prev-sha256", dest="prev_sha256", help="Explicit previous canonical_sha256 to compare.")
    parser.add_argument(
        "--mode",
        choices=("auto", "json", "text", "raw"),
        default="auto",
        help="Canonicalization mode (default: auto).",
    )
    parser.add_argument("--timeout", type=float, default=15.0, help="HTTP timeout in seconds (default: 15).")
    parser.add_argument("--dry-run", action="store_true", help="Do not update the state file on CHANGED.")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON output.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    raw, source, fetch_error = _load_source_bytes(
        file_path=args.file,
        url=args.url,
        text=args.text,
        timeout=args.timeout,
    )
    result = evaluate(
        raw,
        source=source or "unknown",
        fetch_error=fetch_error,
        state_file=args.state_file,
        prev_sha256=args.prev_sha256,
        mode=args.mode,
        dry_run=args.dry_run,
    )
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(format_text(result))
    return int(result["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
