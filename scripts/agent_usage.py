"""How often a Kafstyler skill was actually read: 0-token count over local session logs.

    agent_usage.py [--days N] [--home DIR] [--json]

Per service: sessions = transcript files with at least one real user prompt inside the window;
loaded = those whose tool calls read a kafstyler skill (agent_gate.loaded_skills). Services whose
log shape is not read here are listed under unmeasured with the reason, never counted as zero.
The gate ledger (~/.kafstyler/gate.jsonl) gives the per-turn outcome of the Stop gate.

Stdlib only. Reads files; spends no model tokens.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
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
GATED = ("claude", "codex", "pi")  # services with a Stop gate: their ledger lines are the per-turn truth


def is_prompt(value: dict, agent: str) -> bool:
    """A real user prompt, not a tool result, harness injection or the assistant's own turn."""
    if agent == "claude":
        content = (value.get("message") or {}).get("content") if value.get("type") == "user" else None
        if isinstance(content, str):
            return bool(content.strip())
        return isinstance(content, list) and any(b.get("type") == "text" for b in content if isinstance(b, dict))
    if agent == "codex":
        return value.get("type") == "event_msg" and (value.get("payload") or {}).get("type") == "task_started"
    if agent == "pi":
        return value.get("type") == "message" and (value.get("message") or {}).get("role") == "user"
    return False


def session_stats(path: Path, agent: str) -> tuple[bool, bool]:
    """(has a user prompt, read a kafstyler skill) for one transcript, streamed line by line (logs can be huge)."""
    prompted = loaded = False
    with path.open(encoding="utf-8", errors="replace") as lines:
        for line in lines:
            try:
                value = json.loads(line)
            except ValueError:  # TRUSTED: a partly written last line is skipped, not counted as a prompt
                continue
            if not isinstance(value, dict):
                continue
            prompted = prompted or is_prompt(value, agent)
            loaded = loaded or bool(agent_gate.loaded_skills(line))
    return prompted, loaded


def sources(home: Path) -> dict[str, list[Path]]:
    return {
        "claude": [p for p in (home / ".claude/projects").rglob("*.jsonl") if "subagents" not in p.parts],
        "codex": [*(home / ".codex/sessions").rglob("rollout-*.jsonl"),
                  *(home / "AppData/Roaming/orca/codex-runtime-home/home/sessions").rglob("rollout-*.jsonl")],
        "pi": list((home / ".pi/agent/sessions").rglob("*.jsonl")),
    }


def summarize(home: Path, days: float, gate_hours: float = 24, now: float | None = None) -> dict:
    """Rates over `days`; gate violations over the last `gate_hours` (what is wrong now, not last month)."""
    clock = now if now is not None else time.time()
    cutoff = clock - days * 86400
    gate_cutoff = clock - gate_hours * 3600
    services = []
    for agent, files in sources(home).items():
        recent = [p for p in files if p.stat().st_mtime >= cutoff]
        stats = [session_stats(p, agent) for p in recent]
        sessions = [s for s in stats if s[0]]
        loaded = sum(1 for s in sessions if s[1])
        services.append({"service": agent, "files": len(files), "in_window": len(recent),
                         "sessions": len(sessions), "loaded": loaded,
                         "rate": round(loaded / len(sessions), 3) if sessions else None,
                         "gated": agent in GATED})
    gate: dict[str, dict[str, int]] = {}
    violations = 0
    ledger = home / agent_hooks.MARK / "gate.jsonl"
    for line in (ledger.read_text(encoding="utf-8").splitlines() if ledger.is_file() else []):
        entry = json.loads(line)
        at = time.mktime(time.strptime(entry["at"][:19], "%Y-%m-%dT%H:%M:%S"))
        if at < cutoff:
            continue
        counts = gate.setdefault(entry["agent"], {})
        counts[entry["outcome"]] = counts.get(entry["outcome"], 0) + 1
        if at >= gate_cutoff and entry["outcome"] in ("unloaded", "fault"):
            violations += 1
    unmeasured = [{"service": name, "reason": reason} for name, reason in UNMEASURED.items()]
    return {"window_days": days, "gate_hours": gate_hours, "services": services, "gate": gate,
            "unmeasured": unmeasured, "violations": violations}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--days", type=float, default=30)
    parser.add_argument("--home", type=Path, default=Path.home())
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    report = summarize(args.home, args.days)
    if args.json:
        print(json.dumps(report, ensure_ascii=False))
        return 0
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    for row in report["services"]:
        rate = "n/a" if row["rate"] is None else f"{row['rate']:.1%}"
        print(f"{row['service']:8} sessions={row['sessions']:4} loaded={row['loaded']:4} rate={rate:>6} "
              f"gated={row['gated']} (files={row['files']}, in window={row['in_window']})")
    for name, counts in report["gate"].items():
        print(f"gate {name:8} {counts}")
    for item in report["unmeasured"]:
        print(f"unmeasured {item['service']}: {item['reason']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
