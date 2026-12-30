#!/usr/bin/env python3
"""0-token fail-closed failure statistics over local Windows/WSL gate.jsonl ledgers.

    failure_stats.py [--days N] [--top N] [--home DIR] [--no-wsl] [--now ISO] [--json]

Reads ~/.kafstyler/gate.jsonl (the same ledger agent_usage.py reads) and summarizes:
  agent x outcome (blocked / unloaded / fault) x error_kind / reason

Missing ledgers, unreadable files, malformed JSONL lines, and unreachable WSL users
are explicitly reported and return exit 1 (fail-closed, never hidden as zero / exit 0).

Stdlib only.
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time
from typing import Any

import agent_hooks

FAILURE_OUTCOMES = ("blocked", "unloaded", "fault")
ALL_OUTCOMES = ("pass", "skip", *FAILURE_OUTCOMES)
WSL_USERS = ("root", "kafka")
WSL_LIMIT = 600  # seconds per WSL user
MAX_REASON_LEN = 160


def parse_timestamp(raw: str) -> float:
    """Parse an ISO-8601 timestamp (including +0900 / +09:00 / Z) into POSIX seconds."""
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def classify_detail(outcome: str, entry: dict[str, Any]) -> tuple[str, str]:
    """Derive (error_kind, reason) from a gate.jsonl entry."""
    explicit_kind = entry.get("error_kind")
    explicit_reason = entry.get("reason")
    detail = str(entry.get("detail") or "").strip()

    if explicit_kind:
        error_kind = str(explicit_kind).strip()
        reason = str(explicit_reason or detail or f"outcome={outcome}").strip()
        return error_kind, reason[:MAX_REASON_LEN]

    if outcome == "fault":
        if ":" in detail:
            error_kind = detail.split(":", 1)[0].strip() or "unknown_fault"
        else:
            error_kind = detail or "unknown_fault"
        reason = detail or "unknown fault"
        return error_kind, reason[:MAX_REASON_LEN]

    # blocked / unloaded
    if detail:
        if ":" in detail:
            error_kind = detail.split(":", 1)[0].strip() or "no_skill_loaded"
        else:
            error_kind = detail
        reason = detail
    else:
        error_kind = "no_skill_loaded"
        reason = str(explicit_reason).strip() if explicit_reason else f"outcome={outcome}"
    return error_kind, reason[:MAX_REASON_LEN]


def _ratio(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def summarize_ledger(
    home: Path,
    days: float,
    top: int = 5,
    now: float | None = None,
    env: str = "local",
) -> dict[str, Any]:
    """Aggregate failure statistics for one home directory's gate.jsonl."""
    clock = now if now is not None else time.time()
    cutoff = clock - days * 86400
    ledger = home / agent_hooks.MARK / "gate.jsonl"
    unreadable: list[str] = []
    malformed_lines = 0

    if not ledger.is_file():
        unreadable.append(f"gate ledger is missing: {ledger}")
        return {
            "env": env,
            "ledger": str(ledger),
            "status": "ERROR",
            "total_decisions": 0,
            "total_failures": 0,
            "failure_rate": None,
            "malformed_lines": 0,
            "agents": {},
            "unreadable": unreadable,
        }

    agent_totals: Counter[str] = Counter()
    agent_outcomes: dict[str, Counter[str]] = {}
    agent_reasons: dict[str, dict[str, Counter[tuple[str, str]]]] = {}

    try:
        with ledger.open(encoding="utf-8") as handle:
            for lineno, raw_line in enumerate(handle, 1):
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except ValueError as error:
                    malformed_lines += 1
                    if len(unreadable) < 10:
                        unreadable.append(f"{ledger}:{lineno}: invalid JSON: {error}")
                    continue
                if not isinstance(entry, dict):
                    malformed_lines += 1
                    if len(unreadable) < 10:
                        unreadable.append(f"{ledger}:{lineno}: expected JSON object")
                    continue

                at_raw = entry.get("at")
                agent = entry.get("agent")
                outcome = entry.get("outcome")
                if not isinstance(at_raw, str) or not isinstance(agent, str) or not isinstance(outcome, str):
                    malformed_lines += 1
                    if len(unreadable) < 10:
                        unreadable.append(f"{ledger}:{lineno}: missing required string field (at/agent/outcome)")
                    continue
                try:
                    ts = parse_timestamp(at_raw)
                except ValueError as error:
                    malformed_lines += 1
                    if len(unreadable) < 10:
                        unreadable.append(f"{ledger}:{lineno}: invalid timestamp {at_raw!r}: {error}")
                    continue

                if ts < cutoff or ts > clock + 300:
                    continue

                agent_totals[agent] += 1
                counts = agent_outcomes.setdefault(agent, Counter())
                counts[outcome] += 1

                if outcome in FAILURE_OUTCOMES:
                    error_kind, reason = classify_detail(outcome, entry)
                    by_outcome = agent_reasons.setdefault(agent, {})
                    by_outcome.setdefault(outcome, Counter())[(error_kind, reason)] += 1
    except OSError as error:
        unreadable.append(f"{ledger}: {type(error).__name__}: {error}")
        return {
            "env": env,
            "ledger": str(ledger),
            "status": "ERROR",
            "total_decisions": 0,
            "total_failures": 0,
            "failure_rate": None,
            "malformed_lines": malformed_lines,
            "agents": {},
            "unreadable": unreadable,
        }

    agents_out: dict[str, Any] = {}
    total_decisions = sum(agent_totals.values())
    total_failures = 0

    for agent in sorted(agent_totals):
        a_total = agent_totals[agent]
        counts = agent_outcomes[agent]
        a_failures = sum(counts[o] for o in FAILURE_OUTCOMES)
        total_failures += a_failures

        outcomes_out: dict[str, Any] = {}
        for outcome in FAILURE_OUTCOMES:
            o_count = counts[outcome]
            reason_counter = agent_reasons.get(agent, {}).get(outcome, Counter())
            ranked = sorted(reason_counter.items(), key=lambda kv: (-kv[1], kv[0][0], kv[0][1]))[:top]
            outcomes_out[outcome] = {
                "count": o_count,
                "ratio_of_decisions": _ratio(o_count, a_total),
                "ratio_of_failures": _ratio(o_count, a_failures),
                "top_reasons": [
                    {
                        "error_kind": kind,
                        "reason": reason,
                        "count": count,
                        "ratio": _ratio(count, o_count),
                    }
                    for (kind, reason), count in ranked
                ],
            }

        agents_out[agent] = {
            "total_decisions": a_total,
            "total_failures": a_failures,
            "pass_count": counts["pass"],
            "failure_rate": _ratio(a_failures, a_total),
            "outcomes": outcomes_out,
        }

    return {
        "env": env,
        "ledger": str(ledger),
        "status": "ERROR" if unreadable else "OK",
        "total_decisions": total_decisions,
        "total_failures": total_failures,
        "failure_rate": _ratio(total_failures, total_decisions),
        "malformed_lines": malformed_lines,
        "agents": agents_out,
        "unreadable": unreadable,
    }


def wsl_summaries(days: float, top: int) -> list[dict[str, Any]]:
    """Run this script inside the default WSL distro for each user; stopped distro is not started."""
    if not agent_hooks.WINDOWS or not shutil.which("wsl.exe"):
        return []
    running = subprocess.run(["wsl.exe", "-l", "--running", "-q"], capture_output=True, timeout=30)
    if not running.stdout.replace(b"\0", b"").strip():
        return [
            {
                "env": f"wsl:{user}",
                "status": "ERROR",
                "total_decisions": 0,
                "total_failures": 0,
                "failure_rate": None,
                "malformed_lines": 0,
                "agents": {},
                "unreadable": ["WSL is not running; its logs were not read"],
            }
            for user in WSL_USERS
        ]
    script = Path(__file__).resolve()
    inside = "/mnt/" + script.drive[0].lower() + script.as_posix()[2:]
    reports: list[dict[str, Any]] = []
    for user in WSL_USERS:
        try:
            done = subprocess.run(
                [
                    "wsl.exe",
                    "-u",
                    user,
                    "--cd",
                    "~",
                    "--exec",
                    "bash",
                    "-lc",
                    f"uv run --offline --no-project --no-python-downloads --python 3.12 "
                    f"python -B '{inside}' --days {days} --top {top} --no-wsl --json",
                ],
                capture_output=True,
                timeout=WSL_LIMIT,
            )
        except subprocess.TimeoutExpired:
            reports.append(
                {
                    "env": f"wsl:{user}",
                    "status": "ERROR",
                    "total_decisions": 0,
                    "total_failures": 0,
                    "failure_rate": None,
                    "malformed_lines": 0,
                    "agents": {},
                    "unreadable": [f"no finish within {WSL_LIMIT}s"],
                }
            )
            continue
        output = done.stdout.decode("utf-8", "replace").strip()
        if done.returncode not in (0, 1) or not output:
            reason = done.stderr.decode("utf-8", "replace").strip()[-300:] or f"exit {done.returncode}, no output"
            reports.append(
                {
                    "env": f"wsl:{user}",
                    "status": "ERROR",
                    "total_decisions": 0,
                    "total_failures": 0,
                    "failure_rate": None,
                    "malformed_lines": 0,
                    "agents": {},
                    "unreadable": [reason],
                }
            )
            continue
        payload = json.loads(output.splitlines()[-1])
        reports += [{**report, "env": f"wsl:{user}"} for report in payload["environments"]]
    return reports


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1%}"


def render(report: dict[str, Any]) -> list[str]:
    lines = [
        f"failure-stats window: last {report['window_days']:g} days (top {report['top']} reasons)",
        f"status: {report['status']}",
    ]
    for env in report["environments"]:
        lines.append(
            f"[{env['env']}] status={env['status']} decisions={env['total_decisions']} "
            f"failures={env['total_failures']} failure_rate={_pct(env['failure_rate'])} "
            f"malformed={env['malformed_lines']}"
        )
        for agent, data in env["agents"].items():
            lines.append(
                f"  {agent}: decisions={data['total_decisions']} failures={data['total_failures']} "
                f"({ _pct(data['failure_rate']) })"
            )
            for outcome in FAILURE_OUTCOMES:
                o = data["outcomes"][outcome]
                if o["count"] == 0:
                    continue
                lines.append(
                    f"    {outcome}: {o['count']} "
                    f"(of_decisions={_pct(o['ratio_of_decisions'])}, of_failures={_pct(o['ratio_of_failures'])})"
                )
                for item in o["top_reasons"]:
                    lines.append(
                        f"      - {item['error_kind']}: {item['count']} ({_pct(item['ratio'])}) | {item['reason']}"
                    )
        for msg in env["unreadable"]:
            lines.append(f"  UNREADABLE: {msg}")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--days", type=float, default=7, help="lookback window in days (default: 7)")
    parser.add_argument("--top", type=int, default=5, help="max top error_kind/reason entries per outcome (default: 5)")
    parser.add_argument("--home", type=Path, help="alternate home directory; skips WSL calls")
    parser.add_argument("--no-wsl", action="store_true", help="skip WSL checks on Windows")
    parser.add_argument("--now", help="override current UTC/ISO-8601 timestamp for deterministic runs")
    parser.add_argument("--json", action="store_true", help="emit JSON output")
    args = parser.parse_args(argv)

    if args.days <= 0:
        print("error: --days must be positive", file=sys.stderr)
        return 1
    if args.top <= 0:
        print("error: --top must be positive", file=sys.stderr)
        return 1
    try:
        clock = parse_timestamp(args.now) if args.now else time.time()
    except ValueError as error:
        print(f"error: invalid --now timestamp: {error}", file=sys.stderr)
        return 1

    local = "windows" if agent_hooks.WINDOWS else "local"
    environments = [summarize_ledger(args.home or Path.home(), args.days, top=args.top, now=clock, env=local)]
    if args.home is None and not args.no_wsl:
        environments += wsl_summaries(args.days, top=args.top)

    has_error = any(env["unreadable"] for env in environments)
    report = {
        "window_days": args.days,
        "top": args.top,
        "status": "ERROR" if has_error else "OK",
        "environments": environments,
    }
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(json.dumps(report, ensure_ascii=False) if args.json else "\n".join(render(report)))
    return 1 if has_error else 0


if __name__ == "__main__":
    sys.exit(main())
