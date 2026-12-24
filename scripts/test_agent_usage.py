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

    def test_claude_counts_prompted_sessions_and_loads_only(self):
        write(self.home / ".claude/projects/p/s1.jsonl", claude_prompt("hi"), claude_skill("disprove"))
        write(self.home / ".claude/projects/p/s2.jsonl", claude_prompt("hello"))
        write(self.home / ".claude/projects/p/s3.jsonl", {"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "content": "x"}]}})  # tool results alone are not a session
        write(self.home / ".claude/projects/p/subagents/a.jsonl", claude_prompt("sub"), claude_skill("disprove"))
        row = self.rate("claude")
        self.assertEqual((row["files"], row["sessions"], row["loaded"]), (3, 2, 1))
        self.assertEqual(row["rate"], 0.5)

    def test_codex_session_needs_a_turn_and_a_function_call_load(self):
        turn = {"type": "event_msg", "payload": {"type": "task_started"}}
        call = {"type": "response_item", "payload": {"type": "function_call", "name": "shell",
                "arguments": json.dumps({"command": ["cat", "/x/skills/canonicalize/SKILL.md"]})}}
        write(self.home / ".codex/sessions/2026/01/rollout-a.jsonl", turn, call)
        write(self.home / ".codex/sessions/2026/01/rollout-b.jsonl", turn)
        row = self.rate("codex")
        self.assertEqual((row["sessions"], row["loaded"]), (2, 1))

    def test_pi_session_counts_user_messages(self):
        user = {"type": "message", "message": {"role": "user", "content": "q"}}
        read = {"type": "message", "message": {"role": "assistant", "content": [
            {"type": "toolCall", "name": "read", "arguments": {"path": "skills/adjudicate/SKILL.md"}}]}}
        write(self.home / ".pi/agent/sessions/d/x.jsonl", user, read)
        row = self.rate("pi")
        self.assertEqual((row["sessions"], row["loaded"]), (1, 1))

    def test_no_sessions_means_no_rate_not_zero(self):
        self.assertIsNone(self.rate("claude")["rate"])

    def test_gate_violations_only_count_in_the_recent_hours(self):
        ledger = self.home / ".kafstyler/gate.jsonl"
        ledger.parent.mkdir(parents=True)
        recent = time.strftime("%Y-%m-%dT%H:%M:%S+0000", time.gmtime(NOW - 3600))
        old = time.strftime("%Y-%m-%dT%H:%M:%S+0000", time.gmtime(NOW - 3 * 86400))
        ledger.write_text("\n".join(json.dumps(x) for x in [
            {"at": recent, "agent": "claude", "outcome": "unloaded"},
            {"at": recent, "agent": "claude", "outcome": "pass"},
            {"at": old, "agent": "codex", "outcome": "fault"}]) + "\n", encoding="utf-8")
        report = agent_usage.summarize(self.home, days=30, gate_hours=24, now=NOW)
        self.assertEqual(report["violations"], 1)
        self.assertEqual(report["gate"]["codex"], {"fault": 1})

    def test_unmeasured_services_are_listed_with_a_reason(self):
        names = {item["service"] for item in agent_usage.summarize(self.home, 30, now=NOW)["unmeasured"]}
        self.assertIn("cursor", names)
        self.assertIn("hermes", names)


if __name__ == "__main__":
    unittest.main()
