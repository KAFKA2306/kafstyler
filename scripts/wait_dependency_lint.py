#!/usr/bin/env python3
"""Read-only, 0-token lint for Waiting items with stale wake dependencies."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

EXIT_OK = 0
EXIT_REVIEW_REQUIRED = 2
ITEM_REF_RE = re.compile(r"^item:(\d+)$", re.IGNORECASE)
UUID_RE = re.compile(
    r"(?i)(?<![0-9a-f])([0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12})(?![0-9a-f])"
)
ISSUE_KINDS = {
    "canceled_dependency",
    "missing_automation",
    "unreadable_dependency",
    "no_linked_wake",
}


def _run_json(command: list[str]) -> Any:
    """Run an Orca read command without opening a console window."""
    kwargs: dict[str, Any] = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "check": False,
    }
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    completed = subprocess.run(command, **kwargs)
    if completed.returncode != 0:
        raise RuntimeError(
            f"command exited {completed.returncode}: {' '.join(command)}: "
            f"{completed.stderr.strip() or completed.stdout.strip()}"
        )
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"command returned invalid JSON: {' '.join(command)}: {exc}") from exc


def _unwrap(payload: Any, label: str) -> Any:
    if not isinstance(payload, dict):
        raise ValueError(f"{label} JSON must be an object")
    if payload.get("ok") is False:
        error = payload.get("error")
        raise ValueError(f"{label} request failed: {error}")
    return payload.get("result", payload)


def _items(payload: Any) -> list[dict[str, Any]]:
    result = _unwrap(payload, "items")
    rows = result.get("items") if isinstance(result, dict) else None
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError("items JSON must contain an items array of objects")
    return [row for row in rows if str(row.get("status", "")).lower() == "waiting"]


def _automations(payload: Any) -> set[str]:
    result = _unwrap(payload, "automations")
    rows = result.get("automations") if isinstance(result, dict) else None
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError("automations JSON must contain an automations array of objects")
    return {str(row["id"]).lower() for row in rows if isinstance(row.get("id"), str)}


def _refs(item: dict[str, Any]) -> tuple[list[str], list[str]]:
    automation_ids: list[str] = []
    dependency_ids: list[str] = []
    for link in item.get("links", []) if isinstance(item.get("links", []), list) else []:
        if not isinstance(link, dict) or not isinstance(link.get("ref"), str):
            continue
        kind, ref = link.get("kind"), link["ref"].strip()
        if kind == "automation":
            if link.get("active") is not False:
                automation_ids.append(ref)
        elif kind == "item":
            match = ITEM_REF_RE.fullmatch(ref)
            if match:
                dependency_ids.append(match.group(1))
    wait_text = item.get("wait", {}).get("text", "") if isinstance(item.get("wait"), dict) else ""
    if isinstance(wait_text, str):
        automation_ids.extend(match.group(1) for match in UUID_RE.finditer(wait_text))
    return list(dict.fromkeys(automation_ids)), list(dict.fromkeys(dependency_ids))


def _not_found(payload: Any) -> bool:
    if not isinstance(payload, dict):
        return False
    error = payload.get("error")
    text = json.dumps(error, ensure_ascii=False).lower()
    return any(phrase in text for phrase in ("not_found", "not found", "does not exist", "unknown item"))


def _dependency_status(payload: Any) -> tuple[str, str]:
    if _not_found(payload):
        return "missing", "linked dependency item was not found"
    result = _unwrap(payload, "dependency")
    candidates = [result]
    if isinstance(result, dict) and isinstance(result.get("item"), dict):
        candidates.insert(0, result["item"])
    for row in candidates:
        if isinstance(row, dict) and isinstance(row.get("status"), str):
            return row["status"].lower(), f"dependency status is {row['status']}"
    return "unreadable", "dependency response did not contain an item status"


def evaluate(
    items: list[dict[str, Any]],
    automation_ids: set[str],
    dependency_results: dict[str, tuple[str, str]],
    *,
    successor: str | None = None,
) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    for item in items:
        refs_automation, refs_items = _refs(item)
        issues: list[dict[str, Any]] = []
        for ref in refs_automation:
            if ref.lower() not in automation_ids:
                issues.append({"kind": "missing_automation", "ref": ref, "detail": "linked automation was not found"})
        for ref in refs_items:
            state, detail = dependency_results.get(ref, ("unreadable", "dependency status could not be read"))
            if state == "canceled":
                issue: dict[str, Any] = {"kind": "canceled_dependency", "ref": f"item:{ref}", "detail": detail}
                if successor:
                    issue["successor"] = successor
                issues.append(issue)
            elif state in {"missing", "unreadable"}:
                issues.append({"kind": "unreadable_dependency", "ref": f"item:{ref}", "detail": detail})
        if not refs_automation and not refs_items:
            issues.append({"kind": "no_linked_wake", "ref": None, "detail": "no linked item or automation wake reference"})
        results.append({
            "item_id": item.get("number", item.get("id")),
            "title": item.get("title", ""),
            "status": item.get("status", "waiting"),
            "issues": issues,
            "severity": "review_required" if issues else "ok",
        })
    review_count = sum(row["severity"] == "review_required" for row in results)
    return {"items": results, "item_count": len(results), "review_required_count": review_count,
            "exit_code": EXIT_REVIEW_REQUIRED if review_count else EXIT_OK}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="0-token read-only lint for stale Waiting dependencies.")
    parser.add_argument("--bot", default="kafstyler", help="Orca bot name (default: kafstyler).")
    parser.add_argument("--items-fixture", help="JSON fixture for `orca bot item list --status waiting --json`.")
    parser.add_argument("--automations-fixture", help="JSON fixture for `orca automations list --json`.")
    parser.add_argument("--deps-fixture", help="JSON object mapping dependency item number to an item response/status.")
    parser.add_argument("--successor", help="Optional successor reference metadata; does not change issue severity.")
    return parser


def _read_fixture(path: str) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.items_fixture:
            item_payload = _read_fixture(args.items_fixture)
        else:
            rows: list[dict[str, Any]] = []
            cursor: str | None = None
            while True:
                command = ["orca", "bot", "item", "list", "--bot", args.bot, "--status", "waiting", "--limit", "100", "--json"]
                if cursor:
                    command.extend(["--cursor", cursor])
                page = _unwrap(_run_json(command), "items")
                page_rows = page.get("items") if isinstance(page, dict) else None
                if not isinstance(page_rows, list):
                    raise ValueError("items JSON must contain an items array")
                rows.extend(page_rows)
                cursor = page.get("nextCursor")
                if not cursor:
                    break
            item_payload = {"result": {"items": rows}}
        automation_payload = _read_fixture(args.automations_fixture) if args.automations_fixture else _run_json(
            ["orca", "automations", "list", "--json"]
        )
        items = _items(item_payload)
        automation_ids = _automations(automation_payload)
        dep_fixtures = _read_fixture(args.deps_fixture) if args.deps_fixture else {}
        if not isinstance(dep_fixtures, dict):
            raise ValueError("dependency fixture must be an object keyed by item number")
        dependency_results: dict[str, tuple[str, str]] = {}
        for item in items:
            _, refs = _refs(item)
            for ref in refs:
                if ref in dependency_results:
                    continue
                if args.deps_fixture:
                    value = dep_fixtures.get(ref, dep_fixtures.get(f"item:{ref}"))
                    if value is None:
                        dependency_results[ref] = ("missing", "dependency item was absent from dependency fixture")
                    elif isinstance(value, str):
                        dependency_results[ref] = (value.lower(), f"dependency fixture status is {value}")
                    else:
                        dependency_results[ref] = _dependency_status(value)
                else:
                    try:
                        payload = _run_json(["orca", "bot", "item", "show", ref, "--json"])
                        dependency_results[ref] = _dependency_status(payload)
                    except (RuntimeError, ValueError) as exc:
                        dependency_results[ref] = ("unreadable", str(exc))
        result = evaluate(items, automation_ids, dependency_results, successor=args.successor)
    except (OSError, json.JSONDecodeError, RuntimeError, ValueError) as exc:
        result = {"items": [], "item_count": 0, "review_required_count": 0, "exit_code": EXIT_REVIEW_REQUIRED,
                  "error": str(exc)}
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return int(result["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
