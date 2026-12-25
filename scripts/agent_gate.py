"""Stop gate: a turn cannot end until a Kafstyler skill was read in its session.

    agent_gate.py stop --agent claude|codex       Stop hook, hook JSON on stdin
    agent_gate.py check --agent NAME --transcript FILE [--stop-active] [--mode MODE]   pi extension and tests

Decisions per stop: pass (a skill was read, nothing printed), blocked (the stop is refused once,
with the reason fed back to the model), unloaded (still no skill after the forced continuation:
allowed so the loop ends, recorded), fault (the gate could not read its input: refused once with
the error text when it is the first stop, otherwise exit 1 so the error shows). Every decision is
appended to ~/.kafstyler/gate.jsonl, the ledger `agent_usage.py` reads.

Runs nobody is talking to are not gated and not recorded (decision `skip`), because the forced
continuation replaces the requested output: pi's print and json modes, and an Orca automation run.
Orca drives pi in rpc mode for both people and automations, so the latter is told apart by the line
Orca puts in the message it sends for an automation run.

Stdlib only. Loads are counted from tool calls in the transcript only; a hook file or an
instruction line is not a load.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time
import traceback

import agent_hooks

LEDGER = Path.home() / agent_hooks.MARK / "gate.jsonl"


def reason() -> str:
    """The text the model reads when a stop is refused: a concrete file to read, not only a tool name."""
    names = ", ".join(entry.split("=")[0] for entry in agent_hooks.SKILLS)
    return ("Kafstyler gate: this session has not read a kafstyler skill, so the answer cannot end yet. "
            f"Read one now with a file read or shell command, for example: cat {(agent_hooks.ROOT / 'skills').as_posix()}"
            f"/<name>/SKILL.md, where <name> is one of {names}. Then finish the answer.")


def loaded_skills(text: str) -> set[str]:
    """Skill names read through a tool call in a JSONL transcript (catalog echoes never count)."""
    found: set[str] = set()
    for line in text.splitlines():
        try:
            value = json.loads(line)
        except ValueError:  # TRUSTED: transcript lines that are not JSON carry no tool call
            continue
        for call in agent_hooks.tool_calls(value):
            found.update(a or b for a, b in agent_hooks.LOADED.findall(call.replace("\\\\", "/")))
    return found


UNATTENDED_MODES = ("print", "json")  # pi's ctx.mode for `pi -p`, with and without `--mode json`
AUTOMATION_LINE = "[Orca sent this automation run. No person sent a new message.]"


def last_user_text(text: str) -> str:
    """The newest user message of a pi session transcript."""
    found = ""
    for line in text.splitlines():
        try:
            value = json.loads(line)
        except ValueError:  # TRUSTED: transcript lines that are not JSON carry no message
            continue
        message = value.get("message") if isinstance(value, dict) else None
        if isinstance(message, dict) and message.get("role") == "user":
            content = message.get("content")
            found = content if isinstance(content, str) else "\n".join(
                block.get("text", "") for block in content or [] if block.get("type") == "text")
    return found


def unattended(mode: str | None, transcript: Path | None) -> bool:
    """True when no person reads this run; any other or unknown mode stays gated."""
    if mode in UNATTENDED_MODES:
        return True
    if mode != "rpc" or transcript is None or not transcript.is_file():
        return False
    return AUTOMATION_LINE in last_user_text(transcript.read_text(encoding="utf-8", errors="replace")).splitlines()


def decide(transcript: Path | None, stop_active: bool) -> tuple[str, list[str]]:
    if transcript is None or not transcript.is_file():
        raise FileNotFoundError(f"transcript not readable: {transcript}")
    loaded = sorted(loaded_skills(transcript.read_text(encoding="utf-8", errors="replace")))
    if loaded:
        return "pass", loaded
    return ("unloaded" if stop_active else "blocked"), loaded


def record(agent: str, session: str, outcome: str, detail: str = "") -> None:
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    line = {"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "agent": agent, "session": session,
            "outcome": outcome, "detail": detail}
    with LEDGER.open("a", encoding="utf-8") as ledger:
        ledger.write(json.dumps(line, ensure_ascii=False) + "\n")


def main(argv: list[str] | None = None, stdin=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    modes = parser.add_subparsers(dest="mode", required=True)
    stop = modes.add_parser("stop")
    stop.add_argument("--agent", required=True, choices=("claude", "codex"))
    check = modes.add_parser("check")
    check.add_argument("--agent", required=True)
    check.add_argument("--transcript", type=Path, required=True)
    check.add_argument("--stop-active", action="store_true")
    check.add_argument("--mode", dest="run_mode", help="pi ctx.mode: tui, rpc, json or print")
    args = parser.parse_args(argv)

    if args.mode == "stop":
        payload = json.load(stdin or sys.stdin)  # a malformed hook input is a fault, shown below
        agent = args.agent
        transcript = Path(payload["transcript_path"]) if payload.get("transcript_path") else None
        session, active = str(payload.get("session_id", "?")), bool(payload.get("stop_hook_active"))
    else:
        agent, transcript, session, active = args.agent, args.transcript, "-", args.stop_active
        if unattended(args.run_mode, transcript):
            print(json.dumps({"outcome": "skip", "decision": "allow"}))
            return 0

    try:
        outcome, loaded = decide(transcript, active)
        fault = ""
    except (OSError, ValueError, KeyError) as error:  # FAULT: surfaced below, never a silent pass
        outcome, loaded, fault = "fault", [], f"{type(error).__name__}: {error}"
        traceback.print_exc(file=sys.stderr)
    record(agent, session, outcome, fault or ",".join(loaded))

    if outcome == "fault" and active:
        return 1  # the forced continuation already happened: a visible non-blocking error, no loop
    if outcome in ("blocked", "fault"):
        text = reason() if not fault else f"{reason()} Gate fault, fix scripts/agent_gate.py: {fault}"
        if args.mode == "stop":
            print(json.dumps({"decision": "block", "reason": text}, ensure_ascii=False))
        else:
            print(json.dumps({"outcome": outcome, "decision": "block", "reason": text}, ensure_ascii=False))
        return 0
    if args.mode == "check":
        print(json.dumps({"outcome": outcome, "decision": "allow", "loaded": loaded}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
