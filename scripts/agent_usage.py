"""How often Kafstyler was actually called: 0-token, read-only count over local session logs.

    agent_usage.py [--days N] [--home DIR] [--no-wsl] [--json]

Per environment (this machine, and each WSL user of the default distro) and service:
  answers  turns (one user prompt) that the model answered, prompt inside the window
  loads    skills read in those turns, counted once per turn and skill
  rate     answers whose own turn read a skill / answers
  covered  answers whose session had read a skill by then / answers (what the Stop gate enforces)
A read is what agent_gate counts (agent_gate.note_loads). Services whose log shape is not read here
are listed under unmeasured, a source that cannot be read is listed as unreadable (exit 1); neither
is ever counted as zero.

The gate ledger (~/.kafstyler/gate.jsonl) is one line per Stop decision. ~/.kafstyler/usage-rules.json
(optional, local, the ledger is never edited) marks ledger lines of one machine:
  {"exclude":    [{agent, session, from, to, expect: {outcome: n}, reason}],  left out of the counts
   "unverified": [{agent, session, from, to, reason}],                        counted and also listed
   "split":      [{agent, at, reason}]}                                       before/after counts
An exclude rule whose matching lines differ from `expect` is not applied, and says so.

Stdlib only.
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import agent_gate
import agent_hooks

UNMEASURED = {
    "hermes": "session export needs the hermes CLI; transcript shape not read here",
    "antigravity": "transcript tool-call shape not verified; numbers would be guesses",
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
INJECTED = ("<local-command", "[Request interrupted")  # Claude user lines that ask for no answer


def is_prompt(value: dict, agent: str) -> bool:
    """A real user prompt, not a tool result, harness injection or the assistant's own turn."""
    if agent == "claude":
        if value.get("type") != "user" or any(value.get(k) for k in ("isMeta", "isSidechain", "isCompactSummary")):
            return False
        content = (value.get("message") or {}).get("content")
        if isinstance(content, list):
            content = "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
        return isinstance(content, str) and bool(content.strip()) and not content.startswith(INJECTED)
    if agent == "codex":
        return value.get("type") == "event_msg" and (value.get("payload") or {}).get("type") == "task_started"
    if agent == "pi":
        return value.get("type") == "message" and (value.get("message") or {}).get("role") == "user"
    return False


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
    """One dict per user prompt: time, answered, skills read in the turn, and read by the session so far.

    Streamed line by line (logs can be huge).
    """
    turns: list[dict] = []
    loads: dict = {}
    seen = False
    mtime = path.stat().st_mtime

    def close() -> None:
        nonlocal seen
        if turns:
            turns[-1]["skills"] = set().union(*loads.values()) if loads else set()
            seen = seen or bool(turns[-1]["skills"])
            turns[-1]["covered"] = seen
        else:
            seen = seen or bool(loads)  # a skill invoked by the line before the first counted prompt

    with path.open(encoding="utf-8", errors="replace") as lines:
        for line in lines:
            try:
                value = json.loads(line)
            except ValueError:  # TRUSTED: a partly written last line is skipped, not counted as a prompt
                continue
            if not isinstance(value, dict):
                continue
            if is_prompt(value, agent):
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
    answers = loads = called = covered = 0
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
                covered += turn["covered"]
    return {"service": service, "files": len(files), "answers": answers, "loads": loads, "called": called,
            "rate": round(called / answers, 3) if answers else None, "covered": covered,
            "covered_rate": round(covered / answers, 3) if answers else None, "gated": service in GATED}


def rule_matches(rule: dict, entry: dict, at: float) -> bool:
    return (entry["agent"], entry["session"]) == (rule["agent"], rule["session"]) \
        and when_offset(rule["from"]) <= at <= when_offset(rule["to"])


def when_offset(stamp: str) -> float:
    return datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%S%z").timestamp()


def shown(counts: Counter) -> dict:
    total = sum(counts.values())
    return {"counts": dict(counts), "decisions": total,
            "pass_rate": round(counts["pass"] / total, 3) if total else None}


def gate_summary(home: Path, cutoff: float, gate_cutoff: float) -> dict:
    base = home / agent_hooks.MARK
    ledger, rules_file = base / "gate.jsonl", base / "usage-rules.json"
    rules = json.loads(rules_file.read_text(encoding="utf-8-sig")) if rules_file.is_file() else {}
    entries = [(when_offset(e["at"]), e) for e in
               map(json.loads, ledger.read_text(encoding="utf-8").splitlines() if ledger.is_file() else [])]
    excluded, dropped = [], set()
    for rule in rules.get("exclude", []):
        hits = [i for i, (at, e) in enumerate(entries) if rule_matches(rule, e, at)]
        counts = dict(Counter(entries[i][1]["outcome"] for i in hits))
        applied = counts == rule["expect"]
        if applied:
            dropped.update(hits)
        excluded.append({**rule, "matched": len(hits), "counts": counts, "applied": applied})
    unverified = []
    for rule in rules.get("unverified", []):
        counts = Counter(e["outcome"] for at, e in entries if rule_matches(rule, e, at))
        unverified.append({**rule, "matched": sum(counts.values()), "counts": dict(counts)})
    kept = [(at, e) for i, (at, e) in enumerate(entries) if i not in dropped and at >= cutoff]
    by_agent: dict[str, Counter] = {}
    for at, e in kept:
        by_agent.setdefault(e["agent"], Counter())[e["outcome"]] += 1
    split = [{**rule,
              "before": shown(Counter(e["outcome"] for at, e in kept
                                      if e["agent"] == rule["agent"] and at < when_offset(rule["at"]))),
              "after": shown(Counter(e["outcome"] for at, e in kept
                                     if e["agent"] == rule["agent"] and at >= when_offset(rule["at"])))}
             for rule in rules.get("split", [])]
    violations = sum(1 for at, e in kept if at >= gate_cutoff and e["outcome"] in ("unloaded", "fault"))
    return {"gate": {agent: shown(counts) for agent, counts in by_agent.items()}, "excluded": excluded,
            "unverified": unverified, "split": split, "violations": violations}


def summarize(home: Path, days: float, gate_hours: float = 24, now: float | None = None,
              env: str = "local") -> dict:
    """Rates over `days`; gate violations over the last `gate_hours` (what is wrong now, not last month)."""
    clock = now if now is not None else time.time()
    cutoff = clock - days * 86400
    unreadable: list[str] = []
    services = [service_row(service, roots, pattern, cutoff, unreadable)
                for service, (roots, pattern) in sources(home).items()]
    return {"env": env, "services": services, "unreadable": unreadable,
            **gate_summary(home, cutoff, clock - gate_hours * 3600)}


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
                                   f"python3 -B '{inside}' --days {days} --no-wsl --json"],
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
             f"{'env':10} {'service':7} {'answers':>7} {'loads':>6} {'called':>6} {'rate':>6} "
             f"{'covered':>7} {'cov.rate':>8}  files"]
    for env in report["environments"]:
        for row in env.get("services", []):
            lines.append(f"{env['env']:10} {row['service']:7} {row['answers']:7} {row['loads']:6} "
                         f"{row['called']:6} {percent(row['rate']):>6} {row['covered']:7} "
                         f"{percent(row['covered_rate']):>8}  {row['files'] or 'no log'}")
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
    report = {"window_days": args.days, "environments": environments,
              "unmeasured": [{"service": name, "reason": reason} for name, reason in UNMEASURED.items()]}
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(json.dumps(report, ensure_ascii=False) if args.json else "\n".join(render(report)))
    return 1 if any(env["unreadable"] for env in environments) else 0


if __name__ == "__main__":
    sys.exit(main())
