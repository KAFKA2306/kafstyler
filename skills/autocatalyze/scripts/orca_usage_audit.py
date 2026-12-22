#!/usr/bin/env -S uv run --no-project --managed-python --python 3.12
"""Aggregate local Codex and Orca usage metadata without saving session text."""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import hashlib
import html
import json
import os
from pathlib import Path
import re
import sqlite3
import sys

JST = timezone(timedelta(hours=9), "JST")
METRICS = (
    "input_tokens",
    "cached_input_tokens",
    "cache_write_input_tokens",
    "output_tokens",
    "reasoning_output_tokens",
    "total_tokens",
)


def _day(timestamp: str) -> str:
    value = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(JST).date().isoformat()


def _day_ms(ms: int | float) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).astimezone(JST).date().isoformat()


def _canonical_dir(raw: str | None) -> str:
    if not raw:
        return ""
    normalized = raw.replace("/", "\\").rstrip("\\")
    if len(normalized) >= 2 and normalized[1] == ":":
        return normalized.lower()
    return raw.rstrip("/")


def _resolve_model(value) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    if isinstance(value, dict):
        model_id = value.get("id") or value.get("modelID")
        provider = value.get("providerID") or value.get("provider")
        if model_id and provider:
            return f"{provider}/{model_id}"
        if model_id:
            return str(model_id)
    return None


def _open_sqlite_ro(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path.resolve().as_posix()}?mode=ro", uri=True, timeout=5)


def opencode_db_usage(path: Path) -> tuple[dict, dict, dict]:
    """Read-only per-message OpenCode SQLite aggregation without saving prompts or tool output."""
    if not path.is_file():
        return {}, {}, {"available": False, "path": str(path), "sessions": 0, "messages": 0, "tool_calls": 0}
    daily = defaultdict(lambda: {
        "messages": 0,
        "input_tokens": 0,
        "cached_input_tokens": 0,
        "cache_write_input_tokens": 0,
        "output_tokens": 0,
        "reasoning_output_tokens": 0,
        "total_tokens": 0,
        "cache_hit_ratio": None,
        "tool_calls": 0,
        "tool_errors": 0,
        "tools": {},
    })
    sessions: dict[str, dict] = {}
    tool_totals: dict[str, dict[str, int]] = {}
    msg_count = 0
    tool_count = 0
    tool_errors = 0
    con = _open_sqlite_ro(path)
    try:
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "session_v2" in tables:
            for sid, directory, model_raw, outcome in con.execute(
                "SELECT id, directory, model, idle_outcome FROM session_v2"
            ).fetchall():
                model_obj = None
                if isinstance(model_raw, str) and model_raw.startswith("{"):
                    try:
                        model_obj = json.loads(model_raw)
                    except json.JSONDecodeError:
                        model_obj = model_raw
                else:
                    model_obj = model_raw
                sessions[sid] = {
                    "session_id": sid,
                    "directory": _canonical_dir(directory),
                    "model": _resolve_model(model_obj),
                    "outcome": outcome,
                    "messages": 0,
                    "input_tokens": 0,
                    "cached_input_tokens": 0,
                    "cache_write_input_tokens": 0,
                    "output_tokens": 0,
                    "reasoning_output_tokens": 0,
                    "total_tokens": 0,
                    "first_ts_ms": None,
                    "last_ts_ms": None,
                }
        if "session_message" in tables:
            for sid, time_created, data_raw in con.execute(
                "SELECT session_id, time_created, data FROM session_message WHERE time_created IS NOT NULL AND data IS NOT NULL"
            ).fetchall():
                try:
                    data = json.loads(data_raw)
                except (TypeError, json.JSONDecodeError):  # TRUSTED: skip corrupt JSON row in external OpenCode SQLite telemetry
                    continue
                tokens = data.get("tokens") if isinstance(data, dict) else None
                if not isinstance(tokens, dict):
                    continue
                raw_in = int(tokens.get("input") or 0)
                raw_out = int(tokens.get("output") or 0)
                raw_reason = int(tokens.get("reasoning") or 0)
                cache = tokens.get("cache") if isinstance(tokens.get("cache"), dict) else {}
                c_read = int(cache.get("read") or 0)
                c_write = int(cache.get("write") or 0)
                total_tok = raw_in + c_read + c_write + raw_out + raw_reason
                day = _day_ms(time_created)
                row = daily[day]
                row["messages"] += 1
                row["input_tokens"] += raw_in
                row["cached_input_tokens"] += c_read
                row["cache_write_input_tokens"] += c_write
                row["output_tokens"] += raw_out
                row["reasoning_output_tokens"] += raw_reason
                row["total_tokens"] += total_tok
                msg_count += 1
                sess = sessions.setdefault(sid, {
                    "session_id": sid, "directory": "", "model": None, "outcome": None,
                    "messages": 0, "input_tokens": 0, "cached_input_tokens": 0,
                    "cache_write_input_tokens": 0, "output_tokens": 0,
                    "reasoning_output_tokens": 0, "total_tokens": 0,
                    "first_ts_ms": None, "last_ts_ms": None,
                })
                sess["messages"] += 1
                sess["input_tokens"] += raw_in
                sess["cached_input_tokens"] += c_read
                sess["cache_write_input_tokens"] += c_write
                sess["output_tokens"] += raw_out
                sess["reasoning_output_tokens"] += raw_reason
                sess["total_tokens"] += total_tok
                if sess["first_ts_ms"] is None or time_created < sess["first_ts_ms"]:
                    sess["first_ts_ms"] = time_created
                if sess["last_ts_ms"] is None or time_created > sess["last_ts_ms"]:
                    sess["last_ts_ms"] = time_created
                if not sess["model"]:
                    sess["model"] = _resolve_model(data.get("model"))
        if "session_part" in tables:
            for time_created, data_raw in con.execute(
                "SELECT time_created, data FROM session_part WHERE type='tool' AND time_created IS NOT NULL AND data IS NOT NULL"
            ).fetchall():
                try:
                    data = json.loads(data_raw)
                except (TypeError, json.JSONDecodeError):  # TRUSTED: skip corrupt JSON row in external OpenCode message telemetry
                    continue
                if not isinstance(data, dict):
                    continue
                raw_name = data.get("name") or data.get("tool")
                if not raw_name:
                    raise ValueError(f"session_part tool record missing name/tool: {data!r}")
                name = str(raw_name)
                state = data.get("state") if isinstance(data.get("state"), dict) else {}
                is_err = state.get("status") == "error"
                day = _day_ms(time_created)
                drow = daily[day]
                drow["tool_calls"] += 1
                trow = drow["tools"].setdefault(name, {"calls": 0, "errors": 0})
                trow["calls"] += 1
                g = tool_totals.setdefault(name, {"calls": 0, "errors": 0})
                g["calls"] += 1
                tool_count += 1
                if is_err:
                    drow["tool_errors"] += 1
                    trow["errors"] += 1
                    g["errors"] += 1
                    tool_errors += 1
    finally:
        con.close()

    for row in daily.values():
        denom = row["input_tokens"] + row["cached_input_tokens"]
        row["cache_hit_ratio"] = round(row["cached_input_tokens"] / denom, 4) if denom > 0 else None
    for sess in sessions.values():
        denom = sess["input_tokens"] + sess["cached_input_tokens"]
        sess["cache_hit_ratio"] = round(sess["cached_input_tokens"] / denom, 4) if denom > 0 else None

    check = {
        "available": True,
        "path": str(path),
        "sessions": len(sessions),
        "messages": msg_count,
        "tool_calls": tool_count,
        "tool_errors": tool_errors,
        "tools": tool_totals,
        "cache_formula": "cache_read / (input + cache_read); input is uncached in opencode.db",
    }
    return dict(sorted(daily.items())), {"sessions": list(sessions.values())}, check


_LOG_TS_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?Z?)\b")
_LOG_BUCKETS = (
    ("zdr_unavailable", re.compile(r"No audited ZDR\b.*providers|zdr.*unavailable", re.I)),
    ("sse_event_too_large", re.compile(r"Pending SSE event exceeded|SSE.*exceed", re.I)),
    ("cli_path_or_usage_error", re.compile(r"Program Files/Git/|MSYS|unknown option|usage:", re.I)),
    ("rate_limit", re.compile(r"\b429\b|rate.?limit|quota.?exhaust", re.I)),
    ("econnreset_or_net", re.compile(r"ECONNRESET|ETIMEDOUT|ENOTFOUND|socket hang up|fetch failed|50[234]\b", re.I)),
)


def opencode_log_errors(path: Path, *, since_hours: int | None = None) -> dict:
    """Classify ERROR/WARN lines from opencode.log into deterministic buckets without storing raw lines."""
    if not path.is_file():
        return {"available": False, "path": str(path), "total": 0, "buckets": {}}
    cutoff = None
    if since_hours is not None:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=since_hours)
    buckets = {name: 0 for name, _ in _LOG_BUCKETS}
    buckets["other"] = 0
    total = 0
    earliest = None
    latest = None
    with path.open(encoding="utf-8", errors="replace") as source:
        for line in source:
            if "ERROR" not in line and "WARN" not in line:
                continue
            ts_match = _LOG_TS_RE.search(line)
            ts_str = ts_match.group(1) if ts_match else None
            if cutoff is not None and ts_str:
                try:
                    dt = datetime.fromisoformat(ts_str.replace(" ", "T").replace("Z", "+00:00"))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    if dt < cutoff:
                        continue
                except ValueError:  # TRUSTED: skip unparseable external log timestamp while keeping valid rows
                    pass
            if ts_str:
                earliest = ts_str if earliest is None or ts_str < earliest else earliest
                latest = ts_str if latest is None or ts_str > latest else latest
            matched = False
            for name, pattern in _LOG_BUCKETS:
                if pattern.search(line):
                    buckets[name] += 1
                    matched = True
                    break
            if not matched:
                buckets["other"] += 1
            total += 1
    return {
        "available": True,
        "path": str(path),
        "total": total,
        "buckets": {k: v for k, v in buckets.items() if v > 0},
        "window": {"earliest": earliest, "latest": latest},
    }


def tool_output_stats(path: Path) -> dict:
    """Scan tool-output directory metadata only; never read file contents."""
    if not path.is_dir():
        return {"available": False, "path": str(path), "file_count": 0, "total_bytes": 0, "max_bytes": 0, "over_50kb_count": 0}
    count = 0
    total_bytes = 0
    max_bytes = 0
    over_50kb = 0
    threshold = 50 * 1024
    for entry in path.rglob("*"):
        if not entry.is_file():
            continue
        try:
            size = entry.stat().st_size
        except OSError:  # TRUSTED: skip transient unreadable external log file rotated during scan
            continue
        count += 1
        total_bytes += size
        if size > max_bytes:
            max_bytes = size
        if size > threshold:
            over_50kb += 1
    return {
        "available": True,
        "path": str(path),
        "file_count": count,
        "total_bytes": total_bytes,
        "max_bytes": max_bytes,
        "over_50kb_count": over_50kb,
    }


_PI_ERROR_BUCKETS = (
    ("local_queue_saturated", re.compile(r"queue_saturated", re.I)),
    ("local_gpu_vram_busy", re.compile(r"gpu_vram_busy", re.I)),
    ("local_server_down", re.compile(r"ECONNREFUSED|server is shutting down", re.I)),
    ("local_timeout", re.compile(r"Request timed out|operation was aborted|backend_stream_error", re.I)),
    ("socket_drop", re.compile(r"UND_ERR_SOCKET", re.I)),
)


def _classify_pi_error(message: str) -> str:
    for name, pattern in _PI_ERROR_BUCKETS:
        if pattern.search(message):
            return name
    return "other"


def pi_usage(path: Path) -> tuple[dict, dict]:
    """Read-only per-message Pi Agent JSONL parser; never reads auth.json or raw prompts."""
    sessions_dir = path / "sessions"
    if not sessions_dir.is_dir():
        return {}, {"available": path.exists(), "path": str(path), "schema": "sessions_missing", "files": 0, "messages": 0, "errors": 0, "error_buckets": {}, "malformed_lines": 0}
    daily = defaultdict(lambda: {
        "messages": 0,
        "input_tokens": 0,
        "cached_input_tokens": 0,
        "cache_write_input_tokens": 0,
        "output_tokens": 0,
        "reasoning_output_tokens": 0,
        "total_tokens": 0,
        "cost_total": 0.0,
        "cache_hit_ratio": None,
        "errors": 0,
        "error_buckets": {},
        "providers": {},
    })
    files_seen = 0
    total_msgs = 0
    total_errs = 0
    malformed = 0
    duplicate_records = 0
    seen: set[str] = set()
    global_err_buckets: dict[str, int] = {}
    pi_sessions: list[dict] = []
    for jsonl in sorted(sessions_dir.glob("*/*.jsonl")):
        if not jsonl.is_file():
            continue
        files_seen += 1
        s_in = 0
        s_cread = 0
        s_total = 0
        s_first_ms: float | None = None
        s_last_ms: float | None = None
        s_model: str | None = None
        with jsonl.open(encoding="utf-8", errors="replace") as source:
            for line in source:
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    malformed += 1
                    continue
                if not isinstance(record, dict) or record.get("type") != "message":
                    continue
                msg = record.get("message")
                if not isinstance(msg, dict):
                    continue
                dedup_id = msg.get("responseId") or record.get("id")
                if isinstance(dedup_id, str) and dedup_id.strip():
                    dedup_key = f"id:{dedup_id.strip()}"
                else:
                    dedup_key = "sha:" + hashlib.sha256(line.strip().encode("utf-8")).hexdigest()
                if dedup_key in seen:
                    duplicate_records += 1
                    continue
                seen.add(dedup_key)
                ts = msg.get("timestamp") or record.get("timestamp")
                ts_ms: float | None = None
                if isinstance(ts, (int, float)):
                    day = _day_ms(ts)
                    ts_ms = float(ts)
                elif isinstance(ts, str) and ts:
                    try:
                        day = _day(ts)
                        dt_val = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                        if dt_val.tzinfo is None:
                            dt_val = dt_val.replace(tzinfo=timezone.utc)
                        ts_ms = dt_val.timestamp() * 1000.0
                    except ValueError:  # TRUSTED: skip malformed ISO timestamp string in external CLI telemetry
                        continue
                else:
                    continue
                row = daily[day]
                usage = msg.get("usage")
                if isinstance(usage, dict):
                    raw_in = int(usage.get("input") or 0)
                    raw_out = int(usage.get("output") or 0)
                    c_read = int(usage.get("cacheRead") or 0)
                    c_write = int(usage.get("cacheWrite") or 0)
                    raw_reason = int(usage.get("reasoning") or 0)
                    tot = int(usage.get("totalTokens") or (raw_in + c_read + c_write + raw_out + raw_reason))
                    cost_obj = usage.get("cost") if isinstance(usage.get("cost"), dict) else {}
                    cost_val = float(cost_obj.get("total") or 0.0)
                    row["messages"] += 1
                    row["input_tokens"] += raw_in
                    row["cached_input_tokens"] += c_read
                    row["cache_write_input_tokens"] += c_write
                    row["output_tokens"] += raw_out
                    row["reasoning_output_tokens"] += raw_reason
                    row["total_tokens"] += tot
                    row["cost_total"] += cost_val
                    total_msgs += 1
                    s_in += raw_in
                    s_cread += c_read
                    s_total += tot
                    if ts_ms is not None:
                        s_first_ms = ts_ms if s_first_ms is None or ts_ms < s_first_ms else s_first_ms
                        s_last_ms = ts_ms if s_last_ms is None or ts_ms > s_last_ms else s_last_ms
                    prov = msg.get("provider")
                    model = msg.get("model")
                    if not prov or not model:
                        raise ValueError(f"pi usage record missing provider/model in {jsonl}: {msg!r}")
                    pm_key = f"{prov}/{model}"
                    if not s_model:
                        s_model = pm_key
                    pm = row["providers"].setdefault(pm_key, {"messages": 0, "total_tokens": 0})
                    pm["messages"] += 1
                    pm["total_tokens"] += tot
                if msg.get("isError") or msg.get("stopReason") == "error" or msg.get("errorMessage"):
                    bucket = _classify_pi_error(str(msg.get("errorMessage") or ""))
                    row["errors"] += 1
                    row["error_buckets"][bucket] = row["error_buckets"].get(bucket, 0) + 1
                    global_err_buckets[bucket] = global_err_buckets.get(bucket, 0) + 1
                    total_errs += 1
        if s_total > 0:
            denom = s_in + s_cread
            pi_sessions.append({
                "session_id": jsonl.stem,
                "label": f"{jsonl.parent.name}/{s_model}",
                "total_tokens": s_total,
                "cache_hit_ratio": round(s_cread / denom, 4) if denom > 0 else None,
                "first_ts_ms": s_first_ms,
                "last_ts_ms": s_last_ms,
            })
    for row in daily.values():
        denom = row["input_tokens"] + row["cached_input_tokens"]
        row["cache_hit_ratio"] = round(row["cached_input_tokens"] / denom, 4) if denom > 0 else None
    meta = {
        "available": True,
        "path": str(path),
        "schema": "jsonl_v1",
        "files": files_seen,
        "messages": total_msgs,
        "errors": total_errs,
        "error_buckets": global_err_buckets,
        "duplicate_records": duplicate_records,
        "malformed_lines": malformed,
        "cache_formula": "cacheRead / (input + cacheRead)",
        "sessions": pi_sessions,
    }
    return dict(sorted(daily.items())), meta


def pi_probe(path: Path) -> dict:
    """Backward-compatible wrapper returning Pi usage metadata."""
    _, meta = pi_usage(path)
    return meta


def codex_usage(paths: list[Path]) -> tuple[dict, dict]:
    """Return daily final cumulative usage, deduplicated by Codex session ID."""
    sessions: dict[str, dict] = {}
    missing = {"files": 0, "sessions_without_token_count": 0, "malformed_lines": 0, "duplicate_session_files": 0}
    for path in paths:
        if not path.is_file():
            continue
        missing["files"] += 1
        session_id = path.stem
        latest = None
        first_ts = None
        with path.open(encoding="utf-8") as source:
            for line in source:
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    missing["malformed_lines"] += 1
                    continue
                payload = record.get("payload")
                if not isinstance(payload, dict):
                    continue
                if record.get("type") == "session_meta":
                    session_id = payload.get("id") or session_id
                    if record.get("timestamp") and (first_ts is None or record["timestamp"] < first_ts):
                        first_ts = record["timestamp"]
                    continue
                if record.get("type") != "event_msg" or payload.get("type") != "token_count":
                    continue
                info = payload.get("info") or {}
                usage = info.get("total_token_usage")
                timestamp = record.get("timestamp")
                if isinstance(usage, dict) and timestamp:
                    if first_ts is None or timestamp < first_ts:
                        first_ts = timestamp
                    latest = (timestamp, usage)
        if latest is None:
            missing["sessions_without_token_count"] += 1
            continue
        timestamp, usage = latest
        row = {"day": _day(timestamp), "session_id": session_id, "first_timestamp": first_ts or timestamp}
        for metric in METRICS:
            row[metric] = usage.get(metric)
        # Repeated files for one run keep the latest timestamp, never sum cumulatives.
        previous = sessions.get(session_id)
        if previous is None or timestamp > previous["timestamp"]:
            if previous is not None:
                missing["duplicate_session_files"] += 1
            sessions[session_id] = {**row, "timestamp": timestamp}
        else:
            missing["duplicate_session_files"] += 1

    daily = defaultdict(lambda: {"runs": 0, "missing_metrics": [], **{metric: 0 for metric in METRICS}})
    formula = {"rows": 0, "total_equals_input_plus_output": 0, "total_equals_input_plus_output_plus_reasoning": 0}
    for row in sessions.values():
        day = daily[row["day"]]
        day["runs"] += 1
        for metric in METRICS:
            if isinstance(row[metric], int):
                day[metric] += row[metric]
            elif metric not in day["missing_metrics"]:
                day["missing_metrics"].append(metric)
        if all(isinstance(row[key], int) for key in ("input_tokens", "output_tokens", "reasoning_output_tokens", "total_tokens")):
            formula["rows"] += 1
            formula["total_equals_input_plus_output"] += row["total_tokens"] == row["input_tokens"] + row["output_tokens"]
            formula["total_equals_input_plus_output_plus_reasoning"] += row["total_tokens"] == row["input_tokens"] + row["output_tokens"] + row["reasoning_output_tokens"]
    missing["total_formula"] = formula
    missing["sessions"] = [
        {
            "session_id": row["session_id"],
            "label": "codex",
            "total_tokens": row.get("total_tokens") or 0,
            "cache_hit_ratio": (
                round(row["cached_input_tokens"] / row["input_tokens"], 4)
                if isinstance(row.get("cached_input_tokens"), int) and isinstance(row.get("input_tokens"), int) and row["input_tokens"] > 0
                else None
            ),
            "first_timestamp": row.get("first_timestamp"),
            "last_timestamp": row.get("timestamp"),
        }
        for row in sessions.values()
        if isinstance(row.get("total_tokens"), int)
    ]
    return dict(sorted(daily.items())), missing


def claude_usage(paths: list[Path]) -> tuple[dict, dict]:
    """Sum unique Claude assistant API usage events without retaining messages."""
    events = {}
    checks = {"files": 0, "events_without_usage": 0, "duplicate_event_ids": 0, "malformed_lines": 0}
    for path in paths:
        if not path.is_file():
            continue
        checks["files"] += 1
        with path.open(encoding="utf-8") as source:
            for ordinal, line in enumerate(source):
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    checks["malformed_lines"] += 1
                    continue
                message = record.get("message")
                usage = message.get("usage") if isinstance(message, dict) else None
                if not isinstance(usage, dict):
                    continue
                timestamp = record.get("timestamp")
                if not timestamp:
                    checks["events_without_usage"] += 1
                    continue
                session = record.get("sessionId") or record.get("session_id") or path.stem
                event_id = record.get("uuid") or record.get("requestId") or f"{session}:{timestamp}:{ordinal}"
                raw_input = usage.get("input_tokens")
                cache_read = usage.get("cache_read_input_tokens")
                cache_write = usage.get("cache_creation_input_tokens")
                output = usage.get("output_tokens")
                if not all(key in usage for key in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens")) or not all(isinstance(value, int) for value in (raw_input, cache_read, cache_write, output)):
                    checks["events_without_usage"] += 1
                    continue
                row = {
                    "day": _day(timestamp),
                    "input_tokens": raw_input + cache_read + cache_write,
                    "cached_input_tokens": cache_read,
                    "cache_write_input_tokens": cache_write,
                    "output_tokens": output,
                    "reasoning_output_tokens": None,
                    "total_tokens": raw_input + cache_read + cache_write + output,
                    "event_id": event_id,
                    "timestamp": timestamp,
                }
                if event_id in events:
                    checks["duplicate_event_ids"] += 1
                if event_id not in events or timestamp > events[event_id]["timestamp"]:
                    events[event_id] = row
    daily = defaultdict(lambda: {"events": 0, "missing_metrics": ["reasoning_output_tokens"], **{metric: 0 for metric in METRICS}})
    for row in events.values():
        target = daily[row["day"]]
        target["events"] += 1
        for metric in METRICS:
            if isinstance(row[metric], int):
                target[metric] += row[metric]
    return dict(sorted(daily.items())), checks


def orca_usage(path: Path) -> tuple[dict, dict]:
    if not path.is_file():
        return {}, {"available": False, "rows": 0, "total_consistent_rows": 0}
    document = json.loads(path.read_text(encoding="utf-8"))
    daily = defaultdict(lambda: {"rows": 0, "events": 0, "missing_metrics": [], **{metric: 0 for metric in METRICS}, "estimated_cost_usd": 0.0, "duplicate_candidates": []})
    groups = defaultdict(list)
    total_formula = {"rows": 0, "total_equals_input_plus_output": 0, "total_equals_input_plus_output_plus_reasoning": 0}
    for row in document.get("dailyAggregates", []):
        day = row.get("day")
        if not day:
            continue
        values = {
            "input_tokens": row.get("inputTokens"),
            "cached_input_tokens": row.get("cachedInputTokens"),
            "cache_write_input_tokens": row.get("cacheWriteInputTokens"),
            "output_tokens": row.get("outputTokens"),
            "reasoning_output_tokens": row.get("reasoningOutputTokens"),
            "total_tokens": row.get("totalTokens"),
        }
        target = daily[day]
        target["rows"] += 1
        target["events"] += row.get("eventCount", 0)
        for metric, value in values.items():
            if isinstance(value, int):
                target[metric] += value
            elif metric not in target["missing_metrics"]:
                target["missing_metrics"].append(metric)
        target["estimated_cost_usd"] += row.get("estimatedCostUsd") or 0.0
        model = row.get("model")
        if model:
            provider = model.split("/", 1)[0]
            provider_row = target.setdefault("providers", {}).setdefault(provider, {"rows": 0, "complete": True, **{metric: 0 for metric in METRICS}})
            provider_row["rows"] += 1
            for metric, value in values.items():
                if isinstance(value, int):
                    provider_row[metric] += value
                elif metric == "total_tokens":
                    provider_row["complete"] = False
        if all(isinstance(values[key], int) for key in ("input_tokens", "output_tokens", "reasoning_output_tokens", "total_tokens")):
            total_formula["rows"] += 1
            total_formula["total_equals_input_plus_output"] += values["input_tokens"] + values["output_tokens"] == values["total_tokens"]
            total_formula["total_equals_input_plus_output_plus_reasoning"] += values["input_tokens"] + values["output_tokens"] + values["reasoning_output_tokens"] == values["total_tokens"]
        groups[(day, row.get("model"), row.get("projectLabel"))].append(row)
    for (day, model, label), rows in groups.items():
        if len(rows) > 1:
            daily[day]["duplicate_candidates"].append({"model": model, "project": label, "rows": len(rows), "reason": "same day/model/project label; distinct aggregate rows, not confirmed duplicate runs"})
    return dict(sorted(daily.items())), {"available": True, **total_formula}


def quota_readings(path: Path) -> tuple[dict, dict]:
    """Keep provider quota percentages separate from token usage."""
    if not path.is_file():
        return {}, {"available": False, "points": 0}
    document = json.loads(path.read_text(encoding="utf-8"))
    daily = defaultdict(dict)
    points_count = 0
    for key, series in document.get("series", {}).items():
        parts = key.split("|")
        provider = parts[1] if len(parts) > 1 else "unknown"
        quota = parts[-1] if len(parts) > 2 else "unknown"
        for point in series.get("points", []):
            if len(point) < 2:
                continue
            timestamp, percent = point[0], point[1]
            day = datetime.fromtimestamp(timestamp, timezone.utc).astimezone(JST).date().isoformat()
            item = daily[day].setdefault(provider, {}).setdefault(
                quota,
                {"observations": 0, "latest_percent": None, "percent_semantics": "unverified", "timestamp": -1},
            )
            item["observations"] += 1
            points_count += 1
            if timestamp >= item["timestamp"]:
                item["timestamp"] = timestamp
                item["latest_percent"] = percent
    for providers in daily.values():
        for quotas in providers.values():
            for item in quotas.values():
                item.pop("timestamp", None)
    return dict(sorted(daily.items())), {"available": True, "points": points_count, "metric": "quota percentage, not token count"}


def bot_work(path: Path) -> tuple[dict, dict]:
    if not path.is_file():
        return {}, {"available": False, "rows": 0, "tokens": "missing"}
    result = defaultdict(lambda: {"work_items": 0, "by_bot_id": {}, "tokens": "missing"})
    connection = sqlite3.connect(f"file:{path.resolve().as_posix()}?mode=ro", uri=True)
    try:
        rows = connection.execute("SELECT bot_id, created_at FROM bot_work").fetchall()
    finally:
        connection.close()
    for bot_id, created_at in rows:
        day = datetime.fromtimestamp(created_at / 1000, timezone.utc).astimezone(JST).date().isoformat()
        result[day]["work_items"] += 1
        result[day]["by_bot_id"][bot_id] = result[day]["by_bot_id"].get(bot_id, 0) + 1
    return dict(sorted(result.items())), {"available": True, "rows": len(rows), "tokens": "missing from schema"}


def _span_hours_from_ms(first_ms: float | None, last_ms: float | None) -> float:
    if first_ms is None or last_ms is None or last_ms <= first_ms:
        return 0.0
    return round((last_ms - first_ms) / 3_600_000.0, 2)


def _iso_to_ms(value: str | None) -> float | None:
    if not value:
        return None
    try:
        dt_val = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt_val.tzinfo is None:
            dt_val = dt_val.replace(tzinfo=timezone.utc)
        return dt_val.timestamp() * 1000.0
    except ValueError:
        return None


def _short_id(raw: str | None) -> str:
    text = str(raw or "")
    return text[:12] if len(text) > 12 else text


def detect_stale_giant_sessions(
    opencode_sessions: list[dict],
    codex_sessions: list[dict],
    pi_sessions: list[dict],
    *,
    max_session_tokens: int = 20_000_000,
    max_session_hours: float = 24.0,
    limit: int = 15,
) -> list[dict]:
    """Identify oversized or long-lived sessions across OpenCode, Codex, and Pi without raw prompts."""
    flagged: list[dict] = []

    def _consider(source: str, label: str, session_id: str, total_tokens: int, cache_hit_ratio, age_hours: float):
        reasons = []
        if total_tokens >= max_session_tokens:
            reasons.append("over_token_budget")
        if age_hours >= max_session_hours:
            reasons.append("over_age_hours")
        if not reasons:
            return
        flagged.append({
            "source": source,
            "label": (label or source)[:80],
            "session_id_short": _short_id(session_id),
            "total_tokens": int(total_tokens),
            "cache_hit_ratio": cache_hit_ratio,
            "age_hours": round(age_hours, 2),
            "reason": reasons,
            "recommendation": "start_fresh_with_summary",
        })

    for s in opencode_sessions:
        label = Path(s.get("directory") or "").name or (s.get("model") or "opencode")
        age = _span_hours_from_ms(s.get("first_ts_ms"), s.get("last_ts_ms"))
        _consider("opencode", label, s.get("session_id", ""), int(s.get("total_tokens") or 0), s.get("cache_hit_ratio"), age)

    for s in codex_sessions:
        age = _span_hours_from_ms(_iso_to_ms(s.get("first_timestamp")), _iso_to_ms(s.get("last_timestamp")))
        _consider("codex", s.get("label") or "codex", s.get("session_id", ""), int(s.get("total_tokens") or 0), s.get("cache_hit_ratio"), age)

    for s in pi_sessions:
        age = _span_hours_from_ms(s.get("first_ts_ms"), s.get("last_ts_ms"))
        _consider("pi", s.get("label") or "pi", s.get("session_id", ""), int(s.get("total_tokens") or 0), s.get("cache_hit_ratio"), age)

    flagged.sort(key=lambda row: (-row["total_tokens"], -row["age_hours"], row["source"], row["session_id_short"]))
    return flagged[:limit]


_TIMEOUT_RE = re.compile(r"timeout|timed out|operation was aborted|ETIMEDOUT", re.I)
_LOCAL_PROVIDERS = ("local", "ollama", "lmstudio", "llamacpp", "llama-cpp", "vllm", "bonsai")
UNMEASURED_PARETO_AXES = ["task_quality", "wall_latency_p95"]


def parse_exclude_windows(raw_windows: list[str] | None) -> list[dict]:
    """Parse repeatable START_ISO..END_ISO windows into ms bounds."""
    parsed: list[dict] = []
    for raw in raw_windows or []:
        if ".." not in raw:
            raise ValueError(f"--exclude-window must be START_ISO..END_ISO: {raw}")
        start_s, end_s = raw.split("..", 1)
        start_ms = _iso_to_ms(start_s.strip())
        end_ms = _iso_to_ms(end_s.strip())
        if start_ms is None or end_ms is None or end_ms < start_ms:
            raise ValueError(f"Invalid --exclude-window range: {raw}")
        parsed.append({
            "window": raw,
            "start": start_s.strip(),
            "end": end_s.strip(),
            "start_ms": start_ms,
            "end_ms": end_ms,
            "excluded_records": 0,
        })
    return parsed


def _is_excluded_ms(ts_ms: float | None, windows: list[dict]) -> bool:
    if ts_ms is None or not windows:
        return False
    for w in windows:
        if w["start_ms"] <= ts_ms <= w["end_ms"]:
            w["excluded_records"] += 1
            return True
    return False


def _split_provider_model(raw: str | None) -> tuple[str, str]:
    if not raw or not str(raw).strip():
        raise ValueError(f"missing provider/model string: {raw!r}")
    text = str(raw).strip()
    if "/" not in text:
        raise ValueError(f"expected 'provider/model' format, got: {text!r}")
    prov, model = text.split("/", 1)
    prov, model = prov.strip(), model.strip()
    if not prov or not model:
        raise ValueError(f"empty provider or model in: {text!r}")
    return (prov, model)


def _classify_cost_group(provider: str, estimated_cost_usd: float | None, cost_per_1m_tokens: float | None) -> str:
    prov_l = (provider or "").lower()
    if any(tok in prov_l for tok in _LOCAL_PROVIDERS) and (estimated_cost_usd is None or estimated_cost_usd == 0.0):
        return "local_zero_cost"
    if cost_per_1m_tokens is not None and cost_per_1m_tokens > 0:
        return "cloud_priced"
    return "subscription_or_unpriced"


def compute_pareto_frontier(rows: list[dict], *, min_samples: int = 10) -> list[dict]:
    """Compute non-dominated models strictly within each cost_group on measured axes only."""
    by_group: dict[str, list[dict]] = defaultdict(list)
    output: list[dict] = []
    for row in rows:
        item = dict(row)
        item["unmeasured_axes"] = list(UNMEASURED_PARETO_AXES)
        item["dominated_by"] = []
        if item.get("records", 0) < min_samples:
            item["dominates_status"] = "insufficient_samples"
            output.append(item)
        else:
            by_group[item["cost_group"]].append(item)

    def _dominates(a: dict, b: dict, cost_group: str) -> bool:
        comparable = 0
        strictly_better = 0
        # Higher cache_hit_ratio is better
        a_chr, b_chr = a.get("cache_hit_ratio"), b.get("cache_hit_ratio")
        if isinstance(a_chr, (int, float)) and isinstance(b_chr, (int, float)):
            comparable += 1
            if a_chr < b_chr:
                return False
            if a_chr > b_chr:
                strictly_better += 1
        # Lower actionable_error_rate is better
        a_err, b_err = a.get("actionable_error_rate"), b.get("actionable_error_rate")
        if isinstance(a_err, (int, float)) and isinstance(b_err, (int, float)):
            comparable += 1
            if a_err > b_err:
                return False
            if a_err < b_err:
                strictly_better += 1
        # Lower cost_per_1m_tokens is better ONLY within cloud_priced
        if cost_group == "cloud_priced":
            a_cost, b_cost = a.get("cost_per_1m_tokens"), b.get("cost_per_1m_tokens")
            if isinstance(a_cost, (int, float)) and isinstance(b_cost, (int, float)):
                comparable += 1
                if a_cost > b_cost:
                    return False
                if a_cost < b_cost:
                    strictly_better += 1
        return comparable > 0 and strictly_better > 0

    for group, group_rows in by_group.items():
        for b in group_rows:
            dominators = [
                f"{a['source']}:{a['provider']}/{a['model']}"
                for a in group_rows
                if a is not b and _dominates(a, b, group)
            ]
            if dominators:
                b["dominates_status"] = "dominated"
                b["dominated_by"] = sorted(dominators)
            else:
                b["dominates_status"] = "frontier"
                b["dominated_by"] = []
            output.append(b)

    status_order = {"frontier": 0, "dominated": 1, "insufficient_samples": 2}
    output.sort(key=lambda r: (r["cost_group"], status_order.get(r["dominates_status"], 9), -r["records"], r["provider"], r["model"]))
    return output


def collect_pareto_metrics(
    codex_paths: list[Path],
    opencode_db: Path | None,
    pi_root: Path | None,
    *,
    exclude_windows: list[str] | None = None,
    min_samples: int = 10,
) -> dict:
    """Aggregate per-(source, provider, model) history for Pareto allocation without raw prompts."""
    windows = parse_exclude_windows(exclude_windows)
    buckets: dict[tuple[str, str, str], dict] = {}

    def _bucket(source: str, provider: str, model: str) -> dict:
        key = (source, provider, model)
        if key not in buckets:
            buckets[key] = {
                "source": source,
                "provider": provider,
                "model": model,
                "records": 0,
                "input_tokens": 0,
                "cached_input_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "_cost_seen": False,
                "_cost_sum": 0.0,
                "actionable_errors": 0,
                "timeout_count": 0,
            }
        return buckets[key]

    # 1. OpenCode DB
    if opencode_db and opencode_db.is_file():
        con = _open_sqlite_ro(opencode_db)
        try:
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            sess_models: dict[str, str | None] = {}
            if "session_v2" in tables:
                for sid, model_raw in con.execute("SELECT id, model FROM session_v2").fetchall():
                    if isinstance(model_raw, str) and model_raw.startswith("{"):
                        try:
                            model_raw = json.loads(model_raw)
                        except json.JSONDecodeError:  # TRUSTED: leave non-JSON model identifier string as raw string value
                            pass
                    sess_models[sid] = _resolve_model(model_raw)
            if "session_message" in tables:
                for sid, time_created, data_raw in con.execute(
                    "SELECT session_id, time_created, data FROM session_message WHERE time_created IS NOT NULL AND data IS NOT NULL"
                ).fetchall():
                    if _is_excluded_ms(float(time_created), windows):
                        continue
                    try:
                        data = json.loads(data_raw)
                    except (TypeError, json.JSONDecodeError):  # TRUSTED: skip corrupt JSON row in external OpenCode part telemetry
                        continue
                    if not isinstance(data, dict):
                        continue
                    tokens = data.get("tokens")
                    if not isinstance(tokens, dict):
                        continue
                    raw_in = int(tokens.get("input") or 0)
                    raw_out = int(tokens.get("output") or 0)
                    raw_reason = int(tokens.get("reasoning") or 0)
                    cache = tokens.get("cache") if isinstance(tokens.get("cache"), dict) else {}
                    c_read = int(cache.get("read") or 0)
                    c_write = int(cache.get("write") or 0)
                    total_tok = raw_in + c_read + c_write + raw_out + raw_reason
                    resolved = _resolve_model(data.get("model")) or sess_models.get(sid)
                    provider, model = _split_provider_model(resolved)
                    b = _bucket("opencode_db", provider, model)
                    b["records"] += 1
                    b["input_tokens"] += raw_in
                    b["cached_input_tokens"] += c_read
                    b["output_tokens"] += raw_out
                    b["total_tokens"] += total_tok
                    cost_raw = data.get("cost")
                    if isinstance(cost_raw, (int, float)) and not isinstance(cost_raw, bool):
                        b["_cost_seen"] = True
                        b["_cost_sum"] += float(cost_raw)
                    elif isinstance(cost_raw, dict) and isinstance(cost_raw.get("total"), (int, float)):
                        b["_cost_seen"] = True
                        b["_cost_sum"] += float(cost_raw["total"])
                    err = data.get("error")
                    if err:
                        err_text = json.dumps(err, ensure_ascii=False) if not isinstance(err, str) else err
                        if err_text.strip():
                            b["actionable_errors"] += 1
                            if _TIMEOUT_RE.search(err_text):
                                b["timeout_count"] += 1
        finally:
            con.close()

    # 2. Codex JSONL (final cumulative per session ID)
    codex_sessions: dict[str, dict] = {}
    for path in codex_paths:
        if not path.is_file():
            continue
        session_id = path.stem
        provider = "openai"
        model = "unknown"
        latest = None
        with path.open(encoding="utf-8", errors="replace") as source:
            for line in source:
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:  # TRUSTED: skip truncated JSONL line in external Codex session log
                    continue
                payload = record.get("payload")
                if not isinstance(payload, dict):
                    continue
                if record.get("type") == "session_meta":
                    session_id = payload.get("id") or session_id
                    if isinstance(payload.get("model_provider"), str) and payload["model_provider"].strip():
                        provider = payload["model_provider"].strip()
                    if isinstance(payload.get("model"), str) and payload["model"].strip():
                        model = payload["model"].strip()
                    continue
                if record.get("type") == "turn_context":
                    if isinstance(payload.get("model"), str) and payload["model"].strip():
                        model = payload["model"].strip()
                    continue
                if record.get("type") == "event_msg" and payload.get("type") == "token_count":
                    usage = (payload.get("info") or {}).get("total_token_usage")
                    ts = record.get("timestamp")
                    if isinstance(usage, dict) and ts:
                        latest = (ts, usage)
        if latest is None:
            continue
        ts, usage = latest
        prev = codex_sessions.get(session_id)
        if prev is None or ts > prev["ts"]:
            codex_sessions[session_id] = {"ts": ts, "usage": usage, "provider": provider, "model": model}
    for row in codex_sessions.values():
        if _is_excluded_ms(_iso_to_ms(row["ts"]), windows):
            continue
        u = row["usage"]
        b = _bucket("codex", row["provider"], row["model"])
        b["records"] += 1
        b["input_tokens"] += int(u.get("input_tokens") or 0)
        b["cached_input_tokens"] += int(u.get("cached_input_tokens") or 0)
        b["output_tokens"] += int(u.get("output_tokens") or 0)
        b["total_tokens"] += int(u.get("total_tokens") or 0)

    # 3. Pi Agent JSONL (deduped)
    if pi_root and (pi_root / "sessions").is_dir():
        seen: set[str] = set()
        for jsonl in sorted((pi_root / "sessions").glob("*/*.jsonl")):
            if not jsonl.is_file():
                continue
            with jsonl.open(encoding="utf-8", errors="replace") as source:
                for line in source:
                    try:
                        record = json.loads(line)
                    except json.JSONDecodeError:  # TRUSTED: skip truncated JSONL line in external Pi session log
                        continue
                    if not isinstance(record, dict) or record.get("type") != "message":
                        continue
                    msg = record.get("message")
                    if not isinstance(msg, dict):
                        continue
                    dedup_id = msg.get("responseId") or record.get("id")
                    if isinstance(dedup_id, str) and dedup_id.strip():
                        dedup_key = f"id:{dedup_id.strip()}"
                    else:
                        dedup_key = "sha:" + hashlib.sha256(line.strip().encode("utf-8")).hexdigest()
                    if dedup_key in seen:
                        continue
                    seen.add(dedup_key)
                    ts = msg.get("timestamp") or record.get("timestamp")
                    if isinstance(ts, (int, float)):
                        ts_ms = float(ts)
                    elif isinstance(ts, str):
                        ts_ms = _iso_to_ms(ts)
                    else:
                        continue
                    if _is_excluded_ms(ts_ms, windows):
                        continue
                    usage = msg.get("usage")
                    err_msg = str(msg.get("errorMessage") or "").strip()
                    if not isinstance(usage, dict) and not err_msg:
                        continue
                    provider = str(msg["provider"]).strip()
                    model = str(msg["model"]).strip()
                    if not provider or not model:
                        raise ValueError(f"pi pareto record missing provider/model in {jsonl}: {msg!r}")
                    b = _bucket("pi", provider, model)
                    b["records"] += 1
                    if isinstance(usage, dict):
                        raw_in = int(usage.get("input") or 0)
                        raw_out = int(usage.get("output") or 0)
                        c_read = int(usage.get("cacheRead") or 0)
                        c_write = int(usage.get("cacheWrite") or 0)
                        raw_reason = int(usage.get("reasoning") or 0)
                        tot = int(usage.get("totalTokens") or (raw_in + c_read + c_write + raw_out + raw_reason))
                        b["input_tokens"] += raw_in
                        b["cached_input_tokens"] += c_read
                        b["output_tokens"] += raw_out
                        b["total_tokens"] += tot
                        cost_obj = usage.get("cost") if isinstance(usage.get("cost"), dict) else {}
                        if isinstance(cost_obj.get("total"), (int, float)):
                            b["_cost_seen"] = True
                            b["_cost_sum"] += float(cost_obj["total"])
                    # Empty errorMessage Pi noise is explicitly excluded from actionable_errors.
                    if err_msg:
                        b["actionable_errors"] += 1
                        if _TIMEOUT_RE.search(err_msg):
                            b["timeout_count"] += 1

    rows: list[dict] = []
    for b in buckets.values():
        # Codex input_tokens already includes cached_input_tokens; OpenCode DB and Pi exclude them.
        if b["source"] == "codex":
            denom = b["input_tokens"]
        else:
            denom = b["input_tokens"] + b["cached_input_tokens"]
        cache_hit_ratio = round(b["cached_input_tokens"] / denom, 4) if denom > 0 else None
        est_cost = round(b["_cost_sum"], 6) if b["_cost_seen"] else None
        cost_per_1m = round(b["_cost_sum"] * 1_000_000 / b["total_tokens"], 4) if (b["_cost_seen"] and b["total_tokens"] > 0) else None
        err_rate = round(b["actionable_errors"] / b["records"], 4) if b["records"] > 0 else None
        cost_group = _classify_cost_group(b["provider"], est_cost, cost_per_1m)
        rows.append({
            "source": b["source"],
            "provider": b["provider"],
            "model": b["model"],
            "cost_group": cost_group,
            "records": b["records"],
            "total_tokens": b["total_tokens"],
            "input_tokens": b["input_tokens"],
            "cached_input_tokens": b["cached_input_tokens"],
            "output_tokens": b["output_tokens"],
            "cache_hit_ratio": cache_hit_ratio,
            "estimated_cost_usd": est_cost,
            "cost_per_1m_tokens": cost_per_1m,
            "actionable_errors": b["actionable_errors"],
            "actionable_error_rate": err_rate,
            "timeout_count": b["timeout_count"],
        })

    models = compute_pareto_frontier(rows, min_samples=min_samples)
    return {
        "min_pareto_samples": min_samples,
        "unmeasured_axes": list(UNMEASURED_PARETO_AXES),
        "excluded_windows": [
            {"window": w["window"], "start": w["start"], "end": w["end"], "excluded_records": w["excluded_records"]}
            for w in windows
        ],
        "models": models,
        "frontier_count": sum(1 for m in models if m["dominates_status"] == "frontier"),
        "dominated_count": sum(1 for m in models if m["dominates_status"] == "dominated"),
        "insufficient_samples_count": sum(1 for m in models if m["dominates_status"] == "insufficient_samples"),
    }


def aggregate(
    codex_paths: list[Path],
    orca_path: Path,
    bot_db: Path,
    quota_path: Path | None = None,
    claude_paths: list[Path] | None = None,
    opencode_db: Path | None = None,
    opencode_log: Path | None = None,
    opencode_tool_output: Path | None = None,
    pi_root: Path | None = None,
    max_session_tokens: int = 20_000_000,
    max_session_hours: float = 24.0,
) -> dict:
    codex, codex_missing = codex_usage(codex_paths)
    claude, claude_check = claude_usage(claude_paths or [])
    orca, orca_check = orca_usage(orca_path)
    bots, bot_check = bot_work(bot_db)
    quota, quota_check = quota_readings(quota_path) if quota_path else ({}, {"available": False, "points": 0})
    oc_daily, oc_meta, oc_check = opencode_db_usage(opencode_db) if opencode_db else ({}, {}, {"available": False})
    oc_log = opencode_log_errors(opencode_log) if opencode_log else {"available": False, "total": 0, "buckets": {}}
    oc_out = tool_output_stats(opencode_tool_output) if opencode_tool_output else {"available": False, "file_count": 0, "total_bytes": 0, "max_bytes": 0, "over_50kb_count": 0}
    pi_daily, pi = pi_usage(pi_root) if pi_root else ({}, {"available": False, "schema": "sessions_missing", "files": 0, "messages": 0, "errors": 0, "error_buckets": {}, "sessions": []})
    stale_giant = detect_stale_giant_sessions(
        oc_meta.get("sessions", []),
        codex_missing.get("sessions", []),
        pi.get("sessions", []),
        max_session_tokens=max_session_tokens,
        max_session_hours=max_session_hours,
    )
    pi_public = {k: v for k, v in pi.items() if k != "sessions"}
    codex_check_public = {k: v for k, v in codex_missing.items() if k != "sessions"}
    days = sorted(set(codex) | set(claude) | set(orca) | set(bots) | set(quota) | set(oc_daily) | set(pi_daily))
    return {
        "timezone": "Asia/Tokyo",
        "method": "Codex token_count uses final cumulative usage once per session ID; Claude totals sum input, cache-read, cache-create, and output fields per unique message ID; OpenCode DB aggregates per-message tokens by JST message timestamp with cache_hit_ratio = cache_read / (input + cache_read); Pi Agent aggregates per-message JSONL tokens by JST timestamp; Orca aggregates have no run ID and are summed by row; bot-work rows contain no token usage.",
        "unavailable_metrics": ["communication bytes", "per-bot token usage from bot-work", "token usage for providers absent from Codex, Claude, OpenCode DB, Pi Agent, and Orca usage sources"],
        "daily": {
            day: {
                "codex": codex.get(day, {"runs": 0, "tokens": "missing"}),
                "claude": claude.get(day, {"events": 0, "tokens": "missing"}),
                "opencode_db": oc_daily.get(day, {"messages": 0, "tokens": "missing"}),
                "pi": pi_daily.get(day, {"messages": 0, "tokens": "missing"}),
                "orca": orca.get(day, {"rows": 0, "tokens": "missing"}),
                "bot_work": bots.get(day, {"work_items": 0, "tokens": "missing"}),
                "quota_readings": quota.get(day, {}),
            }
            for day in days
        },
        "duplicate_candidates": {day: orca.get(day, {}).get("duplicate_candidates", []) for day in days if orca.get(day, {}).get("duplicate_candidates")},
        "opencode_sessions_count": len(oc_meta.get("sessions", [])),
        "opencode_log": oc_log,
        "opencode_tool_output": oc_out,
        "pi_agent": pi_public,
        "stale_giant_sessions": stale_giant,
        "source_checks": {
            "codex": codex_check_public,
            "claude": claude_check,
            "opencode_db": oc_check,
            "orca_total_formula": orca_check,
            "bot_work": bot_check,
            "quota_readings": quota_check,
        },
    }


def compare_reports(before: dict, after: dict) -> dict:
    """Compare recorded token totals; missing values are never treated as zero."""
    result = {}
    dates = sorted(set(before.get("daily", {})) | set(after.get("daily", {})))
    for day in dates:
        prior = before.get("daily", {}).get(day, {})
        current = after.get("daily", {}).get(day, {})
        prior_codex, current_codex = prior.get("codex", {}), current.get("codex", {})
        prior_usage = {"codex": prior_codex.get("total_tokens") if "total_tokens" not in prior_codex.get("missing_metrics", []) else None}
        current_usage = {"codex": current_codex.get("total_tokens") if "total_tokens" not in current_codex.get("missing_metrics", []) else None}
        prior_claude, current_claude = prior.get("claude", {}), current.get("claude", {})
        prior_usage["claude"] = prior_claude.get("total_tokens") if prior_claude.get("events") and isinstance(prior_claude.get("total_tokens"), int) else None
        current_usage["claude"] = current_claude.get("total_tokens") if current_claude.get("events") and isinstance(current_claude.get("total_tokens"), int) else None
        for provider, row in prior.get("orca", {}).get("providers", {}).items():
            prior_usage[provider] = row.get("total_tokens") if row.get("complete", True) else None
        for provider, row in current.get("orca", {}).get("providers", {}).items():
            current_usage[provider] = row.get("total_tokens") if row.get("complete", True) else None
        providers = {}
        for provider in sorted(set(prior_usage) | set(current_usage)):
            old, new = prior_usage.get(provider), current_usage.get(provider)
            if not isinstance(old, int) or not isinstance(new, int):
                providers[provider] = {"status": "missing", "before_tokens": old, "after_tokens": new, "reduction_percent": None}
                continue
            change = old - new
            percent = (change * 100 / old) if old else None
            providers[provider] = {"status": "reduction" if change > 0 else "increase" if change < 0 else "unchanged", "before_tokens": old, "after_tokens": new, "change_tokens": change, "reduction_percent": percent}
        result[day] = providers
    return result


def compact_report(report: dict) -> dict:
    """Keep per-day totals, missingness and anomalies while omitting source detail."""
    days = {}
    codex_checks = report["source_checks"]["codex"]
    claude_checks = report["source_checks"]["claude"]
    orca_checks = report["source_checks"]["orca_total_formula"]
    for day, sources in report["daily"].items():
        missing = list(report["unavailable_metrics"])
        anomalies = []
        codex = sources["codex"]
        if codex.get("tokens") == "missing":
            missing.append("Codex token_count")
        if codex.get("missing_metrics"):
            missing.append("Codex metrics: " + ", ".join(codex["missing_metrics"]))
        claude = sources.get("claude", {"tokens": "missing"})
        if claude.get("tokens") == "missing":
            missing.append("Claude usage events")
        if claude.get("missing_metrics"):
            missing.append("Claude metrics: " + ", ".join(claude["missing_metrics"]))
        if claude_checks["malformed_lines"]:
            anomalies.append({"kind": "malformed_claude_lines", "count": claude_checks["malformed_lines"]})
        if claude_checks["duplicate_event_ids"]:
            anomalies.append({"kind": "deduplicated_claude_event_ids", "count": claude_checks["duplicate_event_ids"]})
        if claude_checks["events_without_usage"]:
            anomalies.append({"kind": "claude_usage_event_missing_fields", "count": claude_checks["events_without_usage"]})
        if codex_checks["malformed_lines"]:
            anomalies.append({"kind": "malformed_codex_lines", "count": codex_checks["malformed_lines"]})
        if codex_checks["sessions_without_token_count"]:
            anomalies.append({"kind": "codex_sessions_without_usage", "count": codex_checks["sessions_without_token_count"]})
        codex_formula = codex_checks.get("total_formula", {})
        if codex_formula.get("rows") and not codex_formula.get("total_equals_input_plus_output") and not codex_formula.get("total_equals_input_plus_output_plus_reasoning"):
            anomalies.append({"kind": "codex_total_formula_mismatch", "rows": codex_formula["rows"]})
        orca = sources["orca"]
        if orca.get("tokens") == "missing":
            missing.append("Orca usage aggregates")
        if orca.get("missing_metrics"):
            missing.append("Orca metrics: " + ", ".join(orca["missing_metrics"]))
        if orca.get("duplicate_candidates"):
            anomalies.extend({"kind": "duplicate_candidate", **item} for item in orca["duplicate_candidates"])
        if orca_checks.get("available") and orca_checks["rows"] != orca_checks["total_equals_input_plus_output_plus_reasoning"]:
            anomalies.append({"kind": "orca_total_formula_mismatch", "rows": orca_checks["rows"], "matching_rows": orca_checks["total_equals_input_plus_output_plus_reasoning"]})
        oc_day = sources.get("opencode_db", {"tokens": "missing"})
        if isinstance(oc_day.get("total_tokens"), int) and isinstance(orca.get("total_tokens"), int):
            delta = orca["total_tokens"] - oc_day["total_tokens"]
            if delta != 0:
                anomalies.append({
                    "kind": "orca_aggregate_vs_opencode_db_delta",
                    "orca_total_tokens": orca["total_tokens"],
                    "opencode_db_total_tokens": oc_day["total_tokens"],
                    "delta_tokens": delta,
                })
        bot = sources["bot_work"]
        if bot.get("tokens") == "missing":
            missing.append("bot-work token usage")
        quota = sources.get("quota_readings", {})
        if not quota:
            missing.append("provider quota percentage observations")
        stale_list = report.get("stale_giant_sessions", [])
        if stale_list:
            anomalies.append({
                "kind": "stale_giant_session",
                "count": len(stale_list),
                "max_tokens": max(s["total_tokens"] for s in stale_list),
                "max_age_hours": max(s["age_hours"] for s in stale_list),
            })
        days[day] = {
            "codex": {key: codex[key] for key in ("runs", *METRICS, "missing_metrics") if key in codex},
            "claude": {key: claude[key] for key in ("events", *METRICS, "missing_metrics") if key in claude},
            "opencode_db": oc_day,
            "pi": sources.get("pi", {"messages": 0, "tokens": "missing"}),
            "orca": {key: orca[key] for key in ("rows", "events", *METRICS, "missing_metrics", "estimated_cost_usd", "providers") if key in orca},
            "bot_work": {"work_items": bot.get("work_items", 0), "by_bot_id": bot.get("by_bot_id", {})},
            "quota_readings": quota,
            "missing": missing,
            "anomalies": anomalies,
        }
    compact = {
        "timezone": report["timezone"],
        "daily": days,
        "opencode_log": report.get("opencode_log", {}),
        "opencode_tool_output": report.get("opencode_tool_output", {}),
        "pi_agent": report.get("pi_agent", {}),
        "stale_giant_sessions": report.get("stale_giant_sessions", []),
    }
    if "comparison" in report:
        compact["comparison"] = report["comparison"]
    if "pareto" in report:
        compact["pareto"] = report["pareto"]
    return compact


def render_html_snapshot(report: dict) -> str:
    """Render a standalone single-file HTML snapshot with all dynamic values escaped."""
    esc = lambda v: html.escape(str(v), quote=True)
    rows_html = []
    for day, sources in sorted(report.get("daily", {}).items()):
        oc = sources.get("opencode_db", {})
        orca = sources.get("orca", {})
        oc_tot = oc.get("total_tokens", "—")
        orca_tot = orca.get("total_tokens", "—")
        delta = (orca_tot - oc_tot) if isinstance(orca_tot, int) and isinstance(oc_tot, int) else "—"
        ratio = oc.get("cache_hit_ratio")
        ratio_str = f"{ratio * 100:.1f}%" if isinstance(ratio, (int, float)) else "—"
        tcalls = oc.get("tool_calls", 0)
        terrs = oc.get("tool_errors", 0)
        rows_html.append(
            f"<tr><td>{esc(day)}</td><td>{esc(oc_tot)}</td><td>{esc(orca_tot)}</td>"
            f"<td>{esc(delta)}</td><td>{esc(ratio_str)}</td><td>{esc(tcalls)} ({esc(terrs)} err)</td></tr>"
        )
    oc_log = report.get("opencode_log", {})
    log_items = "".join(
        f"<li><strong>{esc(k)}</strong>: {esc(v)}</li>"
        for k, v in sorted(oc_log.get("buckets", {}).items())
    ) or "<li>No ERROR/WARN lines</li>"
    out = report.get("opencode_tool_output", {})
    pi = report.get("pi_agent", {})
    stale_rows = []
    for s in report.get("stale_giant_sessions", []):
        ratio = s.get("cache_hit_ratio")
        ratio_str = f"{ratio * 100:.1f}%" if isinstance(ratio, (int, float)) else "—"
        stale_rows.append(
            f"<tr><td>{esc(s.get('source', ''))}</td><td>{esc(s.get('label', ''))}</td>"
            f"<td>{esc(s.get('session_id_short', ''))}</td><td>{esc(s.get('total_tokens', 0))}</td>"
            f"<td>{esc(ratio_str)}</td><td>{esc(s.get('age_hours', 0))}h</td>"
            f"<td>{esc(', '.join(s.get('reason', [])))}</td></tr>"
        )
    pareto = report.get("pareto")
    pareto_section = ""
    if isinstance(pareto, dict):
        p_rows = []
        for m in pareto.get("models", []):
            chr_v = m.get("cache_hit_ratio")
            chr_s = f"{chr_v * 100:.1f}%" if isinstance(chr_v, (int, float)) else "—"
            er_v = m.get("actionable_error_rate")
            er_s = f"{er_v * 100:.2f}%" if isinstance(er_v, (int, float)) else "—"
            cp_v = m.get("cost_per_1m_tokens")
            cp_s = f"${cp_v:.4f}" if isinstance(cp_v, (int, float)) else "—"
            dom_by = ", ".join(m.get("dominated_by", [])) or "—"
            p_rows.append(
                f"<tr><td>{esc(m.get('cost_group', ''))}</td><td>{esc(m.get('source', ''))}</td>"
                f"<td>{esc(m.get('provider', ''))}/{esc(m.get('model', ''))}</td>"
                f"<td>{esc(m.get('records', 0))}</td><td>{esc(m.get('total_tokens', 0))}</td>"
                f"<td>{esc(chr_s)}</td><td>{esc(er_s)}</td><td>{esc(cp_s)}</td>"
                f"<td>{esc(m.get('dominates_status', ''))}</td><td>{esc(dom_by)}</td></tr>"
            )
        excl = pareto.get("excluded_windows", [])
        excl_html = (
            "<p class=\"muted\">Excluded windows: "
            + ", ".join(f"{esc(w.get('window', ''))} ({esc(w.get('excluded_records', 0))} records)" for w in excl)
            + "</p>"
            if excl
            else ""
        )
        unm = ", ".join(esc(x) for x in pareto.get("unmeasured_axes", UNMEASURED_PARETO_AXES))
        pareto_section = (
            "<div class=\"card\">"
            "<h2>実測モデル配分（パレート比較）</h2>"
            f"<p class=\"muted\">min_pareto_samples: {esc(pareto.get('min_pareto_samples', 10))} | "
            f"Unmeasured axes (not assumed equal): {unm}</p>"
            f"{excl_html}"
            "<table><thead><tr><th>Cost Group</th><th>Source</th><th>Provider/Model</th><th>Records</th>"
            "<th>Total Tokens</th><th>Cache Hit</th><th>Actionable Err</th><th>Cost/1M</th>"
            "<th>Status</th><th>Dominated By</th></tr></thead>"
            f"<tbody>{''.join(p_rows) or '<tr><td colspan=\"10\">No models</td></tr>'}</tbody></table>"
            "</div>"
        )
    missing = "".join(f"<li>{esc(m)}</li>" for m in report.get("unavailable_metrics", []))
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Kafstyler Usage Audit Snapshot</title>
<style>
:root {{ color-scheme: light dark; --bg:#fff; --fg:#18181b; --muted:#52525b; --card:#f4f4f5; --border:#d4d4d8; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#09090b; --fg:#f4f4f5; --muted:#a1a1aa; --card:#18181b; --border:#27272a; }} }}
body {{ font-family: system-ui, sans-serif; background: var(--bg); color: var(--fg); margin: 24px auto; max-width: 960px; padding: 0 16px; line-height: 1.5; }}
h1, h2 {{ margin: 0 0 12px; }}
.card {{ background: var(--card); border: 1px solid var(--border); border-radius: 8px; padding: 16px; margin: 16px 0; }}
table {{ width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; }}
th, td {{ border-bottom: 1px solid var(--border); padding: 8px; text-align: left; }}
.muted {{ color: var(--muted); font-size: 0.9em; }}
</style>
</head>
<body>
<h1>Kafstyler Usage Audit Snapshot</h1>
<p class="muted">Timezone: {esc(report.get("timezone", "Asia/Tokyo"))}</p>
<div class="card">
<h2>Daily Tokens (OpenCode DB vs Orca Aggregate)</h2>
<table>
<thead><tr><th>Day</th><th>OpenCode DB</th><th>Orca Aggregate</th><th>Delta</th><th>Cache Hit</th><th>Tools</th></tr></thead>
<tbody>{"".join(rows_html) or '<tr><td colspan="6">No rows</td></tr>'}</tbody>
</table>
</div>
<div class="card">
<h2>opencode.log Error Buckets (total: {esc(oc_log.get("total", 0))})</h2>
<ul>{log_items}</ul>
</div>
<div class="card">
<h2>tool-output Metadata</h2>
<p>Files: {esc(out.get("file_count", 0))} | Total bytes: {esc(out.get("total_bytes", 0))} | Max bytes: {esc(out.get("max_bytes", 0))} | &gt;50 KB: {esc(out.get("over_50kb_count", 0))}</p>
</div>
<div class="card">
<h2>Pi Agent Telemetry</h2>
<p>Schema: {esc(pi.get("schema", "sessions_missing"))} | Files: {esc(pi.get("files", 0))} | Messages: {esc(pi.get("messages", 0))} | Errors: {esc(pi.get("errors", 0))}</p>
<p class="muted">Error buckets: {esc(json.dumps(pi.get("error_buckets", {}), ensure_ascii=False))}</p>
</div>
<div class="card">
<h2>長大・長期セッション（切替候補）</h2>
<table>
<thead><tr><th>Source</th><th>Label</th><th>ID</th><th>Total Tokens</th><th>Cache Hit</th><th>Age</th><th>Reason</th></tr></thead>
<tbody>{"".join(stale_rows) or '<tr><td colspan="7">No stale giant sessions</td></tr>'}</tbody>
</table>
</div>
{pareto_section}
<div class="card">
<h2>Missing / Unsupported Telemetry</h2>
<ul>{missing}</ul>
</div>
</body>
</html>
"""


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex-root", type=Path, action="append", dest="codex_roots", help="Codex sessions root; repeat for additional local roots")
    parser.add_argument("--claude-root", type=Path, action="append", dest="claude_roots", help="Claude project sessions root; repeat for additional local roots")
    parser.add_argument("--wsl-root", type=Path, help="Optional WSL home root to probe for Codex/Claude sessions (never probed by default)")
    parser.add_argument("--orca-usage", type=Path, default=Path(os.environ.get("APPDATA", "~")) / "orca" / "orca-opencode-usage.json")
    parser.add_argument("--quota-readings", type=Path, default=Path(os.environ.get("APPDATA", "~")) / "orca" / "orca-usage-readings.json")
    parser.add_argument("--bot-work-db", type=Path, default=Path(os.environ.get("APPDATA", "~")) / "orca" / "bot-work.sqlite")
    parser.add_argument("--opencode-db", type=Path, default=Path.home() / ".local" / "share" / "opencode" / "opencode.db")
    parser.add_argument("--opencode-log", type=Path, default=Path.home() / ".local" / "share" / "opencode" / "log" / "opencode.log")
    parser.add_argument("--opencode-tool-output", type=Path, default=Path.home() / ".local" / "share" / "opencode" / "tool-output")
    parser.add_argument("--pi-root", type=Path, default=Path.home() / ".pi" / "agent")
    parser.add_argument("--max-session-tokens", type=int, default=20_000_000, help="Threshold for stale giant session token budget")
    parser.add_argument("--max-session-hours", type=float, default=24.0, help="Threshold for stale giant session span hours")
    parser.add_argument("--pareto", action="store_true", help="Compute history-driven Pareto model allocation across OpenCode DB, Codex, and Pi")
    parser.add_argument("--exclude-window", action="append", dest="exclude_windows", help="Exclude START_ISO..END_ISO window from --pareto (repeatable)")
    parser.add_argument("--min-pareto-samples", type=int, default=10, help="Minimum records required before Pareto dominance comparison")
    parser.add_argument("--html", type=Path, help="Write a standalone single-file HTML snapshot to this path")
    parser.add_argument("--day", help="Show one JST date, YYYY-MM-DD")
    parser.add_argument("--compact", action="store_true", help="Show per-day totals with missing metrics and anomalies")
    parser.add_argument("--before", type=Path, help="Compare current token totals with a prior JSON report")
    parser.add_argument("--save-baseline", type=Path, help="Save this token-only daily snapshot locally for later --before comparison")
    args = parser.parse_args(argv)
    codex_roots = list(args.codex_roots or [Path(os.environ.get("USERPROFILE", "~")) / ".codex" / "sessions"])
    claude_roots = list(args.claude_roots or [Path(os.environ.get("USERPROFILE", "~")) / ".claude" / "projects"])
    if args.wsl_root:
        codex_roots.append(args.wsl_root / ".codex" / "sessions")
        claude_roots.append(args.wsl_root / ".claude" / "projects")
    if args.day:
        try:
            selected_day = datetime.strptime(args.day, "%Y-%m-%d")
        except ValueError:
            parser.error("--day must be YYYY-MM-DD")
        paths = []
        for root in codex_roots:
            for date in (selected_day, selected_day - timedelta(days=1)):
                day_dir = root / date.strftime("%Y") / date.strftime("%m") / date.strftime("%d")
                if day_dir.exists():
                    paths.extend(day_dir.glob("*.jsonl"))
    else:
        paths = [path for root in codex_roots if root.exists() for path in root.rglob("*.jsonl")]
    claude_paths = [path for root in claude_roots if root.exists() for path in root.rglob("*.jsonl")]
    try:
        result = aggregate(
            paths, args.orca_usage, args.bot_work_db, args.quota_readings, claude_paths,
            opencode_db=args.opencode_db, opencode_log=args.opencode_log,
            opencode_tool_output=args.opencode_tool_output, pi_root=args.pi_root,
            max_session_tokens=args.max_session_tokens, max_session_hours=args.max_session_hours,
        )
        if args.pareto:
            result["pareto"] = collect_pareto_metrics(
                paths, args.opencode_db, args.pi_root,
                exclude_windows=args.exclude_windows,
                min_samples=args.min_pareto_samples,
            )
        if args.before:
            baseline = json.loads(args.before.read_text(encoding="utf-8"))
            result["comparison"] = compare_reports(baseline, result)
    except (OSError, ValueError, sqlite3.Error, json.JSONDecodeError) as error:
        print(f"usage-audit: {error}", file=sys.stderr)
        return 2
    if args.day:
        result["daily"] = {args.day: result["daily"].get(args.day, {"codex": {"tokens": "missing"}, "opencode_db": {"tokens": "missing"}, "orca": {"tokens": "missing"}, "bot_work": {"tokens": "missing"}})}
        result["duplicate_candidates"] = {args.day: result["duplicate_candidates"][args.day]} if args.day in result["duplicate_candidates"] else {}
    if args.html:
        try:
            args.html.parent.mkdir(parents=True, exist_ok=True)
            args.html.write_text(render_html_snapshot(result), encoding="utf-8")
        except OSError as error:
            print(f"usage-audit: could not write html: {error}", file=sys.stderr)
            return 2
    compact = compact_report(result) if args.compact else result
    serialized = json.dumps(compact, ensure_ascii=False, separators=(",", ":") if args.compact else None, indent=None if args.compact else 2)
    if args.save_baseline:
        try:
            args.save_baseline.write_text(serialized + "\n", encoding="utf-8")
        except OSError as error:
            print(f"usage-audit: could not save baseline: {error}", file=sys.stderr)
            return 2
    print(serialized)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
