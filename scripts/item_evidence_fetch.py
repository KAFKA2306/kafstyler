#!/usr/bin/env python3
"""Read full execution evidence linked to an Orca Item without rerunning it."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

EXIT_FAIL = 2
CLIP_MARKER_RE = re.compile(
    r"(?:oversized\s+(?:transcript\s+)?text\s+was\s+clipped|\.\.\.\s*\(truncated\)|…\s*\(truncated\)|(?:…|\.\.\.)\s*$)",
    re.IGNORECASE,
)


def _json_file(path: str) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _orca_json(args: list[str]) -> Any:
    result = subprocess.run(
        ["orca", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="strict",
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode:
        raise RuntimeError(f"orca {' '.join(args)} exited {result.returncode}: {result.stderr.strip()}")
    return json.loads(result.stdout)


def _unwrap(value: Any, key: str) -> Any:
    if not isinstance(value, dict) or value.get("ok") is not True:
        raise ValueError(f"invalid Orca {key} response")
    result = value.get("result")
    if not isinstance(result, dict):
        raise ValueError(f"missing result in Orca {key} response")
    return result.get(key, result)


def _refs(links: Any) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    refs: list[dict[str, str]] = []
    invalid: list[dict[str, str]] = []
    if not isinstance(links, list):
        return refs, [{"ref": "links", "status": "unreadable", "reason": "links is not a list"}]
    for link in links:
        if isinstance(link, str):
            kind, sep, ref = link.partition(":")
            if sep and kind and ref:
                refs.append({"kind": kind, "ref": ref})
            else:
                invalid.append({"ref": link, "status": "unreadable", "reason": "invalid link format"})
        elif isinstance(link, dict) and isinstance(link.get("kind"), str) and isinstance(link.get("ref"), str):
            refs.append({"kind": link["kind"], "ref": link["ref"]})
            if link["kind"] == "dispatch" and isinstance(link.get("latest"), str) and link["latest"] != link["ref"]:
                refs.append({"kind": "dispatch", "ref": link["latest"]})
        else:
            invalid.append({"ref": str(link), "status": "unreadable", "reason": "invalid link record"})
    return refs, invalid


def _dispatch_fixture(path: str, dispatch_id: str) -> Any:
    data = _json_file(path)
    if isinstance(data, list):
        for row in data:
            if isinstance(row, dict) and row.get("dispatchId", row.get("dispatch_id")) == dispatch_id:
                return row
    elif isinstance(data, dict):
        if dispatch_id in data:
            return data[dispatch_id]
        if data.get("dispatchId", data.get("dispatch_id")) == dispatch_id:
            return data
        result = data.get("result")
        if isinstance(result, dict) and result.get("dispatchId", result.get("dispatch_id")) == dispatch_id:
            return result
    raise KeyError(f"dispatch {dispatch_id} not found in fixture")


def _tail_text(value: Any, lines: int) -> str:
    result = value.get("result", {}) if isinstance(value, dict) else {}
    transcript = result.get("transcript", {}) if isinstance(result, dict) else {}
    messages = transcript.get("messages", []) if isinstance(transcript, dict) else []
    texts: list[str] = []
    for message in messages:
        if not isinstance(message, dict) or message.get("role") != "assistant":
            continue
        for block in message.get("blocks", []):
            if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str):
                texts.append(block["text"])
    return "\n".join("\n".join(texts).splitlines()[-lines:])


def _clip_reason(value: Any) -> str | None:
    if isinstance(value, dict):
        for key in ("clipped", "truncated"):
            if value.get(key) is True:
                return f"response {key} flag is true"
        for child in value.values():
            reason = _clip_reason(child)
            if reason:
                return reason
    elif isinstance(value, list):
        for child in value:
            reason = _clip_reason(child)
            if reason:
                return reason
    elif isinstance(value, str) and CLIP_MARKER_RE.search(value):
        return "Orca response contains a clipping or truncation marker"
    return None


def _read_transcript(read_orca: Any, dispatch_id: str) -> tuple[Any, str | None]:
    messages: list[Any] = []
    cursor: str | None = None
    seen_cursors: set[str] = set()
    while True:
        command = ["orchestration", "worker-read", "--dispatch", dispatch_id, "--limit", "100", "--json", "--full"]
        if cursor:
            command.extend(["--cursor", cursor])
        page = read_orca(command)
        if not isinstance(page, dict) or page.get("ok") is not True:
            raise RuntimeError("worker-read returned an unsuccessful Orca response")
        reason = _clip_reason(page)
        if reason:
            return {"result": {"transcript": {"messages": messages}}}, reason
        result = page.get("result", {}) if isinstance(page, dict) else {}
        transcript = result.get("transcript", {}) if isinstance(result, dict) else {}
        page_messages = transcript.get("messages", []) if isinstance(transcript, dict) else []
        if not isinstance(page_messages, list):
            return {"result": {"transcript": {"messages": messages}}}, "worker-read returned unreadable messages"
        messages.extend(page_messages)
        next_cursor = result.get("nextCursor") if isinstance(result, dict) else None
        limited = result.get("limited", False) if isinstance(result, dict) else False
        if not next_cursor:
            if limited:
                return {"result": {"transcript": {"messages": messages}}}, "worker-read was limited without a continuation cursor"
            break
        if not isinstance(next_cursor, str) or next_cursor in seen_cursors:
            return {"result": {"transcript": {"messages": messages}}}, "worker-read continuation cursor repeated or unreadable"
        seen_cursors.add(next_cursor)
        cursor = next_cursor
    return {"result": {"transcript": {"messages": messages}}}, None


def fetch(
    item_data: Any,
    *,
    dispatch_fixture: str | None = None,
    include_transcript_tail: int = 0,
    orca_reader: Any = None,
) -> dict[str, Any]:
    read_orca = orca_reader or _orca_json
    item = _unwrap(item_data, "item")
    if not isinstance(item, dict):
        raise ValueError("Item record is not an object")
    refs, missing = _refs(item.get("links"))
    dispatches: list[dict[str, Any]] = []
    prs: list[str] = []
    automations: list[str] = []
    files: list[str] = []
    urls: list[str] = []
    evidence_refs: list[dict[str, str]] = []

    for ref in refs:
        kind, value = ref["kind"], ref["ref"]
        evidence_refs.append(ref)
        if kind == "dispatch":
            try:
                raw = _dispatch_fixture(dispatch_fixture, value) if dispatch_fixture else read_orca(
                    ["orchestration", "worker-show", "--dispatch", value, "--json"]
                )
                record = raw.get("result", raw) if isinstance(raw, dict) else raw
                if not isinstance(record, dict) or record.get("ok") is False:
                    raise ValueError("dispatch response is unreadable")
                if isinstance(record.get("result"), dict):
                    record = record["result"]
                dispatch_id = record.get("dispatchId", record.get("dispatch_id", value))
                if dispatch_id != value:
                    raise ValueError("dispatch response ID mismatch")
                embedded = next((x for x in item.get("links", []) if isinstance(x, dict) and x.get("kind") == "dispatch" and x.get("ref") == value), {})
                if not embedded:
                    embedded = next((x for x in item.get("links", []) if isinstance(x, dict) and x.get("kind") == "dispatch" and x.get("latest") == value), {})
                linked_report = embedded.get("report") if isinstance(embedded, dict) else None
                linked_report = linked_report if isinstance(linked_report, dict) else {}
                report = record.get("report") if isinstance(record.get("report"), dict) else {}
                subject = report.get("subject") or linked_report.get("subject", "")
                body = report.get("body", "")
                status = "missing"
                reason = "authoritative non-empty report unavailable"
                clipped = _clip_reason(raw)
                if clipped:
                    status, reason = "truncated", clipped
                elif body:
                    clipped = _clip_reason(body)
                    if clipped:
                        status, reason = "truncated", clipped
                    elif isinstance(record.get("state"), str) and record.get("state"):
                        status = "ok"
                elif not dispatch_fixture or include_transcript_tail:
                    try:
                        transcript, transcript_error = _read_transcript(read_orca, value)
                    except (OSError, ValueError, KeyError, json.JSONDecodeError, RuntimeError) as exc:
                        status, reason = "unreadable", f"worker-read failed: {exc}"
                    else:
                        tail = _tail_text(transcript, include_transcript_tail or 100000)
                        if transcript_error:
                            status, reason = "truncated", transcript_error
                        elif tail and isinstance(record.get("state"), str) and record.get("state"):
                            body, status = tail, "ok"
                        elif not tail:
                            reason = "worker-read returned no assistant report text"
                dispatches.append({
                    "dispatch_id": value,
                    "state": record.get("state"),
                    "agent": record.get("agent", embedded.get("agent") or (record.get("provider", {}).get("id") if isinstance(record.get("provider"), dict) else None)),
                    "model": record.get("settings", {}).get("runtime", {}).get("model") if isinstance(record.get("settings"), dict) else None,
                    "task_id": record.get("taskId"),
                    "run_id": record.get("runId"),
                    "follow_up_of": record.get("followUpOf"),
                    "workspace": record.get("workspace"),
                    "report_subject": subject,
                    "report_body": body,
                    "status": status,
                })
                if status != "ok":
                    missing.append({"ref": f"dispatch:{value}", "status": status, "reason": reason})
            except (OSError, ValueError, KeyError, json.JSONDecodeError, RuntimeError) as exc:
                dispatches.append({"dispatch_id": value, "state": None, "agent": None, "model": None, "workspace": None, "report_subject": "", "report_body": "", "status": "unreadable"})
                missing.append({"ref": f"dispatch:{value}", "status": "unreadable", "reason": str(exc)})
        elif kind == "pr":
            prs.append(value)
        elif kind == "automation":
            automations.append(value)
        elif kind == "file":
            files.append(value)
        elif kind == "url":
            urls.append(value)
        else:
            missing.append({"ref": f"{kind}:{value}", "status": "unreadable", "reason": "unsupported evidence reference kind"})

    complete = bool(evidence_refs) and not missing and all(x["status"] == "ok" for x in dispatches)
    return {
        "item_id": item.get("number", item.get("id")),
        "title": item.get("title"),
        "status": item.get("status"),
        "evidence_refs": evidence_refs,
        "dispatches": dispatches,
        "prs": prs,
        "automations": automations,
        "files": files,
        "urls": urls,
        "missing_evidence": missing,
        "complete": complete,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Read-only full evidence lookup for an Orca Item.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--item", type=int)
    source.add_argument("--item-fixture")
    parser.add_argument("--bot", help="Unsupported by this Orca CLI's bot item show command.")
    parser.add_argument("--dispatch-fixture")
    parser.add_argument("--include-transcript-tail", type=int, default=0, metavar="LINES")
    return parser


def main(argv: list[str] | None = None, *, orca_reader=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    if args.include_transcript_tail < 0:
        raise SystemExit("--include-transcript-tail must be >= 0")
    if args.bot:
        raise SystemExit("--bot is unsupported by the installed `orca bot item show` CLI; Item numbers are global.")
    try:
        if args.item_fixture:
            raw_item = _json_file(args.item_fixture)
        else:
            command = ["bot", "item", "show", str(args.item), "--json"]
            raw_item = (orca_reader or _orca_json)(command)
        result = fetch(raw_item, dispatch_fixture=args.dispatch_fixture,
                       include_transcript_tail=args.include_transcript_tail, orca_reader=orca_reader)
    except (OSError, ValueError, KeyError, json.JSONDecodeError, RuntimeError) as exc:
        result = {"item_id": args.item, "title": None, "status": None, "evidence_refs": [], "dispatches": [], "prs": [], "automations": [], "files": [], "urls": [], "missing_evidence": [{"ref": "item", "status": "unreadable", "reason": str(exc)}], "complete": False}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["complete"] else EXIT_FAIL


if __name__ == "__main__":
    raise SystemExit(main())
