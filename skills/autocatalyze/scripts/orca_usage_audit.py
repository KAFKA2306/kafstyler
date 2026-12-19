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
            item = daily[day].setdefault(provider, {}).setdefault(quota, {"observations": 0, "latest_percent": None, "timestamp": -1})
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


def aggregate(codex_paths: list[Path], orca_path: Path, bot_db: Path, quota_path: Path | None = None, claude_paths: list[Path] | None = None) -> dict:
    codex, codex_missing = codex_usage(codex_paths)
    claude, claude_check = claude_usage(claude_paths or [])
    orca, orca_check = orca_usage(orca_path)
    bots, bot_check = bot_work(bot_db)
    quota, quota_check = quota_readings(quota_path) if quota_path else ({}, {"available": False, "points": 0})
    days = sorted(set(codex) | set(claude) | set(orca) | set(bots) | set(quota))
    return {
        "timezone": "Asia/Tokyo",
        "method": "Codex token_count uses final cumulative usage once per session ID; Claude totals sum input, cache-read, cache-create, and output fields per unique message ID; Orca aggregates have no run ID and are summed by row; cached input is a subset of input; bot-work rows contain no token usage.",
        "unavailable_metrics": ["communication bytes", "per-bot token usage from bot-work", "token usage for providers absent from Codex, Claude, and Orca usage sources"],
        "daily": {day: {"codex": codex.get(day, {"runs": 0, "tokens": "missing"}), "claude": claude.get(day, {"events": 0, "tokens": "missing"}), "orca": orca.get(day, {"rows": 0, "tokens": "missing"}), "bot_work": bots.get(day, {"work_items": 0, "tokens": "missing"}), "quota_readings": quota.get(day, {})} for day in days},
        "duplicate_candidates": {day: orca.get(day, {}).get("duplicate_candidates", []) for day in days if orca.get(day, {}).get("duplicate_candidates")},
        "source_checks": {"codex": codex_missing, "claude": claude_check, "orca_total_formula": orca_check, "bot_work": bot_check, "quota_readings": quota_check},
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
        bot = sources["bot_work"]
        if bot.get("tokens") == "missing":
            missing.append("bot-work token usage")
        quota = sources.get("quota_readings", {})
        if not quota:
            missing.append("provider quota percentage observations")
        days[day] = {
            "codex": {key: codex[key] for key in ("runs", *METRICS, "missing_metrics") if key in codex},
            "claude": {key: claude[key] for key in ("events", *METRICS, "missing_metrics") if key in claude},
            "orca": {key: orca[key] for key in ("rows", "events", *METRICS, "missing_metrics", "estimated_cost_usd", "providers") if key in orca},
            "bot_work": {"work_items": bot.get("work_items", 0), "by_bot_id": bot.get("by_bot_id", {})},
            "quota_readings": quota,
            "missing": missing,
            "anomalies": anomalies,
        }
    compact = {"timezone": report["timezone"], "daily": days}
    if "comparison" in report:
        compact["comparison"] = report["comparison"]
    return compact


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex-root", type=Path, action="append", dest="codex_roots", help="Codex sessions root; repeat for additional local roots")
    parser.add_argument("--claude-root", type=Path, action="append", dest="claude_roots", help="Claude project sessions root; repeat for additional local roots")
    parser.add_argument("--orca-usage", type=Path, default=Path(os.environ.get("APPDATA", "~")) / "orca" / "orca-opencode-usage.json")
    parser.add_argument("--quota-readings", type=Path, default=Path(os.environ.get("APPDATA", "~")) / "orca" / "orca-usage-readings.json")
    parser.add_argument("--bot-work-db", type=Path, default=Path(os.environ.get("APPDATA", "~")) / "orca" / "bot-work.sqlite")
    parser.add_argument("--day", help="Show one JST date, YYYY-MM-DD")
    parser.add_argument("--compact", action="store_true", help="Show per-day totals with missing metrics and anomalies")
    parser.add_argument("--before", type=Path, help="Compare current token totals with a prior JSON report")
    parser.add_argument("--save-baseline", type=Path, help="Save this token-only daily snapshot locally for later --before comparison")
    args = parser.parse_args(argv)
    codex_roots = args.codex_roots or [
        Path(os.environ.get("USERPROFILE", "~")) / ".codex" / "sessions",
        Path(r"\\wsl.localhost\Ubuntu-22.04-LTS-Recovered\home\kafka\.codex\sessions"),
    ]
    claude_roots = args.claude_roots or [
        Path(os.environ.get("USERPROFILE", "~")) / ".claude" / "projects",
        Path(r"\\wsl.localhost\Ubuntu-22.04-LTS-Recovered\home\kafka\.claude\projects"),
    ]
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
        result = aggregate(paths, args.orca_usage, args.bot_work_db, args.quota_readings, claude_paths)
        if args.before:
            baseline = json.loads(args.before.read_text(encoding="utf-8"))
            result["comparison"] = compare_reports(baseline, result)
    except (OSError, ValueError, sqlite3.Error, json.JSONDecodeError) as error:
        print(f"usage-audit: {error}", file=sys.stderr)
        return 2
    if args.day:
        result["daily"] = {args.day: result["daily"].get(args.day, {"codex": {"tokens": "missing"}, "orca": {"tokens": "missing"}, "bot_work": {"tokens": "missing"}})}
        result["duplicate_candidates"] = {args.day: result["duplicate_candidates"][args.day]} if args.day in result["duplicate_candidates"] else {}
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
