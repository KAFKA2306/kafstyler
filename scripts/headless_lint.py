#!/usr/bin/env python3
"""0-token static linter for headless/no-window subprocess invocations.

Checks specified files or directories for:
  1. Python (.py): subprocess.run / Popen / call / check_call / check_output
     missing `creationflags` (or `CREATE_NO_WINDOW`). Uses AST so comments and
     string literals are excluded.
  2. PowerShell (.ps1, .psm1, .psd1): Start-Process missing
     `-WindowStyle Hidden` or `-NoNewWindow`. Skips comment lines and `<#...#>`.
  3. XML/JSON task definitions (.xml, .json):
       - `conhost` invocation missing `--headless`
       - `python.exe` command invocation missing `pythonw` (or `--headless`)
     Skips XML (`<!-- ... -->`) and line comments (`#` / `//`).

Fail-closed: exit 0 when no violations are found, exit 2 on any violation,
parse error, or missing path.
Stdlib-only Python 3.12+. Supports human-readable text and `--json` output.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path
from typing import Any

EXIT_OK = 0
EXIT_FAIL = 2

SKIP_DIRS = {".git", "__pycache__", ".venv", "venv", "node_modules", ".mypy_cache", ".pytest_cache"}
PY_EXTS = {".py"}
PS_EXTS = {".ps1", ".psm1", ".psd1"}
DEF_EXTS = {".xml", ".json"}
SUBPROCESS_FUNCS = {"run", "Popen", "call", "check_call", "check_output"}

_RE_START_PROCESS = re.compile(r"\bStart-Process\b", re.IGNORECASE)
_RE_PS_HEADLESS = re.compile(
    r"(?:-NoNewWindow\b|-WindowStyle\s+['\"]?Hidden['\"]?)",
    re.IGNORECASE,
)
_RE_CONHOST = re.compile(r"\bconhost(?:\.exe)?\b", re.IGNORECASE)
_RE_HEADLESS_FLAG = re.compile(r"--headless\b", re.IGNORECASE)
_RE_PYTHON_EXE = re.compile(r"\bpython(?:\d+(?:\.\d+)*)?\.exe\b", re.IGNORECASE)
_RE_PYTHONW = re.compile(r"\bpythonw(?:\d+(?:\.\d+)*)?(?:\.exe)?\b", re.IGNORECASE)
_RE_XML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)


def _iter_files(paths: list[Path]) -> tuple[list[Path], list[dict[str, Any]]]:
    files: list[Path] = []
    violations: list[dict[str, Any]] = []
    seen: set[Path] = set()

    for raw in paths:
        if not raw.exists():
            violations.append(
                {
                    "file": str(raw),
                    "line": 0,
                    "rule": "missing-path",
                    "message": f"path does not exist: {raw}",
                }
            )
            continue
        if raw.is_file():
            resolved = raw.resolve()
            if resolved not in seen:
                seen.add(resolved)
                files.append(raw)
        elif raw.is_dir():
            for child in sorted(raw.rglob("*")):
                if not child.is_file():
                    continue
                if any(part in SKIP_DIRS for part in child.parts):
                    continue
                ext = child.suffix.lower()
                if ext in PY_EXTS or ext in PS_EXTS or ext in DEF_EXTS:
                    resolved = child.resolve()
                    if resolved not in seen:
                        seen.add(resolved)
                        files.append(child)
    return files, violations


def _has_creationflags_or_no_window(call_node: ast.Call) -> bool:
    for kw in call_node.keywords:
        if kw.arg == "creationflags":
            return True
    for node in ast.walk(call_node):
        if isinstance(node, ast.Name) and node.id == "CREATE_NO_WINDOW":
            return True
        if isinstance(node, ast.Attribute) and node.attr == "CREATE_NO_WINDOW":
            return True
    return False


def lint_python_text(text: str, filename: str) -> list[dict[str, Any]]:
    violations: list[dict[str, Any]] = []
    try:
        tree = ast.parse(text, filename=filename)
    except SyntaxError as exc:
        return [
            {
                "file": filename,
                "line": exc.lineno or 0,
                "rule": "py-syntax-error",
                "message": f"failed to parse Python file: {exc.msg}",
            }
        ]

    subprocess_aliases: set[str] = {"subprocess"}
    direct_funcs: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "subprocess":
                    subprocess_aliases.add(alias.asname or alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module == "subprocess":
            for alias in node.names:
                if alias.name in SUBPROCESS_FUNCS:
                    direct_funcs.add(alias.asname or alias.name)

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func_label: str | None = None
        if isinstance(node.func, ast.Attribute):
            if (
                isinstance(node.func.value, ast.Name)
                and node.func.value.id in subprocess_aliases
                and node.func.attr in SUBPROCESS_FUNCS
            ):
                func_label = f"{node.func.value.id}.{node.func.attr}"
        elif isinstance(node.func, ast.Name) and node.func.id in direct_funcs:
            func_label = node.func.id

        if func_label and not _has_creationflags_or_no_window(node):
            violations.append(
                {
                    "file": filename,
                    "line": node.lineno,
                    "rule": "py-subprocess-no-window",
                    "message": f"{func_label}() missing creationflags / CREATE_NO_WINDOW",
                }
            )

    violations.sort(key=lambda v: (v["line"], v["rule"]))
    return violations


def lint_powershell_text(text: str, filename: str) -> list[dict[str, Any]]:
    violations: list[dict[str, Any]] = []
    lines = text.splitlines()
    in_block_comment = False

    for idx, raw_line in enumerate(lines, start=1):
        stripped = raw_line.strip()
        if in_block_comment:
            if "#>" in stripped:
                in_block_comment = False
            continue
        if stripped.startswith("<#"):
            if "#>" not in stripped[2:]:
                in_block_comment = True
            continue
        if not stripped or stripped.startswith("#"):
            continue

        # Strip trailing inline comment when preceded by whitespace (rough, avoids URL #)
        code = re.sub(r"\s+#.*$", "", raw_line)
        if not _RE_START_PROCESS.search(code):
            continue

        # Join backtick-continued lines for the check
        statement = code
        lookahead = idx
        while statement.rstrip().endswith("`") and lookahead < len(lines):
            next_line = lines[lookahead].strip()
            statement = statement.rstrip()[:-1] + " " + next_line
            lookahead += 1

        if not _RE_PS_HEADLESS.search(statement):
            violations.append(
                {
                    "file": filename,
                    "line": idx,
                    "rule": "ps-start-process-window",
                    "message": "Start-Process missing -WindowStyle Hidden or -NoNewWindow",
                }
            )

    return violations


def _strip_xml_comments_preserve_lines(text: str) -> str:
    return _RE_XML_COMMENT.sub(lambda m: "\n" * m.group(0).count("\n"), text)


def lint_definition_text(text: str, filename: str, *, is_xml: bool) -> list[dict[str, Any]]:
    violations: list[dict[str, Any]] = []
    cleaned = _strip_xml_comments_preserve_lines(text) if is_xml else text

    for idx, raw_line in enumerate(cleaned.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped:
            continue
        if stripped.startswith("#") or stripped.startswith("//"):
            continue

        if _RE_CONHOST.search(stripped) and not _RE_HEADLESS_FLAG.search(stripped):
            violations.append(
                {
                    "file": filename,
                    "line": idx,
                    "rule": "def-conhost-headless",
                    "message": "conhost invocation missing --headless",
                }
            )

        if _RE_PYTHON_EXE.search(stripped) and not _RE_PYTHONW.search(stripped) and not _RE_HEADLESS_FLAG.search(stripped):
            violations.append(
                {
                    "file": filename,
                    "line": idx,
                    "rule": "def-pythonw-missing",
                    "message": "python.exe invocation missing pythonw or --headless",
                }
            )

    return violations


def lint_file(path: Path) -> list[dict[str, Any]]:
    filename = str(path)
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return [
            {
                "file": filename,
                "line": 0,
                "rule": "read-error",
                "message": f"failed to read file: {exc}",
            }
        ]

    ext = path.suffix.lower()
    if ext in PY_EXTS:
        return lint_python_text(text, filename)
    if ext in PS_EXTS:
        return lint_powershell_text(text, filename)
    if ext == ".xml":
        return lint_definition_text(text, filename, is_xml=True)
    if ext == ".json":
        return lint_definition_text(text, filename, is_xml=False)
    return []


def evaluate(paths: list[Path]) -> dict[str, Any]:
    files, violations = _iter_files(paths)
    for f in files:
        violations.extend(lint_file(f))

    ok = len(violations) == 0
    return {
        "ok": ok,
        "exit_code": EXIT_OK if ok else EXIT_FAIL,
        "scanned_files": len(files),
        "violation_count": len(violations),
        "violations": violations,
    }


def _format_text(result: dict[str, Any]) -> str:
    lines: list[str] = []
    for v in result["violations"]:
        lines.append(f"{v['file']}:{v['line']}: [{v['rule']}] {v['message']}")
    if result["ok"]:
        lines.append(f"OK: {result['scanned_files']} file(s) scanned, 0 violations")
    else:
        lines.append(
            f"FAIL: {result['violation_count']} violation(s) in {result['scanned_files']} file(s) scanned"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="headless-lint",
        description="0-token linter for headless/no-window subprocess invocations.",
    )
    parser.add_argument("paths", nargs="+", type=Path, help="Files or directories to scan")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args(argv)

    result = evaluate(args.paths)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(_format_text(result))
    return int(result["exit_code"])


if __name__ == "__main__":
    sys.exit(main())
