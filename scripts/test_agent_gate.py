import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import agent_gate


def call(name: str, arguments: dict) -> str:
    return json.dumps({"type": "tool_use", "name": name, "input": arguments})


def claude_line(role: str, *blocks) -> str:
    return json.dumps({"type": role, "message": {"role": role, "content": list(blocks)}})


PROMPT = claude_line("user", {"type": "text", "text": "hi"})


def claude_read(call_id: str = "r1") -> str:
    return claude_line("assistant", {"type": "tool_use", "id": call_id, "name": "Read",
                                     "input": {"file_path": "skills/disprove/SKILL.md"}})


def loaded(*lines: str) -> set[str]:
    """Skills read in the turn that `lines`, after one user prompt, make up."""
    return agent_gate.loaded_skills("\n".join([PROMPT, *lines]))


def agy_line(step: int, kind: str, source: str = "MODEL", status: str = "DONE", **fields) -> str:
    """One line of Antigravity's transcript_full.jsonl, in the shape agy 1.6.4 writes."""
    return json.dumps({"step_index": step, "source": source, "type": kind, "status": status, **fields},
                      separators=(",", ":"))


def agy_prompt(step: int) -> str:
    return agy_line(step, "USER_INPUT", "USER_EXPLICIT", content="<USER_REQUEST>\nhi\n</USER_REQUEST>")


def agy_call(step: int, *calls: tuple) -> str:
    return agy_line(step, "PLANNER_RESPONSE", tool_calls=[{"name": name, "args": args} for name, args in calls])


def agy_read(step: int, skill: str = "disprove", status: str = "DONE") -> list[str]:
    return [agy_call(step, ("read_file", {"Path": f"C:/u/skills/{skill}/SKILL.md"})),
            agy_line(step + 1, "GENERIC", status=status, content="body")]


class AntigravityTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp.name)
        self.ledger = self.dir / "gate.jsonl"
        self.saved_ledger = agent_gate.LEDGER
        agent_gate.LEDGER = self.ledger

    def tearDown(self):
        agent_gate.LEDGER = self.saved_ledger
        self.temp.cleanup()

    def payload(self, lines: list[str], **extra) -> dict:
        path = self.dir / "transcript_full.jsonl"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return {"transcriptPath": str(path), "conversationId": "c1", "rootConversationId": "c1",
                "continuationActive": False, "terminationReason": "NO_TOOL_CALL", **extra}

    def stop(self, lines: list[str], **extra) -> dict:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = agent_gate.main(["stop", "--agent", "antigravity"],
                                   stdin=io.StringIO(json.dumps(self.payload(lines, **extra))))
        self.assertEqual(code, 0)
        return json.loads(out.getvalue())

    def outcomes(self) -> list[str]:
        return [json.loads(line)["outcome"] for line in self.ledger.read_text(encoding="utf-8").splitlines()]

    def test_the_second_turn_skips_as_session_sticky_after_pass(self):
        first = [agy_prompt(0), *agy_read(1), agy_line(3, "PLANNER_RESPONSE", content="2")]
        self.assertEqual(self.stop(first), {"decision": ""})
        second = [*first, agy_prompt(4), agy_line(5, "PLANNER_RESPONSE", content="3")]
        self.assertEqual(self.stop(second), {"decision": ""})
        entries = [json.loads(line) for line in self.ledger.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([(e["outcome"], e["detail"]) for e in entries],
                         [("pass", "disprove"), ("skip", "session_sticky")])

    def test_only_a_successful_read_counts(self):
        for status in ("ERROR", "CANCELED", "INVALID"):
            with self.subTest(status=status):
                self.assertEqual(agent_gate.loaded_skills("\n".join([agy_prompt(0), *agy_read(1, status=status)])), set())
        mixed = [agy_prompt(0), agy_call(1, ("view_file", {"AbsolutePath": "C:\\u\\skills\\disprove\\SKILL.md"}),
                                         ("run_command", {"CommandLine": "cat /u/skills/adjudicate/SKILL.md"}),
                                         ("write_to_file", {"TargetFile": "/u/skills/decommission/SKILL.md"})),
                 agy_line(2, "GENERIC"), agy_line(3, "GENERIC", status="ERROR"), agy_line(4, "GENERIC")]
        self.assertEqual(agent_gate.loaded_skills("\n".join(mixed)), {"disprove"})

    def test_the_refusal_budget_ends_the_turn(self):
        lines = [agy_prompt(0)]
        decisions = [self.stop(lines, continuationActive=turn > 0)["decision"] for turn in range(4)]
        self.assertEqual(decisions, ["continue"] * 3 + [""])
        self.assertEqual(self.outcomes(), ["blocked"] * 3 + ["unloaded"])

    def test_stops_without_an_answer_are_allowed_and_not_recorded(self):
        for extra in ({"terminationReason": "USER_CANCELED"}, {"terminationReason": "ERROR"},
                      {"terminationReason": "MAX_FORCED_INVOCATIONS"}, {"conversationId": "sub"}):
            with self.subTest(**extra):
                self.assertEqual(self.stop([agy_prompt(0)], **extra), {"decision": ""})
        self.assertFalse(self.ledger.exists())

    def test_hook_input_is_utf8_even_on_a_cp932_console(self):
        self.dir = self.dir / "日本語の会話"
        self.dir.mkdir()
        payload = self.payload([agy_prompt(0), *agy_read(1)], lastUserInput="答\"ぁ\"")
        home = {"HOME": self.temp.name, "USERPROFILE": self.temp.name}
        done = subprocess.run([sys.executable, "-B", agent_gate.__file__, "stop", "--agent", "antigravity"],
                              input=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                              env={**os.environ, **home, "PYTHONIOENCODING": "cp932:surrogateescape"},
                              capture_output=True, timeout=60)
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        self.assertEqual(json.loads(done.stdout), {"decision": ""})


class GateTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp.name)
        self.ledger = self.dir / "gate.jsonl"
        self.saved_ledger = agent_gate.LEDGER
        agent_gate.LEDGER = self.ledger  # the ledger is a module setting; tests point it at a temp file

    def tearDown(self):
        agent_gate.LEDGER = self.saved_ledger
        self.temp.cleanup()

    def transcript(self, *lines: str) -> Path:
        path = self.dir / "session.jsonl"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def stop(self, payload: dict, argv=("stop", "--agent", "claude")) -> tuple[int, list[dict]]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = agent_gate.main(list(argv), stdin=io.StringIO(json.dumps(payload)))
        return code, [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]

    def ledger_outcomes(self) -> list[str]:
        return [json.loads(line)["outcome"] for line in self.ledger.read_text(encoding="utf-8").splitlines()]

    def test_skill_tool_call_and_read_of_skill_file_count_as_loads(self):
        skill = call("Skill", {"skill": "kafstyler:disprove"})
        read = call("Read", {"file_path": "C:\\Users\\x\\upstream\\melusine\\skills\\adjudicate\\SKILL.md"})
        self.assertEqual(loaded(claude_line("assistant", json.loads(skill))), {"disprove"})
        self.assertEqual(loaded(claude_line("assistant", json.loads(read))), {"adjudicate"})

    def test_prose_catalog_and_tool_results_never_count(self):
        prose = claude_line("assistant", {"type": "text", "text": "kafstyler:disprove skills/disprove/SKILL.md"})
        result = claude_line("user", {"type": "tool_result", "content": "skills/disprove/SKILL.md body"})
        system = json.dumps({"type": "system", "message": {"role": "system", "content": "kafstyler:autocatalyze"}})
        self.assertEqual(loaded(prose, result, system), set())

    def test_codex_function_call_counts_but_its_message_does_not(self):
        codex_call = json.dumps({"type": "response_item", "payload": {
            "type": "function_call", "name": "shell",
            "arguments": json.dumps({"command": ["cat", "/home/u/.agents/skills/canonicalize/SKILL.md"]})}})
        codex_msg = json.dumps({"type": "response_item", "payload": {
            "type": "message", "role": "user", "content": [{"type": "input_text",
                                                             "text": "skills/decommission/SKILL.md"}]}})
        self.assertEqual(loaded(codex_msg, codex_call), {"canonicalize"})

    def loads(self, *calls: dict) -> set[str]:
        return loaded(*(claude_line("assistant", c) for c in calls))

    def test_every_real_way_of_reading_a_skill_counts(self):  # no false block
        path = "C:\\Users\\x\\upstream\\skills\\disprove\\SKILL.md"
        for name, args in (
                ("Read", {"file_path": path}), ("read", {"path": "skills/disprove/SKILL.md"}),
                ("Bash", {"command": f'cat "{path}" | head -40'}),
                ("PowerShell", {"command": f"Get-Content -Raw {path}"}),
                ("bash", {"command": "wsl bash -lc 'sed -n 1,80p /mnt/c/u/skills/kafstyler/disprove/SKILL.md'"}),
                ("exec", 'const r = await tools.exec_command({cmd:"Get-Content $env:P/skills/disprove/SKILL.md"})'),
                ("shell", json.dumps({"command": ["cat", "/x/skills/disprove/SKILL.md"]})),
                ("Skill", {"skill": "kafstyler:disprove"}),
                ("mcp__fs__read_file", {"path": path})):
            with self.subTest(name=name, args=args):
                self.assertEqual(self.loads({"type": "tool_use", "name": name, "input": args}), {"disprove"})
        local = json.dumps({"type": "response_item", "payload": {"type": "local_shell_call", "action": {
            "type": "exec", "command": ["bash", "-lc", "cat /x/skills/disprove/SKILL.md"]}}})
        self.assertEqual(loaded(local), {"disprove"})
        slash = json.dumps({"type": "user", "message": {"role": "user", "content":
            "<command-message>kafstyler:disprove</command-message>\n<command-name>/kafstyler:disprove</command-name>"}})
        self.assertEqual(agent_gate.loaded_skills(slash), {"disprove"})

    def test_writing_listing_or_mentioning_a_skill_is_not_a_read(self):  # no missed block
        path = "skills/disprove/SKILL.md"
        for name, args in (
                ("Edit", {"file_path": path, "old_string": "a", "new_string": "b"}),
                ("Write", {"file_path": "note.md", "content": "kafstyler:disprove " + path}),
                ("Bash", {"command": f"git add {path} && git commit -m x"}),
                ("Bash", {"command": f"ls {path}; git diff HEAD {path}"}),
                ("Bash", {"command": "orca send --body 'use kafstyler:disprove'", "description": f"cat {path}"}),
                ("Grep", {"pattern": "x", "path": path}),
                ("Agent", {"prompt": f"cat {path}"}),
                ("Skill", {"skill": "other:disprove"})):
            with self.subTest(name=name, args=args):
                self.assertEqual(self.loads({"type": "tool_use", "name": name, "input": args}), set())
        typed = json.dumps({"type": "user", "message": {"role": "user", "content":
            "why did <command-message>kafstyler:disprove</command-message> appear?"}})
        self.assertEqual(agent_gate.loaded_skills(typed), set())

    def test_a_tool_result_quoting_the_path_is_not_a_read(self):  # pi results carry toolName
        result = json.dumps({"type": "message", "message": {"role": "toolResult", "toolCallId": "1", "toolName": "read",
                             "content": [{"type": "text", "text": "cat skills/disprove/SKILL.md"}]}})
        self.assertEqual(loaded(result), set())

    def test_a_failed_read_is_not_a_read(self):
        claude = [claude_line("assistant", {"type": "tool_use", "id": "t1", "name": "Read",
                                            "input": {"file_path": "skills/disprove/SKILL.md"}}),
                  claude_line("user", {"type": "tool_result", "tool_use_id": "t1", "is_error": True, "content": "no"})]
        pi = [json.dumps({"type": "message", "message": {"role": "assistant", "content": [
                  {"type": "toolCall", "id": "c1", "name": "bash",
                   "arguments": {"command": "cat skills/disprove/SKILL.md"}}]}}),
              json.dumps({"type": "message", "message": {"role": "toolResult", "toolCallId": "c1", "toolName": "bash",
                                                         "isError": True, "content": []}})]
        for lines in (claude, pi):
            self.assertEqual(loaded(lines[0]), {"disprove"})
            self.assertEqual(loaded(*lines), set())

    def test_a_read_from_an_earlier_turn_does_not_count(self):
        user = lambda content, **extra: json.dumps({"type": "user", "message": {"role": "user", "content": content}, **extra})
        pi_user = json.dumps({"type": "message", "message": {"role": "user", "content": "q"}})
        codex_start = json.dumps({"type": "event_msg", "payload": {"type": "task_started"}})
        codex_typed = json.dumps({"type": "response_item", "payload": {
            "type": "message", "role": "user", "content": [{"type": "input_text", "text": "and also this"}]}})
        queued = json.dumps({"type": "attachment", "attachment": {
            "type": "queued_command", "commandMode": "prompt", "prompt": [{"type": "text", "text": "also"}]}})
        for name, start in (("typed", user("next")), ("sdk blocks", PROMPT), ("image only", user([{"type": "image"}])),
                            ("queued", queued), ("pi", pi_user), ("codex turn", codex_start),
                            ("codex typed", codex_typed), ("U+2028", user("a\u2028b").replace("\\u2028", "\u2028")),
                            ("skill command", user("<command-message>init</command-message>"))):
            with self.subTest(name=name):
                self.assertEqual(loaded(claude_read(), start), set())
                self.assertEqual(loaded(claude_read(), start, claude_read("r2")), {"disprove"})
        slash = user("<command-message>kafstyler:adjudicate</command-message>")
        self.assertEqual(loaded(claude_read(), slash), {"adjudicate"})
        self.assertEqual(loaded(slash, user("next")), set())

    def test_harness_lines_do_not_start_a_turn(self):  # no false block
        user = lambda content, **extra: json.dumps({"type": "user", "message": {"role": "user", "content": content}, **extra})
        codex = lambda text: json.dumps({"type": "response_item", "payload": {
            "type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}})
        for name, line in (
                ("tool result", user([{"type": "tool_result", "tool_use_id": "r1", "content": "body"}])),
                ("hook feedback", user("Stop hook feedback: read a skill", isMeta=True)),
                ("skill body", user([{"type": "text", "text": "Base directory for this skill"}], isMeta=True)),
                ("compaction", user("summary", isCompactSummary=True)),
                ("subagent", user("do it", isSidechain=True)),
                ("task notice", user("<task-notification>x", origin={"kind": "task-notification"})),
                ("local command", user("<command-name>/model</command-name>")),
                ("local output", user("<local-command-stdout>ok</local-command-stdout>")),
                ("interrupt", user([{"type": "text", "text": "[Request interrupted by user]"}])),
                ("queued notice", json.dumps({"type": "attachment", "attachment": {
                    "type": "queued_command", "commandMode": "task-notification", "prompt": "x"}})),
                ("pi gate note", json.dumps({"type": "custom_message", "customType": "kafstyler-gate", "content": "x"})),
                ("codex hook", codex("<hook_prompt>read a skill</hook_prompt>")),
                ("codex context", codex("# AGENTS.md instructions"))):
            with self.subTest(name=name):
                self.assertEqual(loaded(claude_read(), line), {"disprove"})

    def test_the_second_turn_skips_as_session_sticky_after_pass(self):
        stop = lambda path, sid="s5": self.stop({"transcript_path": str(path), "session_id": sid, "stop_hook_active": False})[1]
        self.assertEqual(stop(self.transcript(PROMPT, claude_read())), [])
        self.assertEqual(stop(self.transcript(PROMPT, claude_read(), PROMPT)), [])
        # a different session still blocks
        self.assertEqual(stop(self.transcript(PROMPT, claude_read(), PROMPT), sid="s5-other")[0]["decision"], "block")
        entries = [json.loads(line) for line in self.ledger.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([(e["session"], e["outcome"], e["detail"]) for e in entries],
                         [("s5", "pass", "disprove"), ("s5", "skip", "session_sticky"),
                          ("s5-other", "blocked", "")])

    def test_session_sticky_does_not_apply_to_unknown_session(self):
        passed = self.dir / "passed.jsonl"
        passed.write_text("\n".join([PROMPT, claude_read()]) + "\n", encoding="utf-8")
        unread = self.dir / "unread.jsonl"
        unread.write_text(PROMPT + "\n", encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            agent_gate.main(["check", "--agent", "pi", "--transcript", str(passed)])
            agent_gate.main(["check", "--agent", "pi", "--transcript", str(unread)])
        verdicts = [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]
        self.assertEqual([v["outcome"] for v in verdicts], ["pass", "blocked"])

    def test_stop_gate_disabled_env_var_skips(self):
        path = self.transcript(PROMPT)
        saved = os.environ.get("KAFSTYLER_STOP_GATE")
        os.environ["KAFSTYLER_STOP_GATE"] = "0"
        try:
            code, out = self.stop({"transcript_path": str(path), "session_id": "s-off", "stop_hook_active": False})
            self.assertEqual((code, out), (0, []))
            check_out = io.StringIO()
            with contextlib.redirect_stdout(check_out), contextlib.redirect_stderr(io.StringIO()):
                check_code = agent_gate.main(["check", "--agent", "pi", "--transcript", str(path), "--session", "s-off-pi"])
            self.assertEqual(check_code, 0)
            verdict = json.loads(check_out.getvalue())
            self.assertEqual((verdict["outcome"], verdict["decision"], verdict["reason"]),
                             ("skip", "allow", "stop_gate_disabled"))
        finally:
            if saved is None:
                os.environ.pop("KAFSTYLER_STOP_GATE", None)
            else:
                os.environ["KAFSTYLER_STOP_GATE"] = saved
        entries = [json.loads(line) for line in self.ledger.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([(e["outcome"], e["detail"]) for e in entries],
                         [("skip", "stop_gate_disabled"), ("skip", "stop_gate_disabled")])

    def test_a_transcript_without_any_user_input_is_a_fault(self):
        path = self.transcript(claude_read())
        _, out = self.stop({"transcript_path": str(path), "session_id": "s6", "stop_hook_active": False})
        self.assertIn("no user input found", out[0]["reason"])
        self.assertEqual(self.ledger_outcomes(), ["fault"])

    def test_first_stop_without_a_load_is_blocked_with_the_reason(self):
        path = self.transcript(claude_line("user", {"type": "text", "text": "hi"}))
        code, out = self.stop({"transcript_path": str(path), "session_id": "s1", "stop_hook_active": False})
        self.assertEqual(code, 0)
        self.assertEqual(out[0]["decision"], "block")
        self.assertIn("/<name>/SKILL.md", out[0]["reason"])
        self.assertEqual(self.ledger_outcomes(), ["blocked"])

    def test_an_unread_turn_is_refused_up_to_the_limit_then_recorded(self):
        path = self.transcript(claude_line("user", {"type": "text", "text": "hi"}))
        decisions = []
        for turn in range(agent_gate.agent_hooks.MAX_REFUSALS + 1):
            code, out = self.stop({"transcript_path": str(path), "session_id": "s1", "stop_hook_active": turn > 0})
            decisions.append((code, bool(out)))
        self.assertEqual(decisions, [(0, True)] * 3 + [(0, False)])
        self.assertEqual(self.ledger_outcomes(), ["blocked"] * 3 + ["unloaded"])
        # the next turn starts a new count, also when another session refused in between
        self.stop({"transcript_path": str(path), "session_id": "other", "stop_hook_active": False})
        code, out = self.stop({"transcript_path": str(path), "session_id": "s1", "stop_hook_active": True})
        self.assertEqual(out[0]["decision"], "block")

    def test_pi_check_allows_once_the_extension_reports_the_budget_spent(self):
        path = self.transcript(claude_line("user", {"type": "text", "text": "hi"}))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            agent_gate.main(["check", "--agent", "pi", "--transcript", str(path), "--stop-active"])
        self.assertEqual(json.loads(out.getvalue())["outcome"], "unloaded")

    def test_stop_after_a_load_passes_silently(self):
        path = self.transcript(PROMPT, claude_line("assistant", json.loads(call("Skill", {"skill": "kafstyler:autocatalyze"}))))
        code, out = self.stop({"transcript_path": str(path), "session_id": "s2", "stop_hook_active": False})
        self.assertEqual((code, out), (0, []))
        self.assertEqual(self.ledger_outcomes(), ["pass"])

    def test_a_transcript_past_the_windows_path_limit_is_still_read(self):
        deep = self.dir / ("a" * 120) / ("b" * 120) / "session.jsonl"
        agent_gate.agent_hooks.long_path(deep.parent).mkdir(parents=True)
        agent_gate.agent_hooks.long_path(deep).write_text(PROMPT + "\n" + claude_read(), encoding="utf-8")
        try:
            code, out = self.stop({"transcript_path": str(deep), "session_id": "s4", "stop_hook_active": False})
            self.assertEqual((code, out), (0, []))
            self.assertEqual(self.ledger_outcomes(), ["pass"])
        finally:
            shutil.rmtree(agent_gate.agent_hooks.long_path(self.dir / ("a" * 120)))

    def test_missing_transcript_on_stop_is_explicit_skip(self):
        code, out = self.stop({"transcript_path": None, "session_id": "s3", "stop_hook_active": False})
        self.assertEqual((code, out), (0, []))
        entries = [json.loads(line) for line in self.ledger.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(entries[0]["outcome"], "skip")
        self.assertIn("FileNotFoundError", entries[0]["detail"])

    def test_nonexistent_transcript_file_on_stop_is_explicit_skip(self):
        missing = self.dir / "does_not_exist.jsonl"
        code, out = self.stop({"transcript_path": str(missing), "session_id": "s3b", "stop_hook_active": False})
        self.assertEqual((code, out), (0, []))
        entries = [json.loads(line) for line in self.ledger.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(entries[0]["outcome"], "skip")
        self.assertIn("FileNotFoundError", entries[0]["detail"])

    def test_permission_error_is_still_a_loud_fault_blocked_once(self):
        path = self.transcript(PROMPT)
        saved_decide = agent_gate.decide
        agent_gate.decide = lambda *args, **kwargs: (_ for _ in ()).throw(PermissionError("denied"))
        try:
            code, out = self.stop({"transcript_path": str(path), "session_id": "s3p", "stop_hook_active": False})
        finally:
            agent_gate.decide = saved_decide
        self.assertEqual(code, 0)
        self.assertIn("Gate fault", out[0]["reason"])
        self.assertEqual(self.ledger_outcomes(), ["fault"])

    def test_fault_after_the_forced_continuation_exits_nonzero_instead_of_looping(self):
        path = self.transcript(PROMPT)
        saved_decide = agent_gate.decide
        agent_gate.decide = lambda *args, **kwargs: (_ for _ in ()).throw(PermissionError("denied"))
        try:
            code, out = self.stop({"transcript_path": str(path), "session_id": "s3p", "stop_hook_active": True})
        finally:
            agent_gate.decide = saved_decide
        self.assertEqual((code, out), (1, []))
        self.assertEqual(self.ledger_outcomes(), ["fault"])

    def test_pi_check_prints_a_machine_verdict(self):
        path = self.transcript(claude_line("user", {"type": "text", "text": "hi"}))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            agent_gate.main(["check", "--agent", "pi", "--transcript", str(path)])
        verdict = json.loads(out.getvalue())
        self.assertEqual((verdict["outcome"], verdict["decision"]), ("blocked", "block"))

    def check(self, mode: str, *prompts: str, transcript: Path | None = None) -> str:
        path = transcript or self.transcript(*(json.dumps(
            {"type": "message", "message": {"role": "user", "content": [{"type": "text", "text": text}]}})
            for text in prompts))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            agent_gate.main(["check", "--agent", "pi", "--transcript", str(path), "--mode", mode])
        return json.loads(out.getvalue())["decision"]

    def test_print_and_json_modes_skip_without_a_ledger_line_even_without_a_session(self):
        for mode in ("print", "json"):
            self.assertEqual(self.check(mode, "Reply with exactly PONG"), "allow")
            self.assertEqual(self.check(mode, transcript=Path("")), "allow")  # --no-session
        self.assertFalse(self.ledger.exists())

    def test_interactive_modes_still_block(self):
        automation = agent_gate.AUTOMATION_LINE + "\n\ndo the job"
        self.assertEqual(self.check("tui", "PONG"), "block")
        self.assertEqual(self.check("tui", automation), "block")
        self.assertEqual(self.check("rpc", "PONG"), "block")
        self.assertEqual(self.check("rpc", "why does it say " + agent_gate.AUTOMATION_LINE), "block")
        self.assertEqual(self.check("rpc", automation, "a person follows up"), "block")
        self.assertEqual(self.ledger_outcomes(), ["blocked"] * 5)

    def test_orca_automation_run_in_rpc_mode_skips(self):
        self.assertEqual(self.check("rpc", "hello", agent_gate.AUTOMATION_LINE + "\n\ndo the job"), "allow")
        self.assertFalse(self.ledger.exists())

    def test_pi_check_records_run_mode_and_session(self):
        path = self.transcript(claude_line("user", {"type": "text", "text": "hi"}))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            agent_gate.main(["check", "--agent", "pi", "--transcript", str(path), "--mode", "rpc",
                             "--session", "pi-sess-1"])
        entries = [json.loads(line) for line in self.ledger.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(entries[0]["session"], "pi-sess-1")
        self.assertEqual(entries[0]["run_mode"], "rpc")

    def test_pi_check_defaults_session_and_omits_run_mode_when_unset(self):
        path = self.transcript(claude_line("user", {"type": "text", "text": "hi"}))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            agent_gate.main(["check", "--agent", "pi", "--transcript", str(path)])
        entries = [json.loads(line) for line in self.ledger.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(entries[0]["session"], "-")
        self.assertNotIn("run_mode", entries[0])

    def test_no_reply_turn_skips_explicitly_without_blocking(self):
        pi_no_reply = json.dumps({"type": "message", "message": {
            "role": "assistant", "content": [{"type": "text", "text": "  NO_REPLY\n"}]}})
        path = self.transcript(PROMPT, pi_no_reply)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = agent_gate.main(["check", "--agent", "pi", "--transcript", str(path), "--mode", "rpc"])
        self.assertEqual(code, 0)
        verdict = json.loads(out.getvalue())
        self.assertEqual((verdict["outcome"], verdict["decision"], verdict["reason"]),
                         ("skip", "allow", "no_reply_turn"))
        # stop mode (claude) also skips with exit 0 and records detail=no_reply_turn
        code, stop_out = self.stop({"transcript_path": str(path), "session_id": "s-nr", "stop_hook_active": False})
        self.assertEqual((code, stop_out), (0, []))
        entries = [json.loads(line) for line in self.ledger.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([(e["outcome"], e["detail"]) for e in entries],
                         [("skip", "no_reply_turn"), ("skip", "no_reply_turn")])

    def test_normal_reply_and_partial_no_reply_still_block(self):
        for text in ("Hello world", "NO_REPLY because nothing changed", ""):
            with self.subTest(text=text):
                reply = json.dumps({"type": "message", "message": {
                    "role": "assistant", "content": [{"type": "text", "text": text}]}})
                path = self.transcript(PROMPT, reply)
                code, out = self.stop({"transcript_path": str(path), "session_id": "s-norm", "stop_hook_active": False})
                self.assertEqual(code, 0)
                self.assertEqual(out[0]["decision"], "block")
        # earlier turn NO_REPLY does not exempt a new turn
        earlier_nr = json.dumps({"type": "message", "message": {
            "role": "assistant", "content": [{"type": "text", "text": "NO_REPLY"}]}})
        path = self.transcript(PROMPT, earlier_nr, PROMPT)
        code, out = self.stop({"transcript_path": str(path), "session_id": "s-nr2", "stop_hook_active": False})
        self.assertEqual(code, 0)
        self.assertEqual(out[0]["decision"], "block")


if __name__ == "__main__":
    unittest.main()
