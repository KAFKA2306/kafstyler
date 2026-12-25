import contextlib
import io
import json
from pathlib import Path
import tempfile
import time
import unittest

import agent_usage

NOW = time.time()


def write(path: Path, *lines: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(line) for line in lines) + "\n", encoding="utf-8")
    return path


def claude_prompt(text: str) -> dict:
    return {"type": "user", "message": {"role": "user", "content": text}}


def claude_answer(text: str = "done") -> dict:
    return {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}


def claude_skill(name: str) -> dict:
    return {"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "tool_use", "name": "Skill", "input": {"skill": f"kafstyler:{name}"}}]}}


class UsageTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.home = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def rate(self, service: str) -> dict:
        report = agent_usage.summarize(self.home, days=30, now=NOW)
        return next(row for row in report["services"] if row["service"] == service)

    def counts(self, service: str) -> tuple:
        row = self.rate(service)
        return tuple(row[key] for key in ("answers", "loads", "called", "covered"))

    def test_claude_counts_answers_loads_and_session_coverage(self):
        write(self.home / ".claude/projects/p/s1.jsonl",
              claude_prompt("hi"), claude_skill("disprove"), claude_answer(),
              claude_prompt("again"), claude_answer(),
              claude_prompt("unanswered"))
        write(self.home / ".claude/projects/p/s2.jsonl", claude_prompt("hello"), claude_answer(),
              {"type": "user", "isMeta": True, "message": {"role": "user", "content": "Stop hook feedback: read"}},
              claude_answer())
        write(self.home / ".claude/projects/p/s3.jsonl", {"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "content": "x"}]}}, claude_answer())  # tool results alone are not a prompt
        write(self.home / ".claude/projects/p/subagents/a.jsonl", claude_prompt("sub"), claude_answer())
        write(self.home / ".claude/projects/p/s4.jsonl", claude_prompt("hi"),
              {**claude_answer("Failed to authenticate"), "isApiErrorMessage": True})  # not the model's answer
        self.assertEqual(self.counts("claude"), (3, 1, 1, 2))
        self.assertEqual(self.rate("claude")["rate"], 0.333)
        self.assertEqual(self.rate("claude")["covered_rate"], 0.667)

    def test_claude_account_homes_are_read_and_a_copied_session_counts_once(self):
        lines = (claude_prompt("hi"), claude_answer())
        write(self.home / ".claude/projects/p/s1.jsonl", *lines)
        write(self.home / "AppData/Roaming/orca/claude-profiles/a/home/projects/p/s1.jsonl", *lines)
        write(self.home / "AppData/Roaming/orca/claude-profiles/a/home/projects/p/s2.jsonl", *lines)
        self.assertEqual(self.counts("claude"), (2, 0, 0, 0))

    def test_codex_turns_and_function_call_loads(self):
        turn = {"type": "event_msg", "payload": {"type": "task_started"}}
        call = {"type": "response_item", "payload": {"type": "function_call", "name": "shell",
                "arguments": json.dumps({"command": ["cat", "/x/skills/canonicalize/SKILL.md"]})}}
        answer = {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": []}}
        write(self.home / ".codex/sessions/2026/01/rollout-a.jsonl", turn, call, answer)
        write(self.home / ".codex/sessions/2026/01/rollout-b.jsonl", turn, answer)
        self.assertEqual(self.counts("codex"), (2, 1, 1, 1))

    def test_pi_turns_count_user_messages(self):
        user = {"type": "message", "message": {"role": "user", "content": "q"}}
        read = {"type": "message", "message": {"role": "assistant", "content": [
            {"type": "toolCall", "name": "read", "arguments": {"path": "skills/adjudicate/SKILL.md"}},
            {"type": "text", "text": "ok"}]}}
        write(self.home / ".pi/agent/sessions/d/x.jsonl", user, read)
        self.assertEqual(self.counts("pi"), (1, 1, 1, 1))

    def test_prompts_before_the_window_are_not_answers(self):
        old = {**claude_prompt("old"), "timestamp": "2000-01-01T00:00:00Z"}
        write(self.home / ".claude/projects/p/s1.jsonl", old, claude_skill("disprove"), claude_answer(),
              {**claude_prompt("new"), "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW))},
              claude_answer())
        self.assertEqual(self.counts("claude"), (1, 0, 0, 1))

    def test_no_answers_means_no_rate_not_zero(self):
        self.assertIsNone(self.rate("claude")["rate"])

    def ledger(self, *entries: tuple) -> None:
        path = self.home / ".kafstyler/gate.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps({"at": at, "agent": agent, "session": "-", "outcome": outcome}) + "\n"
                                for at, agent, outcome in entries), encoding="utf-8")

    def stamp(self, seconds_ago: float) -> str:
        return time.strftime("%Y-%m-%dT%H:%M:%S+0000", time.gmtime(NOW - seconds_ago))

    def test_gate_violations_only_count_in_the_recent_hours(self):
        recent, old = self.stamp(3600), self.stamp(3 * 86400)
        self.ledger((recent, "claude", "unloaded"), (recent, "claude", "pass"), (old, "codex", "fault"))
        report = agent_usage.summarize(self.home, days=30, gate_hours=24, now=NOW)
        self.assertEqual(report["violations"], 1)
        self.assertEqual(report["gate"]["codex"]["counts"], {"fault": 1})
        self.assertEqual(report["gate"]["claude"]["pass_rate"], 0.5)

    def rules(self, expect: dict) -> dict:
        window = {"agent": "pi", "session": "-", "from": self.stamp(100), "to": self.stamp(50)}
        rules = {"exclude": [{**window, "expect": expect, "reason": "probe"}],
                 "unverified": [{"agent": "pi", "session": "-", "from": self.stamp(300), "to": self.stamp(200),
                                 "reason": "who"}],
                 "split": [{"agent": "pi", "at": self.stamp(40), "reason": "merge"}]}
        self.ledger((self.stamp(250), "pi", "blocked"), (self.stamp(80), "pi", "blocked"),
                    (self.stamp(70), "pi", "pass"), (self.stamp(10), "pi", "pass"))
        path = self.home / ".kafstyler/usage-rules.json"
        path.write_text(json.dumps(rules), encoding="utf-8")
        before = (self.home / ".kafstyler/gate.jsonl").read_bytes()
        report = agent_usage.summarize(self.home, days=30, now=NOW)
        self.assertEqual((self.home / ".kafstyler/gate.jsonl").read_bytes(), before)  # read-only
        return report

    def test_excluded_lines_leave_both_sides_of_the_rate_and_are_shown(self):
        report = self.rules({"blocked": 1, "pass": 1})
        self.assertEqual(report["gate"]["pi"]["counts"], {"blocked": 1, "pass": 1})
        self.assertEqual(report["gate"]["pi"]["pass_rate"], 0.5)
        self.assertEqual((report["excluded"][0]["matched"], report["excluded"][0]["applied"]), (2, True))
        self.assertEqual(report["unverified"][0]["matched"], 1)
        split = report["split"][0]
        self.assertEqual((split["before"]["counts"], split["after"]["counts"]), ({"blocked": 1}, {"pass": 1}))
        text = "\n".join(agent_usage.render({"window_days": 30, "environments": [report], "unmeasured": []}))
        self.assertIn("excluded: 2 lines", text)
        self.assertIn("reason: probe", text)

    def test_an_exclusion_that_does_not_match_its_expected_count_is_not_applied(self):
        report = self.rules({"blocked": 1, "pass": 2})
        self.assertFalse(report["excluded"][0]["applied"])
        self.assertEqual(report["gate"]["pi"]["decisions"], 4)

    def test_unmeasured_services_are_listed_with_a_reason(self):
        raw = io.BytesIO()
        out = io.TextIOWrapper(raw, encoding="utf-8")
        with contextlib.redirect_stdout(out):
            code = agent_usage.main(["--home", str(self.home), "--json"])
        out.flush()
        report = json.loads(raw.getvalue())
        self.assertEqual(code, 0)
        names = {item["service"] for item in report["unmeasured"]}
        self.assertIn("cursor", names)
        self.assertIn("hermes", names)


if __name__ == "__main__":
    unittest.main()
