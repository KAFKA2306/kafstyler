#!/usr/bin/env -S uv run --no-project --managed-python --python 3.12
"""Aggregate local Codex and Orca usage metadata without saving session text."""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sqlite3
import sys

JST = timezone(timedelta(hours=9), "JST")
METRICS = (
    "input_tokens",
    "cached_input_tokens",
    "output_tokens",
    "reasoning_output_tokens",
    "total_tokens",
)


def _day(timestamp: str) -> str:
    value = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(JST).date().isoformat()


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
                    continue
                if record.get("type") != "event_msg" or payload.get("type") != "token_count":
                    continue
                info = payload.get("info") or {}
                usage = info.get("total_token_usage")
                timestamp = record.get("timestamp")
                if isinstance(usage, dict) and timestamp:
                    latest = (timestamp, usage)
        if latest is None:
            missing["sessions_without_token_count"] += 1
            continue
        timestamp, usage = latest
        row = {"day": _day(timestamp), "session_id": session_id}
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

    daily = defaultdict(lambda: {"runs": 0, **{metric: 0 for metric in METRICS}})
    formula = {"rows": 0, "total_equals_input_plus_output": 0, "total_equals_input_plus_output_plus_reasoning": 0}
    for row in sessions.values():
        day = daily[row["day"]]
        day["runs"] += 1
        for metric in METRICS:
            if isinstance(row[metric], int):
                day[metric] += row[metric]
        if all(isinstance(row[key], int) for key in METRICS):
            formula["rows"] += 1
            formula["total_equals_input_plus_output"] += row["total_tokens"] == row["input_tokens"] + row["output_tokens"]
            formula["total_equals_input_plus_output_plus_reasoning"] += row["total_tokens"] == row["input_tokens"] + row["output_tokens"] + row["reasoning_output_tokens"]
    missing["total_formula"] = formula
    return dict(sorted(daily.items())), missing


def orca_usage(path: Path) -> tuple[dict, dict]:
    if not path.is_file():
        return {}, {"available": False, "rows": 0, "total_consistent_rows": 0}
    document = json.loads(path.read_text(encoding="utf-8"))
    daily = defaultdict(lambda: {"rows": 0, "events": 0, **{metric: 0 for metric in METRICS}, "estimated_cost_usd": 0.0, "duplicate_candidates": []})
    groups = defaultdict(list)
    total_formula = {"rows": 0, "total_equals_input_plus_output": 0, "total_equals_input_plus_output_plus_reasoning": 0}
    for row in document.get("dailyAggregates", []):
        day = row.get("day")
        if not day:
            continue
        values = {
            "input_tokens": row.get("inputTokens"),
            "cached_input_tokens": row.get("cachedInputTokens"),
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
        target["estimated_cost_usd"] += row.get("estimatedCostUsd") or 0.0
        if all(isinstance(values[key], int) for key in ("input_tokens", "output_tokens", "reasoning_output_tokens", "total_tokens")):
            total_formula["rows"] += 1
            total_formula["total_equals_input_plus_output"] += values["input_tokens"] + values["output_tokens"] == values["total_tokens"]
            total_formula["total_equals_input_plus_output_plus_reasoning"] += values["input_tokens"] + values["output_tokens"] + values["reasoning_output_tokens"] == values["total_tokens"]
        groups[(day, row.get("model"), row.get("projectLabel"))].append(row)
    for (day, model, label), rows in groups.items():
        if len(rows) > 1:
            daily[day]["duplicate_candidates"].append({"model": model, "project": label, "rows": len(rows), "reason": "same day/model/project label; distinct aggregate rows, not confirmed duplicate runs"})
    return dict(sorted(daily.items())), {"available": True, **total_formula}


def bot_work(path: Path) -> tuple[dict, dict]:
    if not path.is_file():
        return {}, {"available": False, "rows": 0, "tokens": "missing"}
    result = defaultdict(lambda: {"work_items": 0, "tokens": "missing"})
    connection = sqlite3.connect(f"file:{path.resolve().as_posix()}?mode=ro", uri=True)
    try:
        rows = connection.execute("SELECT created_at FROM bot_work").fetchall()
    finally:
        connection.close()
    for (created_at,) in rows:
        day = datetime.fromtimestamp(created_at / 1000, timezone.utc).astimezone(JST).date().isoformat()
        result[day]["work_items"] += 1
    return dict(sorted(result.items())), {"available": True, "rows": len(rows), "tokens": "missing from schema"}


def aggregate(codex_paths: list[Path], orca_path: Path, bot_db: Path) -> dict:
    codex, codex_missing = codex_usage(codex_paths)
    orca, orca_check = orca_usage(orca_path)
    bots, bot_check = bot_work(bot_db)
    days = sorted(set(codex) | set(orca) | set(bots))
    return {
        "timezone": "Asia/Tokyo",
        "method": "Codex token_count uses final cumulative usage once per session ID; Orca daily aggregates are summed by row because they have no run ID; cached input is a subset of input; bot-work rows contain no token usage.",
        "unavailable_metrics": ["communication bytes", "per-bot token usage from bot-work", "token usage for providers absent from Codex sessions and Orca aggregate rows"],
        "daily": {day: {"codex": codex.get(day, {"runs": 0, "tokens": "missing"}), "orca": orca.get(day, {"rows": 0, "tokens": "missing"}), "bot_work": bots.get(day, {"work_items": 0, "tokens": "missing"})} for day in days},
        "duplicate_candidates": {day: orca.get(day, {}).get("duplicate_candidates", []) for day in days if orca.get(day, {}).get("duplicate_candidates")},
        "source_checks": {"codex": codex_missing, "orca_total_formula": orca_check, "bot_work": bot_check},
    }


def compact_report(report: dict) -> dict:
    """Keep per-day totals, missingness and anomalies while omitting source detail."""
    days = {}
    codex_checks = report["source_checks"]["codex"]
    orca_checks = report["source_checks"]["orca_total_formula"]
    for day, sources in report["daily"].items():
        missing = list(report["unavailable_metrics"])
        anomalies = []
        codex = sources["codex"]
        if codex.get("tokens") == "missing":
            missing.append("Codex token_count")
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
        if orca.get("duplicate_candidates"):
            anomalies.extend({"kind": "duplicate_candidate", **item} for item in orca["duplicate_candidates"])
        if orca_checks.get("available") and orca_checks["rows"] != orca_checks["total_equals_input_plus_output_plus_reasoning"]:
            anomalies.append({"kind": "orca_total_formula_mismatch", "rows": orca_checks["rows"], "matching_rows": orca_checks["total_equals_input_plus_output_plus_reasoning"]})
        bot = sources["bot_work"]
        if bot.get("tokens") == "missing":
            missing.append("bot-work token usage")
        days[day] = {
            "codex": {key: codex[key] for key in ("runs", *METRICS) if key in codex},
            "orca": {key: orca[key] for key in ("rows", "events", *METRICS, "estimated_cost_usd") if key in orca},
            "bot_work": {"work_items": bot.get("work_items", 0)},
            "missing": missing,
            "anomalies": anomalies,
        }
    return {"timezone": report["timezone"], "daily": days}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex-root", type=Path, default=Path(os.environ.get("USERPROFILE", "~")) / ".codex" / "sessions")
    parser.add_argument("--orca-usage", type=Path, default=Path(os.environ.get("APPDATA", "~")) / "orca" / "orca-opencode-usage.json")
    parser.add_argument("--bot-work-db", type=Path, default=Path(os.environ.get("APPDATA", "~")) / "orca" / "bot-work.sqlite")
    parser.add_argument("--day", help="Show one JST date, YYYY-MM-DD")
    parser.add_argument("--compact", action="store_true", help="Show per-day totals with missing metrics and anomalies")
    args = parser.parse_args(argv)
    if args.day:
        try:
            selected_day = datetime.strptime(args.day, "%Y-%m-%d")
        except ValueError:
            parser.error("--day must be YYYY-MM-DD")
        day_dir = args.codex_root / selected_day.strftime("%Y") / selected_day.strftime("%m") / selected_day.strftime("%d")
        paths = list(day_dir.glob("*.jsonl")) if day_dir.exists() else []
    else:
        paths = list(args.codex_root.rglob("*.jsonl")) if args.codex_root.exists() else []
    try:
        result = aggregate(paths, args.orca_usage, args.bot_work_db)
    except (OSError, ValueError, sqlite3.Error, json.JSONDecodeError) as error:
        print(f"usage-audit: {error}", file=sys.stderr)
        return 2
    if args.day:
        result["daily"] = {args.day: result["daily"].get(args.day, {"codex": {"tokens": "missing"}, "orca": {"tokens": "missing"}, "bot_work": {"tokens": "missing"}})}
        result["duplicate_candidates"] = {args.day: result["duplicate_candidates"][args.day]} if args.day in result["duplicate_candidates"] else {}
    compact = compact_report(result) if args.compact else result
    print(json.dumps(compact, ensure_ascii=False, separators=(",", ":") if args.compact else None, indent=None if args.compact else 2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
