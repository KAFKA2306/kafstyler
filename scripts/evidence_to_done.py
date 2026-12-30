#!/usr/bin/env python3
"""Deterministic, 0-token, fail-closed completion quality gate (evidence-to-done).

Checks:
1. Required `使用先:` (or `使用先：`) field in completion comment/text (empty/placeholder -> exit 2).
2. Visual evidence PNG checks when `--images` is provided: exists, regular file,
   size > 0, valid PNG header, and no MD5 duplicate frames (any failure -> exit 2).
3. Unconfirmed / TODO / WIP markers in completion text (`--strict` -> exit 2).

Stdlib-only Python 3.12+. Supports human-readable text and `--json` output.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

USAGE_LINE_RE = re.compile(r"^\s*(?:[-*+]\s*)?使用先\s*[:：]\s*(.*)$", re.MULTILINE)

PLACEHOLDER_EXACT = {
    "",
    "-",
    "--",
    "---",
    "...",
    "…",
    "tbd",
    "todo",
    "wip",
    "n/a",
    "na",
    "none",
    "null",
    "nil",
    "pending",
    "unknown",
    "placeholder",
    "未定",
    "未記入",
    "未設定",
    "未確認",
    "なし",
    "無し",
    "後で",
    "あとで",
    "要確認",
    "不明",
    "仮",
    "例",
    "記入",
    "記入予定",
}

PLACEHOLDER_WRAP_RE = re.compile(
    r"^(?:<[^>]+>|\[[^\]]+\]|\{[^}]+\}|（[^）]+）|\([^)]+\))$"
)

STRICT_ASCII_RE = re.compile(r"\b(?:TODO|WIP|FIXME|TBD|HACK|PENDING)\b", re.IGNORECASE)
STRICT_JA_TERMS = (
    "未確認",
    "未実測",
    "未検証",
    "未完了",
    "未実装",
    "未対応",
)


def _is_placeholder(value: str) -> bool:
    stripped = value.strip()
    if not stripped:
        return True
    if stripped.lower() in PLACEHOLDER_EXACT:
        return True
    if PLACEHOLDER_WRAP_RE.match(stripped):
        return True
    return False


def check_usage_target(text: str) -> dict[str, Any]:
    errors: list[str] = []
    matches = [m.group(1).strip() for m in USAGE_LINE_RE.finditer(text)]
    if not matches:
        errors.append("missing required field: 使用先:")
        return {"ok": False, "values": [], "errors": errors}

    non_placeholder = [v for v in matches if not _is_placeholder(v)]
    if not non_placeholder:
        errors.append(
            f"使用先: is empty or placeholder ({', '.join(repr(v) for v in matches)})"
        )
        return {"ok": False, "values": matches, "errors": errors}

    return {"ok": True, "values": matches, "errors": []}


def _md5_file(path: Path) -> str:
    digest = hashlib.md5(usedforsecurity=False)
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def check_images(image_paths: list[str]) -> dict[str, Any]:
    if not image_paths:
        return {"ok": True, "checked": [], "duplicates": [], "errors": []}

    errors: list[str] = []
    checked: list[dict[str, Any]] = []
    seen_md5: dict[str, list[str]] = {}

    for raw in image_paths:
        path = Path(raw)
        entry: dict[str, Any] = {"path": raw, "ok": False}

        if not path.exists():
            entry["error"] = "file does not exist"
            errors.append(f"image missing: {raw}")
            checked.append(entry)
            continue

        if not path.is_file():
            entry["error"] = "not a regular file"
            errors.append(f"image is not a regular file: {raw}")
            checked.append(entry)
            continue

        size = path.stat().st_size
        entry["size_bytes"] = size
        if size <= 0:
            entry["error"] = "file size is 0 bytes"
            errors.append(f"image is empty (0 bytes): {raw}")
            checked.append(entry)
            continue

        with path.open("rb") as fh:
            header = fh.read(len(PNG_SIGNATURE))
        if header != PNG_SIGNATURE:
            entry["error"] = "invalid PNG signature"
            errors.append(f"image is not a valid PNG: {raw}")
            checked.append(entry)
            continue

        md5 = _md5_file(path)
        entry["md5"] = md5
        entry["ok"] = True
        seen_md5.setdefault(md5, []).append(raw)
        checked.append(entry)

    duplicates: list[dict[str, Any]] = []
    for md5, paths in seen_md5.items():
        if len(paths) > 1:
            duplicates.append({"md5": md5, "paths": paths})
            errors.append(f"duplicate image MD5 {md5}: {', '.join(paths)}")

    return {
        "ok": len(errors) == 0,
        "checked": checked,
        "duplicates": duplicates,
        "errors": errors,
    }


def check_completion_markers(text: str, *, strict: bool) -> dict[str, Any]:
    hits: list[str] = []
    for m in STRICT_ASCII_RE.finditer(text):
        token = m.group(0).upper()
        if token not in hits:
            hits.append(token)
    for term in STRICT_JA_TERMS:
        if term in text and term not in hits:
            hits.append(term)

    if strict and hits:
        errors = [f"unconfirmed/incomplete marker(s) in strict mode: {', '.join(hits)}"]
        return {"ok": False, "strict": strict, "hits": hits, "errors": errors}

    return {"ok": True, "strict": strict, "hits": hits, "errors": []}


def evaluate(
    text: str,
    *,
    images: list[str] | None = None,
    strict: bool = False,
) -> dict[str, Any]:
    usage = check_usage_target(text)
    imgs = check_images(list(images or []))
    markers = check_completion_markers(text, strict=strict)

    errors: list[str] = []
    errors.extend(usage["errors"])
    errors.extend(imgs["errors"])
    errors.extend(markers["errors"])

    warnings: list[str] = []
    if not strict and markers["hits"]:
        warnings.append(
            f"unconfirmed/incomplete marker(s) detected (pass --strict to fail): {', '.join(markers['hits'])}"
        )

    ok = len(errors) == 0
    return {
        "ok": ok,
        "exit_code": 0 if ok else 2,
        "strict": strict,
        "checks": {
            "usage_target": usage,
            "images": imgs,
            "completion_markers": markers,
        },
        "errors": errors,
        "warnings": warnings,
    }


def format_text(result: dict[str, Any]) -> str:
    status = "PASS" if result["ok"] else "FAIL"
    lines = [f"evidence-to-done: {status} (exit {result['exit_code']})"]
    for err in result["errors"]:
        lines.append(f"  ERROR: {err}")
    for warn in result["warnings"]:
        lines.append(f"  WARN: {warn}")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="evidence-to-done",
        description="Deterministic, 0-token completion quality gate.",
    )
    src = parser.add_mutually_exclusive_group()
    src.add_argument("--text", help="Completion comment/text string to inspect.")
    src.add_argument("--file", help="Path to UTF-8 text/markdown file to inspect.")
    parser.add_argument(
        "--images",
        nargs="+",
        default=[],
        help="Visual evidence PNG paths (checks existence, size > 0, PNG header, MD5 duplicates).",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Fail (exit 2) when unconfirmed/TODO/WIP markers are present.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON output.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.file is not None:
        file_path = Path(args.file)
        if not file_path.is_file():
            msg = f"input file not found: {args.file}"
            if args.json:
                print(json.dumps({"ok": False, "exit_code": 1, "errors": [msg]}, ensure_ascii=False))
            else:
                print(f"ERROR: {msg}", file=sys.stderr)
            return 1
        text = file_path.read_text(encoding="utf-8")
    elif args.text is not None:
        text = args.text
    else:
        text = sys.stdin.read()

    result = evaluate(text, images=args.images, strict=args.strict)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(format_text(result))
    return int(result["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
