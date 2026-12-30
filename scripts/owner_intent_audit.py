#!/usr/bin/env python3
"""0-token audit of dated owner decisions/instructions in Markdown/MEMORY files (Item 671).

Extracts dated owner decisions/instructions, deduplicates identical entries while
preserving all source citations (file + line), and flags potential conflict candidates
where entries share topic terms but carry opposing allow/forbid polarity cues.

Stdlib-only Python 3.12+. Supports human-readable text and `--json` output.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

EXIT_OK = 0
EXIT_FAIL = 2

DATE_RE = re.compile(r"\b(\d{4}[-/]\d{2}[-/]\d{2})\b")
INTENT_CUE_RE = re.compile(
    r"(?i)(?:決定|指示|許可|禁止|方針|採用|廃止|不変条件|オーナー|必須|原則|義務|除外|"
    r"owner|approved|forbidden|must|never|always|deprecated|superseded|policy|mandate|allow|disallow)"
)
ALLOW_CUE_RE = re.compile(r"(?i)(?:許可|採用|必須|有効|継続|allow|approved|enable|required|always|must(?!\s+not))")
FORBID_CUE_RE = re.compile(
    r"(?i)(?:禁止|廃止|除外|停止|無効|不要|forbid|forbidden|disallow|disable|never|must\s+not|deprecated|superseded)"
)
STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "that",
    "this",
    "from",
    "not",
    "are",
    "was",
    "were",
    "have",
    "has",
    "owner",
    "policy",
    "must",
    "never",
    "always",
    "allow",
    "allowed",
    "approved",
    "forbid",
    "forbidden",
    "disallow",
    "deprecated",
    "superseded",
    "enable",
    "disable",
    "required",
}
TOPIC_TOKEN_RE = re.compile(r"[A-Za-z0-9_/-]{3,}|[\u4e00-\u9fff]{2,}|[\u30a0-\u30ff]{2,}")


def _normalize_text(text: str) -> str:
    stripped = re.sub(r"^\s*[-*+]\s+", "", text.strip())
    return re.sub(r"\s+", " ", stripped)


def _polarity(text: str) -> str:
    has_allow = bool(ALLOW_CUE_RE.search(text))
    has_forbid = bool(FORBID_CUE_RE.search(text))
    if has_allow and not has_forbid:
        return "allow"
    if has_forbid and not has_allow:
        return "forbid"
    if has_allow and has_forbid:
        return "mixed"
    return "neutral"


def _topic_tokens(text: str) -> set[str]:
    without_dates = DATE_RE.sub(" ", text)
    tokens: set[str] = set()
    for match in TOPIC_TOKEN_RE.finditer(without_dates):
        tok = match.group(0).lower()
        if tok in STOPWORDS:
            continue
        if tok in {"決定", "指示", "許可", "禁止", "方針", "採用", "廃止", "オーナー", "必須", "原則"}:
            continue
        tokens.add(tok)
    return tokens


def _iter_markdown_files(paths: list[str]) -> tuple[list[Path], list[str]]:
    files: list[Path] = []
    errors: list[str] = []
    for raw in paths:
        p = Path(raw)
        if not p.exists():
            errors.append(f"path not found: {raw}")
            continue
        if p.is_file():
            files.append(p)
        elif p.is_dir():
            for child in sorted(p.rglob("*.md")):
                if child.is_file():
                    files.append(child)
        else:
            errors.append(f"not a file or directory: {raw}")
    return files, errors


def audit_paths(paths: list[str], *, fail_on_conflict: bool = False) -> dict[str, Any]:
    files, errors = _iter_markdown_files(paths)
    if errors:
        return {
            "ok": False,
            "exit_code": EXIT_FAIL,
            "errors": errors,
            "files_scanned": len(files),
            "raw_count": 0,
            "deduped_count": 0,
            "entries": [],
            "conflicts": [],
        }

    raw_count = 0
    deduped: dict[str, dict[str, Any]] = {}

    for fp in files:
        try:
            content = fp.read_text(encoding="utf-8")
        except OSError as exc:
            errors.append(f"failed to read {fp}: {exc}")
            continue
        for lineno, line in enumerate(content.splitlines(), start=1):
            date_match = DATE_RE.search(line)
            if not date_match:
                continue
            if not INTENT_CUE_RE.search(line):
                continue
            raw_count += 1
            norm = _normalize_text(line)
            key = norm.lower()
            source = {"file": str(fp), "line": lineno}
            if key in deduped:
                deduped[key]["sources"].append(source)
                continue
            deduped[key] = {
                "date": date_match.group(1).replace("/", "-"),
                "text": norm,
                "polarity": _polarity(norm),
                "sources": [source],
            }

    if errors:
        return {
            "ok": False,
            "exit_code": EXIT_FAIL,
            "errors": errors,
            "files_scanned": len(files),
            "raw_count": raw_count,
            "deduped_count": len(deduped),
            "entries": list(deduped.values()),
            "conflicts": [],
        }

    entries = sorted(deduped.values(), key=lambda e: (e["date"], e["text"]))
    conflicts: list[dict[str, Any]] = []
    tokens_list = [_topic_tokens(e["text"]) for e in entries]

    for i in range(len(entries)):
        if entries[i]["polarity"] not in ("allow", "forbid"):
            continue
        for j in range(i + 1, len(entries)):
            if entries[j]["polarity"] not in ("allow", "forbid"):
                continue
            if entries[i]["polarity"] == entries[j]["polarity"]:
                continue
            shared = sorted(tokens_list[i] & tokens_list[j])
            if shared:
                conflicts.append(
                    {
                        "shared_tokens": shared,
                        "entry_a": entries[i],
                        "entry_b": entries[j],
                    }
                )

    ok = not (fail_on_conflict and conflicts)
    return {
        "ok": ok,
        "exit_code": EXIT_OK if ok else EXIT_FAIL,
        "errors": [],
        "files_scanned": len(files),
        "raw_count": raw_count,
        "deduped_count": len(entries),
        "entries": entries,
        "conflicts": conflicts,
    }


def format_text(result: dict[str, Any]) -> str:
    status = "PASS" if result["ok"] else "FAIL"
    lines = [
        f"owner-intent-audit: {status} (exit {result['exit_code']}) "
        f"files={result['files_scanned']} raw={result['raw_count']} "
        f"deduped={result['deduped_count']} conflicts={len(result['conflicts'])}"
    ]
    for err in result["errors"]:
        lines.append(f"  ERROR: {err}")
    for entry in result["entries"]:
        src = ", ".join(f"{s['file']}:{s['line']}" for s in entry["sources"])
        lines.append(f"  [{entry['date']}] ({entry['polarity']}) {entry['text']} <- {src}")
    if result["conflicts"]:
        lines.append("  CONFLICTS:")
        for c in result["conflicts"]:
            tokens = ", ".join(c["shared_tokens"])
            lines.append(f"    - shared=[{tokens}] {c['entry_a']['date']} vs {c['entry_b']['date']}")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="owner-intent-audit",
        description="Extract, deduplicate, and audit dated owner decisions/instructions from Markdown/MEMORY.",
    )
    parser.add_argument(
        "--path",
        dest="paths",
        action="append",
        required=True,
        help="Markdown file or directory to scan (repeatable).",
    )
    parser.add_argument(
        "--fail-on-conflict",
        action="store_true",
        help="Exit 2 if any conflict candidates are detected.",
    )
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON output.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    result = audit_paths(args.paths, fail_on_conflict=args.fail_on_conflict)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(format_text(result))
    return int(result["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
