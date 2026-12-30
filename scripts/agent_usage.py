"""How often Kafstyler was actually called: 0-token, read-only count over local session logs.

    agent_usage.py [--days N] [--home DIR] [--no-wsl] [--json]

Per environment (this machine, and each WSL user of the default distro) and service:
  answers  turns (one user input) that the model answered, input inside the window
  loads    skills read in those turns, counted once per turn and skill
  rate     answers whose own turn read a skill / answers (what the Stop gate enforces)
A turn and a read are what agent_gate counts (is_user_input, note_loads). Services whose log shape is not read here
are listed under unmeasured, a source that cannot be read is listed as unreadable (exit 1); neither
is ever counted as zero. Gate outcomes, exclusions, unverified origins, and split summaries come from dbt models.

The gate ledger (~/.kafstyler/gate.jsonl) is one line per Stop decision and is aggregated by the dbt project.
~/.kafstyler/usage-rules.json (optional, local, the ledger is never edited) marks ledger lines of one machine:
  {"exclude":    [{agent, session, from, to, expect: {outcome: n}, reason}],  left out of the counts
   "unverified": [{agent, session, from, to, reason}],                        counted and also listed
   "split":      [{agent, at, reason}]}                                       before/after counts
An exclude rule whose matching lines differ from `expect` is not applied, and says so.

Stdlib only.
"""

from __future__ import annotations

import argparse
from collections import Counter
import contextlib
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import time
import tempfile

import agent_gate
import agent_hooks

UNMEASURED = {
    "hermes": "session export needs the hermes CLI; transcript shape not read here",
    "antigravity": "answer counting not read here; its Stop gate outcomes are in the gate lines",
    "gemini-cli": "chat log format not read here",
    "opencode": "session store not read here (no local JSONL transcript verified)",
    "cursor": "GUI only; no local transcript reader",
    "cline": "GUI only; no local transcript reader",
    "roo": "GUI only; no local transcript reader",
    "copilot": "GUI only; no local transcript reader",
}
GATED = ("claude", "codex", "pi")  # services with a Stop gate
WSL_USERS = ("root", "kafka")
WSL_LIMIT = 600  # seconds per WSL user


def is_answer(value: dict, agent: str) -> bool:
    """Text the model addressed to the user."""
    if agent == "codex":
        payload = value.get("payload") or {}
        return value.get("type") == "response_item" and payload.get("type") == "message" \
            and payload.get("role") == "assistant"
    message = value.get("message") or {}
    if message.get("role") != "assistant" or value.get("isSidechain") or value.get("isApiErrorMessage"):
        return False
    content = message.get("content")
    return isinstance(content, list) and any(
        isinstance(b, dict) and b.get("type") == "text" and b.get("text", "").strip() for b in content)


def when(stamp: str) -> float:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()


def session_turns(path: Path, agent: str) -> list[dict]:
    """One dict per user input: time, answered, and the skills read in the turn.

    Streamed line by line (logs can be huge).
    """
    turns: list[dict] = []
    loads: dict = {}
    mtime = path.stat().st_mtime

    def close() -> None:
        if turns:
            turns[-1]["skills"] = set().union(*loads.values()) if loads else set()

    with path.open(encoding="utf-8", errors="replace") as lines:
        for line in lines:
            try:
                value = json.loads(line)
            except ValueError:  # TRUSTED: a partly written last line is skipped, not counted as a prompt
                continue
            if not isinstance(value, dict):
                continue
            if agent_gate.is_user_input(value):
                close()
                loads = {}
                stamp = value.get("timestamp")
                turns.append({"at": when(stamp) if stamp else mtime, "answered": False})
            elif turns and is_answer(value, agent):
                turns[-1]["answered"] = True
            if any(mark in line for mark in agent_gate.READ_MARKS):
                agent_gate.note_loads(value, loads)
    close()
    return turns


def sources(home: Path) -> dict[str, tuple[list[Path], str]]:
    """service -> (log roots, file pattern)."""
    orca = home / "AppData/Roaming/orca"
    return {
        "claude": ([home / ".claude/projects", *sorted(orca.glob("claude-profiles/*/home/projects"))], "*.jsonl"),
        "codex": ([home / ".codex/sessions", orca / "codex-runtime-home/home/sessions"], "rollout-*.jsonl"),
        "pi": ([home / ".pi/agent/sessions"], "*.jsonl"),
    }


def service_row(service: str, roots: list[Path], pattern: str, cutoff: float, unreadable: list[str]) -> dict:
    files: dict[str, Path] = {}  # the same session copied into another account home counts once
    for root in map(agent_hooks.long_path, roots):
        try:
            if not root.is_dir():
                continue
            os.listdir(root)  # rglob hides a permission error; an unreadable root must show
            for path in root.rglob(pattern):
                if "subagents" not in path.parts and (path.name not in files
                                                      or path.stat().st_size > files[path.name].stat().st_size):
                    files[path.name] = path
        except OSError as error:  # FAULT: reported as unreadable and exit 1, never counted as zero
            unreadable.append(f"{root}: {type(error).__name__}: {error}")
    answers = loads = called = 0
    for path in files.values():
        if path.stat().st_mtime < cutoff:
            continue
        try:
            turns = session_turns(path, service)
        except OSError as error:  # FAULT: reported as unreadable and exit 1, never counted as zero
            unreadable.append(f"{path}: {type(error).__name__}: {error}")
            continue
        for turn in turns:
            if turn["at"] >= cutoff and turn["answered"]:
                answers += 1
                loads += len(turn["skills"])
                called += bool(turn["skills"])
    return {"service": service, "files": len(files), "answers": answers, "loads": loads, "called": called,
            "rate": round(called / answers, 3) if answers else None, "gated": service in GATED}


def shown(counts: Counter) -> dict:
    total = sum(count for outcome, count in counts.items() if outcome != "skip")
    return {"counts": dict(counts), "decisions": total,
            "pass_rate": round(counts["pass"] / total, 3) if total else None}


def _json_column(value: object) -> list[dict]:
    if isinstance(value, str):
        value = json.loads(value)
    return value if isinstance(value, list) else []


def gate_summary(home: Path, days: float, gate_hours: float, now: float | None = None) -> dict:
    base = home / agent_hooks.MARK
    ledger, rules_file = base / "gate.jsonl", base / "usage-rules.json"
    if not ledger.is_file():
        raise FileNotFoundError(f"gate ledger is missing: {ledger}")
    rules = json.loads(rules_file.read_text(encoding="utf-8-sig")) if rules_file.is_file() else {}
    project = Path(__file__).resolve().parents[1] / "dbt"
    base_command = ["uv", "run", "--offline", "--no-project", "--no-python-downloads", "--python", "3.12",
                    "--with", "dbt-duckdb==1.12.0", "dbt"]
    as_of = datetime.fromtimestamp(now if now is not None else time.time(), timezone.utc).isoformat()
    vars_arg = json.dumps({"window_days": days, "gate_hours": gate_hours, "as_of": as_of, "usage_rules": rules})
    env = {**os.environ, "KAFSTYLER_GATE_LOG": str(ledger)}
    with tempfile.TemporaryDirectory(prefix="kafstyler-gate-") as temp:
        db_path = str(Path(temp) / "gate.duckdb")
        env["KAFSTYLER_DUCKDB_PATH"] = db_path
        common = ["--project-dir", str(project), "--profiles-dir", str(project), "--vars", vars_arg]
        build = subprocess.run([*base_command, "build", *common, "--select", "+mart_agent_gate_summary"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=WSL_LIMIT,
                               env=env)
        if build.returncode:
            raise RuntimeError(f"dbt gate build failed (exit {build.returncode}): {(build.stderr + build.stdout)[-3000:]}")
        show = subprocess.run([*base_command, "show", *common, "--select", "mart_agent_gate_summary", "--output", "json",
                               "--limit", "10000"],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=WSL_LIMIT,
                              env=env)
        if show.returncode:
            raise RuntimeError(f"dbt gate query failed (exit {show.returncode}): {(show.stderr + show.stdout)[-3000:]}")
    start = show.stdout.rfind("\n{")
    if start < 0:
        raise RuntimeError(f"dbt gate query returned no JSON table: {show.stdout[-2000:]}")
    rows = json.loads(show.stdout[start + 1:])["show"]
    by_agent: dict[str, Counter] = {}
    violations = 0
    for row in rows:
        counts = by_agent.setdefault(row["agent"], Counter())
        for outcome in ("pass", "blocked", "unloaded", "fault", "skip"):
            if row[f"{outcome}_events"]:
                counts[outcome] += row[f"{outcome}_events"]
        violations += row["violations"]
    excluded = _json_column(rows[0]["excluded_rules"]) if rows else []
    unverified = _json_column(rows[0]["unverified_rules"]) if rows else []
    split = _json_column(rows[0]["split_rules"]) if rows else []
    return {"gate": {agent: shown(counts) for agent, counts in by_agent.items()}, "excluded": excluded,
            "unverified": unverified, "split": split, "violations": violations}


def hermes_service_row(db_path: Path, cutoff: float, unreadable: list[str]) -> dict | None:
    """Read-only Hermes v1.1.2 state.db reader; returns None if missing or unreadable (never faked as zero)."""
    if not db_path.is_file():
        return None
    try:
        uri = f"{db_path.resolve().as_uri()}?mode=ro"
        with contextlib.closing(sqlite3.connect(uri, uri=True)) as conn:
            session_count = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
            rows = conn.execute(
                "SELECT session_id, role, content, tool_name, timestamp FROM messages "
                "WHERE active = 1 ORDER BY session_id, id"
            ).fetchall()
    except (sqlite3.Error, OSError) as error:  # FAULT: reported as unreadable and exit 1, never counted as zero
        unreadable.append(f"{db_path}: {type(error).__name__}: {error}")
        return None
    answers = loads = called = 0
    current_session = None
    turns: list[dict] = []

    def flush() -> None:
        nonlocal answers, loads, called
        for turn in turns:
            if turn["at"] >= cutoff and turn["answered"]:
                answers += 1
                loads += len(turn["skills"])
                called += bool(turn["skills"])

    for session_id, role, content, tool_name, stamp in rows:
        if session_id != current_session:
            flush()
            current_session = session_id
            turns = []
        if role == "user":
            turns.append({"at": float(stamp or 0.0), "answered": False, "skills": set()})
        elif role == "assistant" and turns and not tool_name and isinstance(content, str) and content.strip():
            turns[-1]["answered"] = True
        elif role == "tool" and tool_name == "skill_view" and turns and content:
            try:
                data = json.loads(content)
            except ValueError:  # TRUSTED: malformed tool output is not a valid skill_view load
                continue
            if isinstance(data, dict) and data.get("success") is True and data.get("name") in agent_hooks.NAMES:
                turns[-1]["skills"].add(data["name"])
    flush()
    return {"service": "hermes", "files": session_count, "answers": answers, "loads": loads, "called": called,
            "rate": round(called / answers, 3) if answers else None, "gated": False}


def summarize(home: Path, days: float, gate_hours: float = 24, now: float | None = None,
              env: str = "local") -> dict:
    """Rates over `days`; gate violations over the last `gate_hours` (what is wrong now, not last month)."""
    clock = now if now is not None else time.time()
    cutoff = clock - days * 86400
    unreadable: list[str] = []
    services = summarize_services(home, cutoff, unreadable)
    return {"env": env, "services": services, "unreadable": unreadable,
            **gate_summary(home, days, gate_hours, clock)}


def summarize_services(home: Path, cutoff: float, unreadable: list[str]) -> list[dict]:
    """Collect local service usage without running the gate-ledger dbt aggregation."""
    services = [service_row(service, roots, pattern, cutoff, unreadable)
                for service, (roots, pattern) in sources(home).items()]
    hermes_row = hermes_service_row(home / ".hermes/state.db", cutoff, unreadable)
    if hermes_row is not None:
        services.append(hermes_row)
    return services


def unmeasured_services(measured: set[str]) -> list[dict[str, str]]:
    return [{"service": name, "reason": reason} for name, reason in UNMEASURED.items() if name not in measured]


def wsl_summaries(days: float) -> list[dict]:
    """Run this script inside the default distro for each user; a stopped distro is not started."""
    if not agent_hooks.WINDOWS or not shutil.which("wsl.exe"):
        return []
    running = subprocess.run(["wsl.exe", "-l", "--running", "-q"], capture_output=True, timeout=30)
    if not running.stdout.replace(b"\0", b"").strip():
        return [{"env": f"wsl:{user}", "unreadable": ["WSL is not running; its logs were not read"]}
                for user in WSL_USERS]
    script = Path(__file__).resolve()
    inside = "/mnt/" + script.drive[0].lower() + script.as_posix()[2:]
    reports = []
    for user in WSL_USERS:
        try:
            done = subprocess.run(["wsl.exe", "-u", user, "--cd", "~", "--exec", "bash", "-lc",
                                   f"uv run --offline --no-project --no-python-downloads --python 3.12 "
                                   f"python -B '{inside}' --days {days} --no-wsl --json"],
                                  capture_output=True, timeout=WSL_LIMIT)
        except subprocess.TimeoutExpired:  # reported as unreadable, the other environments still count
            reports.append({"env": f"wsl:{user}", "unreadable": [f"no finish within {WSL_LIMIT}s"]})
            continue
        output = done.stdout.decode("utf-8", "replace").strip()
        if done.returncode not in (0, 1) or not output:
            reason = done.stderr.decode("utf-8", "replace").strip()[-300:] or f"exit {done.returncode}, no output"
            reports.append({"env": f"wsl:{user}", "unreadable": [reason]})
            continue
        reports += [{**report, "env": f"wsl:{user}"}
                    for report in json.loads(output.splitlines()[-1])["environments"]]
    return reports


def percent(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1%}"


def render(report: dict) -> list[str]:
    lines = [f"window: last {report['window_days']:g} days",
             f"{'env':10} {'service':7} {'answers':>7} {'loads':>6} {'called':>6} {'rate':>6}  files"]
    for env in report["environments"]:
        for row in env.get("services", []):
            lines.append(f"{env['env']:10} {row['service']:7} {row['answers']:7} {row['loads']:6} "
                         f"{row['called']:6} {percent(row['rate']):>6}  {row['files'] or 'no log'}")
        for agent, gate in env.get("gate", {}).items():
            lines.append(f"{env['env']:10} gate {agent}: {gate['counts']} "
                         f"read at stop {gate['counts'].get('pass', 0)}/{gate['decisions']} "
                         f"= {percent(gate['pass_rate'])}")
        for item in env.get("excluded", []):
            state = "excluded" if item["applied"] else f"NOT excluded (expected {item['expect']})"
            lines.append(f"{env['env']:10} {state}: {item['matched']} lines {item['counts']} agent={item['agent']} "
                         f"session={item['session']} {item['from']}..{item['to']} reason: {item['reason']}")
        for item in env.get("unverified", []):
            lines.append(f"{env['env']:10} origin unverified (counted): {item['matched']} lines {item['counts']} "
                         f"agent={item['agent']} {item['from']}..{item['to']} reason: {item['reason']}")
        for item in env.get("split", []):
            lines.append(f"{env['env']:10} split {item['agent']} at {item['at']} ({item['reason']}): "
                         f"before {item['before']['counts']} {percent(item['before']['pass_rate'])}, "
                         f"after {item['after']['counts']} {percent(item['after']['pass_rate'])}")
        lines += [f"{env['env']:10} UNREADABLE {reason}" for reason in env["unreadable"]]
    lines += [f"unmeasured {item['service']}: {item['reason']}" for item in report["unmeasured"]]
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--days", type=float, default=30)
    parser.add_argument("--home", type=Path, help="alternate home; no WSL calls")
    parser.add_argument("--no-wsl", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    local = "windows" if agent_hooks.WINDOWS else "local"
    environments = [summarize(args.home or Path.home(), args.days, env=local)]
    if args.home is None and not args.no_wsl:
        environments += wsl_summaries(args.days)
    measured = {row["service"] for env in environments for row in env.get("services", [])}
    report = {"window_days": args.days, "environments": environments,
              "unmeasured": unmeasured_services(measured)}
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(json.dumps(report, ensure_ascii=False) if args.json else "\n".join(render(report)))
    return 1 if any(env["unreadable"] for env in environments) else 0


if __name__ == "__main__":
    sys.exit(main())
