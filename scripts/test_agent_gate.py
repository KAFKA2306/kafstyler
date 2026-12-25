import contextlib
import io
import json
from pathlib import Path
import shutil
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

    def test_the_second_turn_is_blocked_until_it_reads(self):
        stop = lambda path: self.stop({"transcript_path": str(path), "session_id": "s5", "stop_hook_active": False})[1]
        self.assertEqual(stop(self.transcript(PROMPT, claude_read())), [])
        self.assertEqual(stop(self.transcript(PROMPT, claude_read(), PROMPT))[0]["decision"], "block")
        self.assertEqual(stop(self.transcript(PROMPT, claude_read(), PROMPT, claude_read("r2"))), [])
        self.assertEqual(self.ledger_outcomes(), ["pass", "blocked", "pass"])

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

    def test_missing_transcript_is_a_loud_fault_blocked_once(self):
        code, out = self.stop({"transcript_path": None, "session_id": "s3", "stop_hook_active": False})
        self.assertEqual(code, 0)
        self.assertIn("Gate fault", out[0]["reason"])
        self.assertIn("do not change any file", out[0]["reason"])
        self.assertEqual(self.ledger_outcomes(), ["fault"])

    def test_fault_after_the_forced_continuation_exits_nonzero_instead_of_looping(self):
        code, out = self.stop({"transcript_path": None, "session_id": "s3", "stop_hook_active": True})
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


if __name__ == "__main__":
    unittest.main()
