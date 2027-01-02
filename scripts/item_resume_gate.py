#!/usr/bin/env python3
"""0-token, read-only resume gate using Item conditions and live health."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

EXIT_READY = 0
EXIT_BLOCKED = 2
EXIT_UNVERIFIED = 3
HTTP_TIMEOUT_SECONDS = 5


def _windows_no_console() -> dict[str, Any]:
    if sys.platform != "win32":
        return {}
    return {"creationflags": subprocess.CREATE_NO_WINDOW}


def read_item(item_id: str | None, fixture_path: str | None) -> dict[str, Any]:
    if fixture_path:
        raw = Path(fixture_path).read_text(encoding="utf-8")
    else:
        if item_id is None:
            raise ValueError("either --item or --item-fixture is required")
        proc = subprocess.run(
            ["orca", "bot", "item", "show", item_id, "--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            **_windows_no_console(),
        )
        if proc.returncode != 0:
            raise ValueError(proc.stderr.strip() or f"orca exited {proc.returncode}")
        raw = proc.stdout
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("Item response must be a JSON object")
    item = data.get("result", {}).get("item") if isinstance(data.get("result"), dict) else None
    if not isinstance(item, dict):
        item = data.get("item", data)
    if not isinstance(item, dict):
        raise ValueError("Item response does not contain an Item object")
    wait = item.get("wait")
    wait_text = wait.get("text") if isinstance(wait, dict) else None
    resume = item.get("resume_condition")
    done_means = item.get("doneMeans")
    return {
        "wait_text": wait_text if isinstance(wait_text, str) and wait_text.strip() else None,
        "resume_condition": resume if isinstance(resume, str) and resume.strip() else None,
        "done_means": done_means if isinstance(done_means, str) and done_means.strip() else None,
    }


def fetch_health(endpoint: str) -> tuple[dict[str, Any] | None, str | None]:
    url = endpoint.rstrip("/") + "/health"
    try:
        with urlopen(url, timeout=HTTP_TIMEOUT_SECONDS) as response:
            status = response.status
            raw = response.read()
    except HTTPError as exc:
        return None, f"health endpoint returned HTTP {exc.code}"
    except (URLError, TimeoutError, OSError) as exc:
        return None, f"health endpoint unavailable: {exc}"
    if status < 200 or status >= 300:
        return None, f"health endpoint returned HTTP {status}"
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"health response is malformed JSON: {exc}"
    if not isinstance(data, dict):
        return None, "health response must be a JSON object"
    missing = [key for key in ("active_requests", "queued_requests") if key not in data]
    if missing:
        return None, "health response missing " + ", ".join(missing)
    for key in ("active_requests", "queued_requests"):
        if not isinstance(data[key], int) or isinstance(data[key], bool) or data[key] < 0:
            return None, f"health field {key} must be a non-negative integer"
    state = {
        "active_requests": data["active_requests"],
        "queued_requests": data["queued_requests"],
        "queue_max_depth": data.get("queue_max_depth"),
        "queue_max_depth_meaning": "unknown" if data.get("queue_max_depth") == 0 else "reported",
    }
    return state, None


def inspect_markers(marker_dir: str) -> tuple[dict[str, Any], str | None]:
    root = Path(marker_dir)
    active: list[str] = []
    update = root / ".hermes-update-in-progress"
    if update.exists():
        active.append(update.name)
    paused = sorted(
        p.name
        for p in root.glob(".hermes-update-paused-gateways*.json")
        if p.exists() and not p.name.endswith((".retired", ".lock"))
    )
    active.extend(paused)
    restart = root / ".restart_pending.json"
    if restart.exists():
        active.append(restart.name)
    gateway_path = root / "gateway_state.json"
    gateway_state: Any = None
    restart_requested: Any = None
    if gateway_path.exists():
        try:
            gateway = json.loads(gateway_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            return {"active": active, "gateway_state": None, "restart_requested": None}, f"gateway_state.json is unreadable: {exc}"
        if not isinstance(gateway, dict):
            return {"active": active, "gateway_state": None, "restart_requested": None}, "gateway_state.json must be a JSON object"
        gateway_state = gateway.get("gateway_state")
        restart_requested = gateway.get("restart_requested")
    markers = {
        "active": active,
        "gateway_state": gateway_state,
        "restart_requested": restart_requested,
    }
    return markers, None


def evaluate(
    item_id: str,
    item_fields: dict[str, Any],
    health_state: dict[str, Any] | None,
    health_error: str | None,
    markers: dict[str, Any],
    marker_error: str | None,
    max_active: int,
    max_queued: int,
) -> tuple[str, str, Any]:
    resume_condition = item_fields.get("wait_text") or item_fields.get("resume_condition")
    done_means = item_fields.get("done_means")
    parsed = {"resume_condition": resume_condition, "done_means": done_means}
    if not resume_condition and not done_means:
        return "unverified", "Item has neither a resume condition nor doneMeans", parsed
    if health_error:
        return "unverified", health_error, parsed
    if marker_error:
        return "unverified", marker_error, parsed
    if markers.get("active") or markers.get("gateway_state") != "running" or markers.get("restart_requested") is True:
        return "blocked", "Hermes update, pause, restart, or gateway state blocks resume", parsed
    assert health_state is not None
    if health_state["active_requests"] > max_active:
        return "busy", f"active_requests exceeds --max-active ({health_state['active_requests']} > {max_active})", parsed
    if health_state["queued_requests"] > max_queued:
        return "busy", f"queued_requests exceeds --max-queued ({health_state['queued_requests']} > {max_queued})", parsed
    return "ready", "Item condition is present; health and Hermes gates pass", parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="item_resume_gate", description="0-token read-only Item resume gate")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--item", help="Item ID to read via orca bot item show")
    source.add_argument("--item-fixture", help="Path to a JSON Item fixture")
    parser.add_argument("--endpoint")
    parser.add_argument("--max-active", type=int)
    parser.add_argument("--max-queued", type=int)
    parser.add_argument("--marker-dir")
    parser.add_argument("--config", help="JSON file supplying endpoint, max_active, max_queued, marker_dir")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config: dict[str, Any] = {}
    if args.config:
        config = json.loads(Path(args.config).read_text(encoding="utf-8"))
        if not isinstance(config, dict):
            raise ValueError("--config must contain a JSON object")
    endpoint = args.endpoint or config.get("endpoint")
    max_active = args.max_active if args.max_active is not None else config.get("max_active")
    max_queued = args.max_queued if args.max_queued is not None else config.get("max_queued")
    marker_dir = args.marker_dir or config.get("marker_dir")
    if not isinstance(endpoint, str) or not endpoint:
        raise ValueError("--endpoint is required unless supplied by --config")
    if not isinstance(max_active, int) or isinstance(max_active, bool) or max_active < 0:
        raise ValueError("--max-active is required and must be a non-negative integer")
    if not isinstance(max_queued, int) or isinstance(max_queued, bool) or max_queued < 0:
        raise ValueError("--max-queued is required and must be a non-negative integer")
    if not isinstance(marker_dir, str) or not marker_dir:
        raise ValueError("--marker-dir is required unless supplied by --config")

    item_id = args.item or "fixture"
    item_fields: dict[str, Any] = {"wait_text": None, "resume_condition": None, "done_means": None}
    item_error = None
    try:
        item_fields = read_item(args.item, args.item_fixture)
        if args.item_fixture:
            fixture = json.loads(Path(args.item_fixture).read_text(encoding="utf-8"))
            item_id = str(fixture.get("item_id", fixture.get("id", "fixture"))) if isinstance(fixture, dict) else "fixture"
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        item_error = f"Item data unavailable: {exc}"
    health_state, health_error = fetch_health(endpoint)
    markers, marker_error = inspect_markers(marker_dir)
    if item_error:
        decision, reason, parsed = "unverified", item_error, {"resume_condition": None, "done_means": None}
    else:
        decision, reason, parsed = evaluate(item_id, item_fields, health_state, health_error, markers, marker_error, max_active, max_queued)
    result = {
        "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
        "item_id": item_id,
        "parsed_resume_condition": parsed,
        "health_state": health_state if health_state is not None else {"error": health_error},
        "markers": markers,
        "decision": decision,
        "reason": reason,
    }
    print(json.dumps(result, ensure_ascii=True, separators=(",", ":")))
    return {"ready": EXIT_READY, "blocked": EXIT_BLOCKED, "busy": EXIT_BLOCKED, "unverified": EXIT_UNVERIFIED}[decision]


if __name__ == "__main__":
    sys.exit(main())
