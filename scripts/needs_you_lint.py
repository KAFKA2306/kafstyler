#!/usr/bin/env python3
"""0-token linter for Needs-you decision items (Item 671).

Checks each item for:
  - non-empty, non-placeholder `question`
  - non-empty `options` list with >= 2 distinct non-empty, non-placeholder strings
  - valid `recommended` when present (or required with --require-recommended):
      * int (not bool) in 0 <= recommended < len(options), OR
      * str matching one of the options
  - optional text fields (`title`, `summary`, `reason`) are non-empty when present

Fail-closed: exit 0 when all items pass, exit 2 on any lint error or invalid JSON.
Stdlib-only Python 3.12+. Supports human-readable text and `--json` output.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

EXIT_OK = 0
EXIT_FAIL = 2

PLACEHOLDERS = {
    "",
    "-",
    "--",
    "...",
    "tbd",
    "todo",
    "n/a",
    "na",
    "none",
    "null",
    "pending",
    "unknown",
    "未定",
    "未記入",
    "なし",
}


def _is_blank_or_placeholder(value: Any) -> bool:
    if not isinstance(value, str):
        return True
    return value.strip().lower() in PLACEHOLDERS


def lint_item(item: Any, *, index: int = 0, require_recommended: bool = False) -> list[str]:
    errors: list[str] = []
    prefix = f"item[{index}]"
    if not isinstance(item, dict):
        return [f"{prefix}: item must be a JSON object"]

    if _is_blank_or_placeholder(item.get("question")):
        errors.append(f"{prefix}: question must be a non-empty, non-placeholder string")

    for opt_field in ("title", "summary", "reason"):
        if opt_field in item and item[opt_field] is not None:
            if not isinstance(item[opt_field], str) or not item[opt_field].strip():
                errors.append(f"{prefix}: {opt_field} must be a non-empty string when present")

    options = item.get("options")
    valid_options: list[str] = []
    if not isinstance(options, list):
        errors.append(f"{prefix}: options must be a list of at least 2 strings")
    else:
        seen_norm: set[str] = set()
        for opt_idx, opt in enumerate(options):
            if _is_blank_or_placeholder(opt):
                errors.append(f"{prefix}.options[{opt_idx}]: option must be a non-empty, non-placeholder string")
                continue
            norm = opt.strip().lower()
            if norm in seen_norm:
                errors.append(f"{prefix}.options[{opt_idx}]: duplicate option {opt!r}")
            else:
                seen_norm.add(norm)
            valid_options.append(opt.strip())
        if len(options) < 2:
            errors.append(f"{prefix}: options must contain at least 2 choices (got {len(options)})")

    has_rec = "recommended" in item and item["recommended"] is not None
    if require_recommended and not has_rec:
        errors.append(f"{prefix}: recommended is required")
    elif has_rec and isinstance(options, list) and len(options) > 0:
        rec = item["recommended"]
        if isinstance(rec, bool):
            errors.append(f"{prefix}: recommended must be an integer index or option string, not bool")
        elif isinstance(rec, int):
            if not (0 <= rec < len(options)):
                errors.append(
                    f"{prefix}: recommended index {rec} out of range [0, {len(options) - 1}]"
                )
        elif isinstance(rec, str):
            if rec.strip() not in valid_options:
                errors.append(f"{prefix}: recommended string {rec!r} does not match any option")
        else:
            errors.append(f"{prefix}: recommended must be an integer index or option string")

    return errors


def evaluate(data: Any, *, require_recommended: bool = False) -> dict[str, Any]:
    if isinstance(data, dict):
        items = [data]
    elif isinstance(data, list):
        items = data
    else:
        return {
            "ok": False,
            "exit_code": EXIT_FAIL,
            "item_count": 0,
            "errors": ["input JSON must be an object or a list of objects"],
        }

    if not items:
        return {
            "ok": False,
            "exit_code": EXIT_FAIL,
            "item_count": 0,
            "errors": ["input list must not be empty"],
        }

    errors: list[str] = []
    for idx, item in enumerate(items):
        errors.extend(lint_item(item, index=idx, require_recommended=require_recommended))

    ok = len(errors) == 0
    return {
        "ok": ok,
        "exit_code": EXIT_OK if ok else EXIT_FAIL,
        "item_count": len(items),
        "errors": errors,
    }


def format_text(result: dict[str, Any]) -> str:
    status = "PASS" if result["ok"] else "FAIL"
    lines = [f"needs-you-lint: {status} (exit {result['exit_code']}) items={result['item_count']}"]
    for err in result["errors"]:
        lines.append(f"  ERROR: {err}")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="needs-you-lint",
        description="0-token linter for Needs-you questions, options, recommended range, and non-emptiness.",
    )
    src = parser.add_mutually_exclusive_group()
    src.add_argument("--file", help="Path to JSON file containing a Needs-you object or list.")
    src.add_argument("--text", help="Inline JSON string to lint.")
    parser.add_argument(
        "--require-recommended",
        action="store_true",
        help="Fail when recommended is missing or null.",
    )
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON output.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.file is not None:
        fp = Path(args.file)
        if not fp.is_file():
            result = {
                "ok": False,
                "exit_code": EXIT_FAIL,
                "item_count": 0,
                "errors": [f"input file not found: {args.file}"],
            }
            print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else format_text(result))
            return EXIT_FAIL
        raw = fp.read_text(encoding="utf-8")
    elif args.text is not None:
        raw = args.text
    else:
        raw = sys.stdin.read()

    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        result = {
            "ok": False,
            "exit_code": EXIT_FAIL,
            "item_count": 0,
            "errors": [f"invalid JSON input: {exc}"],
        }
        print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else format_text(result))
        return EXIT_FAIL

    result = evaluate(parsed, require_recommended=args.require_recommended)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(format_text(result))
    return int(result["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
