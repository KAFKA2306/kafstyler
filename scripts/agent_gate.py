"""Stop gate: a turn cannot end until a Kafstyler skill was read in that turn.

    agent_gate.py stop --agent claude|codex|antigravity   Stop hook, hook JSON on stdin
    agent_gate.py check --agent NAME --transcript FILE [--stop-active] [--mode MODE]   pi extension and tests

Decisions per stop: pass (a skill was read, nothing printed), blocked (the stop is refused,
with the reason fed back to the model), unloaded (still no skill after MAX_REFUSALS refusals in the
turn: allowed so the loop ends, recorded), fault (the gate could not read its input: refused once with
the error text when it is the first stop, otherwise exit 1 so the error shows; a run that saves no
transcript always ends this way, because there is nothing to read). Every decision is
appended to ~/.kafstyler/gate.jsonl, the ledger `agent_usage.py` reads.

Antigravity (hooks.json Stop) has its own contract: camelCase input, `{"decision": "continue"}` refuses
the stop and `{"decision": ""}` allows it. Only the main conversation's finished answer is gated: a
subagent's stop, a cancel, an error or a limit is allowed and not recorded.

Runs nobody is talking to are not gated and not recorded (decision `skip`), because the forced
continuation replaces the requested output: pi's print and json modes, and an Orca automation run.
Orca drives pi in rpc mode for both people and automations, so the latter is told apart by the line
Orca puts in the message it sends for an automation run.

A turn starts at the latest user input (is_user_input): a message from whoever drives the session.
Tool results, hook feedback, compaction summaries and background-task notices are not one, so a read
before them still counts, and a read before the latest user input never does.

Hook input is read as bytes: a Windows hook's stdin decodes as the console code page, not UTF-8.

Stdlib only. A load is a successful read of skills/<name>/SKILL.md (read tool, or a shell command
that prints the file), the Skill tool, or a skill the user invoked as a slash command. A hook file,
an instruction line, an edit, a listing, a mention or a tool result that quotes the path is not one.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys
import time
import traceback

import agent_hooks

LEDGER = Path.home() / agent_hooks.MARK / "gate.jsonl"


def reason() -> str:
    """The text the model reads when a stop is refused: a concrete file to read, not only a tool name."""
    names = ", ".join(entry.split("=")[0] for entry in agent_hooks.SKILLS)
    return ("Kafstyler gate: no kafstyler skill was read since the latest user message, so the answer cannot "
            "end yet. A read from an earlier turn does not count. "
            f"Read one now with a file read or shell command, for example: cat {(agent_hooks.ROOT / 'skills').as_posix()}"
            f"/<name>/SKILL.md, where <name> is one of {names}. Then finish the answer.")


NAME = "(" + "|".join(agent_hooks.NAMES) + ")"
SKILL_FILE = re.compile(r"skills[\\/]+(?:kafstyler[\\/]+)?" + NAME + r"[\\/]+SKILL\.md")
INVOKED = re.compile("<command-message>kafstyler:" + NAME + "</command-message>")  # Claude's slash-command line
READ_TOOLS = ("read", "read_file", "read_text_file", "readfile", "view", "view_file")
SHELL_TOOLS = ("bash", "powershell", "shell", "shell_command", "exec", "exec_command", "local_shell",
               "local_shell_call", "run_shell_command", "run_command", "terminal")
AGY_FAILED = ("ERROR", "CANCELED", "INVALID")  # status of an Antigravity tool result that did not happen
# Antigravity stops that end no answer: forcing these to continue would override a cancel or a limit
AGY_NO_ANSWER = ("ERROR", "USER_CANCELED", "MAX_INVOCATIONS", "MAX_FORCED_INVOCATIONS",
                 "MAX_TOKEN_BUDGET_EXCEEDED", "TERMINAL_CUSTOM_HOOK")
PRINTS_A_FILE = re.compile(r"(?<![\w.-])(?:cat|type|sed|head|tail|less|more|bat|nl|awk|gc|[Gg]et-[Cc]ontent|"
                           r"git(?:\s+-C\s+\S+)?\s+show)(?![\w-])")


def call_reads(call: dict) -> set[str]:
    """The skills one tool invocation reads. Writing, listing or mentioning a skill is not reading it."""
    name = str(call.get("name") or call.get("toolName") or call.get("type") or "").split("__")[-1].lower()
    args = next((call[key] for key in ("input", "arguments", "args", "action") if call.get(key) is not None), "")
    if name == "skill":
        skill = args.get("skill", "") if isinstance(args, dict) else ""
        return set(re.findall("^kafstyler:" + NAME + "$", skill))
    if name in SHELL_TOOLS:
        if isinstance(args, dict):
            args = next((args[key] for key in ("command", "cmd", "script", "CommandLine") if args.get(key)), args)
        if isinstance(args, list):
            args = " ".join(map(str, args))
        text = args if isinstance(args, str) else json.dumps(args)
        return set(SKILL_FILE.findall(text)) if PRINTS_A_FILE.search(text) else set()
    if name in READ_TOOLS:
        return set(SKILL_FILE.findall(args if isinstance(args, str) else json.dumps(args)))
    return set()


def failed_calls(value):
    """Ids of tool calls this line reports as failed (Claude tool_result, pi toolResult)."""
    if isinstance(value, dict):
        if value.get("is_error") is True and value.get("tool_use_id"):
            yield value["tool_use_id"]
        if value.get("isError") is True and value.get("toolCallId"):
            yield value["toolCallId"]
        value = list(value.values())
    if isinstance(value, list):
        for item in value:
            yield from failed_calls(item)


def note_loads(value, loads: dict) -> None:
    """Fold one transcript entry into `loads` (call id -> skills read); a failed result removes its call."""
    if not isinstance(value, dict):
        return
    if value.get("type") == "PLANNER_RESPONSE":  # Antigravity: k calls, their results are the next k steps
        for offset, call in enumerate(value.get("tool_calls") or [], 1):
            names = call_reads(call)
            if names:
                loads[value["step_index"] + offset] = names
        return
    if value.get("type") == "GENERIC" and value.get("status") in AGY_FAILED:
        loads.pop(value.get("step_index"), None)
    for call in agent_hooks.call_objects(value):
        names = call_reads(call)
        if names:
            loads[call.get("id") or call.get("call_id") or len(loads)] = names
    for call_id in failed_calls(value):
        loads.pop(call_id, None)
    if value.get("type") == "user":  # the user ran /kafstyler:<name>: the harness injects the skill body
        content = (value.get("message") or {}).get("content")
        match = INVOKED.match(content) if isinstance(content, str) else None
        if match:
            loads[f"invoked:{match.group(1)}"] = {match.group(1)}


# A transcript line without one of these can neither be a read nor report a failed one; it is not parsed.
READ_MARKS = ("SKILL.md", "kafstyler:", "is_error", "isError", *(f'"{status}"' for status in AGY_FAILED))
INPUT_MARKS = ('"user"', "task_started", "queued_command", "USER_INPUT")  # without one of these a line is no user input
# Claude user lines the harness writes itself: local commands, task notices, interrupts
HARNESS_TEXT = ("<local-command", "<command-name>", "<task-notification", "[Request interrupted")
CODEX_CONTEXT = ("<", "# AGENTS.md")  # Codex injects context and hook feedback as user messages


def text_of(content) -> str:
    if isinstance(content, str):
        return content
    return "\n".join(block.get("text", "") for block in content or []
                     if isinstance(block, dict) and block.get("type") in ("text", "input_text"))


def is_user_input(value: dict) -> bool:
    """True for the transcript entry that starts a turn (the four transcript shapes do not overlap)."""
    kind = value.get("type")
    if kind == "USER_INPUT":  # Antigravity; hook and system messages are SYSTEM_MESSAGE
        return value.get("source") == "USER_EXPLICIT"
    if kind == "event_msg":  # Codex: a new turn
        return (value.get("payload") or {}).get("type") == "task_started"
    if kind == "response_item":  # Codex: a message typed while a turn is running
        payload = value.get("payload") or {}
        return (payload.get("type") == "message" and payload.get("role") == "user"
                and not text_of(payload.get("content")).startswith(CODEX_CONTEXT))
    if kind == "attachment":  # Claude: a message typed while a turn is running
        queued = value.get("attachment") or {}
        return queued.get("type") == "queued_command" and queued.get("commandMode") == "prompt"
    if kind == "message":  # pi
        return (value.get("message") or {}).get("role") == "user"
    if kind != "user" or any(value.get(key) for key in ("isMeta", "isSidechain", "isCompactSummary")):
        return False
    if (value.get("origin") or {}).get("kind") == "task-notification":
        return False
    content = (value.get("message") or {}).get("content")
    blocks = [block.get("type") for block in content if isinstance(block, dict)] if isinstance(content, list) else []
    if "tool_result" in blocks:
        return False
    text = text_of(content)
    return "image" in blocks or bool(text.strip()) and not text.startswith(HARNESS_TEXT)


def loaded_skills(text: str) -> set[str]:
    """Skill names a JSONL transcript shows as read since the latest user input."""
    turn = []  # newest first, back to and including the user input
    for line in reversed(text.split("\n")):  # not splitlines: JSON strings may hold U+2028
        if not any(mark in line for mark in (*READ_MARKS, *INPUT_MARKS)):
            continue
        try:
            value = json.loads(line)
        except ValueError:  # TRUSTED: transcript lines that are not JSON carry no tool call
            continue
        if not isinstance(value, dict):
            continue
        turn.append(value)
        if is_user_input(value):
            break
    else:
        raise ValueError("no user input found in the transcript, so the current turn cannot be told apart")
    loads: dict = {}
    for value in reversed(turn):
        note_loads(value, loads)
    return set().union(*loads.values()) if loads else set()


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
    if mode != "rpc" or transcript is None or not agent_hooks.long_path(transcript).is_file():
        return False
    return AUTOMATION_LINE in last_user_text(agent_hooks.long_path(transcript).read_text(encoding="utf-8", errors="replace")).splitlines()


def assistant_text_of(value: dict) -> str | None:
    """Assistant message text from one transcript entry, or None if not an assistant message."""
    kind = value.get("type")
    if kind == "PLANNER_RESPONSE":  # Antigravity
        content = value.get("content")
        return content if isinstance(content, str) else None
    if kind == "response_item":  # Codex
        payload = value.get("payload") or {}
        if payload.get("type") == "message" and payload.get("role") == "assistant":
            return "\n".join(block.get("text", "") for block in (payload.get("content") or [])
                             if isinstance(block, dict) and block.get("type") in ("text", "output_text"))
        return None
    message = value.get("message")
    if isinstance(message, dict) and message.get("role") == "assistant":  # Claude, pi
        return text_of(message.get("content"))
    return None


def is_no_reply_turn(text: str) -> bool:
    """True when the current turn's final assistant response is literally NO_REPLY."""
    for line in reversed(text.split("\n")):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except ValueError:  # TRUSTED: non-JSON lines carry no assistant message
            continue
        if not isinstance(value, dict):
            continue
        if is_user_input(value):
            return False
        reply = assistant_text_of(value)
        if reply is not None:
            return reply.strip() == "NO_REPLY"
    return False


def decide(transcript: Path | None, stop_active: bool) -> tuple[str, list[str]]:
    if transcript is None or not agent_hooks.long_path(transcript).is_file():
        raise FileNotFoundError(f"transcript not readable: {transcript}")
    transcript = agent_hooks.long_path(transcript)
    text = transcript.read_text(encoding="utf-8", errors="replace")
    loaded = sorted(loaded_skills(text))
    if loaded:
        return "pass", loaded
    if is_no_reply_turn(text):
        return "skip", []
    return ("unloaded" if stop_active else "blocked"), loaded


def refusals(agent: str, session: str) -> int:
    """Consecutive refusals this session got last, from the ledger."""
    count = 0
    for line in (LEDGER.read_text(encoding="utf-8").splitlines() if LEDGER.is_file() else []):
        if session in line:
            entry = json.loads(line)
            if (entry["agent"], entry["session"]) == (agent, session):
                count = count + 1 if entry["outcome"] == "blocked" else 0
    return count


def has_passed(agent: str, session: str) -> bool:
    """True when this (agent, session) has already recorded a pass in the ledger."""
    if not session or session in ("-", "?"):
        return False
    for line in (LEDGER.read_text(encoding="utf-8").splitlines() if LEDGER.is_file() else []):
        if session in line:
            entry = json.loads(line)
            if (entry["agent"], entry["session"]) == (agent, session) and entry["outcome"] == "pass":
                return True
    return False


def stop_gate_disabled() -> bool:
    """True when KAFSTYLER_STOP_GATE turns off the Stop gate (PreInvocation hint only)."""
    return os.environ.get("KAFSTYLER_STOP_GATE", "").strip().lower() in ("0", "false", "off", "no")


def record(agent: str, session: str, outcome: str, detail: str = "", run_mode: str | None = None) -> None:
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    line = {"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "agent": agent, "session": session,
            "outcome": outcome, "detail": detail}
    if run_mode is not None:
        line["run_mode"] = run_mode
    with LEDGER.open("a", encoding="utf-8") as ledger:
        ledger.write(json.dumps(line, ensure_ascii=False) + "\n")


def main(argv: list[str] | None = None, stdin=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    modes = parser.add_subparsers(dest="mode", required=True)
    stop = modes.add_parser("stop")
    stop.add_argument("--agent", required=True, choices=("claude", "codex", "antigravity"))
    check = modes.add_parser("check")
    check.add_argument("--agent", required=True)
    check.add_argument("--transcript", type=Path, required=True)
    check.add_argument("--stop-active", action="store_true")
    check.add_argument("--mode", dest="run_mode", help="pi ctx.mode: tui, rpc, json or print")
    check.add_argument("--session", help="session identifier to record in gate.jsonl")
    args = parser.parse_args(argv)

    agy = args.mode == "stop" and args.agent == "antigravity"
    if args.mode == "stop":
        payload = json.loads((stdin or sys.stdin.buffer).read())  # malformed input raises: shown by the harness
        agent = args.agent
        keys = (("transcriptPath", "conversationId", "continuationActive") if agy
                else ("transcript_path", "session_id", "stop_hook_active"))
        transcript = Path(payload[keys[0]]) if payload.get(keys[0]) else None
        session, active = str(payload.get(keys[1], "?")), bool(payload.get(keys[2]))
        if agy and (payload.get("terminationReason") in AGY_NO_ANSWER
                    or payload.get("rootConversationId", session) != session):  # no answer, or a subagent's
            print(json.dumps({"decision": ""}))
            return 0
    else:
        agent, transcript, session, active = args.agent, args.transcript, args.session or "-", args.stop_active
        if unattended(args.run_mode, transcript):
            print(json.dumps({"outcome": "skip", "decision": "allow"}))
            return 0

    if stop_gate_disabled():
        record(agent, session, "skip", "stop_gate_disabled",
               run_mode=args.run_mode if args.mode == "check" else None)
        if args.mode == "check":
            print(json.dumps({"outcome": "skip", "decision": "allow", "loaded": [], "reason": "stop_gate_disabled"}))
        elif agy:
            print(json.dumps({"decision": ""}))
        return 0

    if has_passed(agent, session):
        record(agent, session, "skip", "session_sticky",
               run_mode=args.run_mode if args.mode == "check" else None)
        if args.mode == "check":
            print(json.dumps({"outcome": "skip", "decision": "allow", "loaded": [], "reason": "session_sticky"}))
        elif agy:
            print(json.dumps({"decision": ""}))
        return 0

    try:
        spent = active and (args.mode == "check" or refusals(agent, session) >= agent_hooks.MAX_REFUSALS)
        outcome, loaded = decide(transcript, spent)
        fault = ""
    except FileNotFoundError as error:
        if args.mode == "stop":
            outcome, loaded, fault = "skip", [], f"FileNotFoundError: {error}"
        else:
            outcome, loaded, fault = "fault", [], f"{type(error).__name__}: {error}"
            traceback.print_exc(file=sys.stderr)
    except (OSError, ValueError, KeyError) as error:  # FAULT: surfaced below, never a silent pass
        outcome, loaded, fault = "fault", [], f"{type(error).__name__}: {error}"
        traceback.print_exc(file=sys.stderr)
    detail = fault or ("no_reply_turn" if outcome == "skip" else ",".join(loaded))
    record(agent, session, outcome, detail,
           run_mode=args.run_mode if args.mode == "check" else None)

    if outcome == "fault" and active:
        return 1  # the forced continuation already happened: a visible non-blocking error, no loop
    if outcome in ("blocked", "fault"):
        unsaved = fault.startswith("FileNotFoundError")  # e.g. claude --no-session-persistence, codex --ephemeral
        hint = ("this run has no saved transcript, so a read cannot be checked; do not change any file for this"
                if unsaved else "fix scripts/agent_gate.py")
        text = reason() if not fault else f"{reason()} Gate fault, {hint}: {fault}"
        if args.mode == "stop":  # ASCII JSON: a Windows console code page must not re-encode the text
            print(json.dumps({"decision": "continue" if agy else "block", "reason": text}))
        else:
            print(json.dumps({"outcome": outcome, "decision": "block", "reason": text}))
        return 0
    if args.mode == "check":
        verdict = {"outcome": outcome, "decision": "allow", "loaded": loaded}
        if outcome == "skip":
            verdict["reason"] = detail
        print(json.dumps(verdict))
    elif agy:  # Antigravity parses stdout: an empty answer is logged as a hook error
        print(json.dumps({"decision": ""}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
