import contextlib
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest import mock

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
        with mock.patch.object(agent_usage, "gate_summary", return_value={
                "gate": {}, "excluded": [], "unverified": [], "split": [], "violations": 0}):
            report = agent_usage.summarize(self.home, days=30, now=NOW)
        return next(row for row in report["services"] if row["service"] == service)

    def counts(self, service: str) -> tuple:
        row = self.rate(service)
        return tuple(row[key] for key in ("answers", "loads", "called"))

    def test_claude_counts_answers_and_loads_per_turn(self):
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
        self.assertEqual(self.counts("claude"), (3, 1, 1))
        self.assertEqual(self.rate("claude")["rate"], 0.333)

    def test_claude_account_homes_are_read_and_a_copied_session_counts_once(self):
        lines = (claude_prompt("hi"), claude_answer())
        write(self.home / ".claude/projects/p/s1.jsonl", *lines)
        write(self.home / "AppData/Roaming/orca/claude-profiles/a/home/projects/p/s1.jsonl", *lines)
        write(self.home / "AppData/Roaming/orca/claude-profiles/a/home/projects/p/s2.jsonl", *lines)
        self.assertEqual(self.counts("claude"), (2, 0, 0))

    def test_codex_turns_and_function_call_loads(self):
        turn = {"type": "event_msg", "payload": {"type": "task_started"}}
        call = {"type": "response_item", "payload": {"type": "function_call", "name": "shell",
                "arguments": json.dumps({"command": ["cat", "/x/skills/canonicalize/SKILL.md"]})}}
        answer = {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": []}}
        write(self.home / ".codex/sessions/2026/01/rollout-a.jsonl", turn, call, answer)
        write(self.home / ".codex/sessions/2026/01/rollout-b.jsonl", turn, answer)
        self.assertEqual(self.counts("codex"), (2, 1, 1))

    def test_pi_turns_count_user_messages(self):
        user = {"type": "message", "message": {"role": "user", "content": "q"}}
        read = {"type": "message", "message": {"role": "assistant", "content": [
            {"type": "toolCall", "name": "read", "arguments": {"path": "skills/adjudicate/SKILL.md"}},
            {"type": "text", "text": "ok"}]}}
        write(self.home / ".pi/agent/sessions/d/x.jsonl", user, read)
        self.assertEqual(self.counts("pi"), (1, 1, 1))

    def test_prompts_before_the_window_are_not_answers(self):
        old = {**claude_prompt("old"), "timestamp": "2000-01-01T00:00:00Z"}
        write(self.home / ".claude/projects/p/s1.jsonl", old, claude_skill("disprove"), claude_answer(),
              {**claude_prompt("new"), "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW))},
              claude_answer())
        self.assertEqual(self.counts("claude"), (1, 0, 0))

    def test_no_answers_means_no_rate_not_zero(self):
        self.assertIsNone(self.rate("claude")["rate"])

    def ledger(self, *entries: tuple) -> None:
        path = self.home / ".kafstyler/gate.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps({"at": at, "agent": agent, "session": "-", "outcome": outcome,
                                           "detail": ""}) + "\n"
                                for at, agent, outcome in entries), encoding="utf-8")

    def stamp(self, seconds_ago: float) -> str:
        return time.strftime("%Y-%m-%dT%H:%M:%S+0000", time.gmtime(NOW - seconds_ago))

    def test_dbt_is_canonical_for_scope_exclusions_unverified_and_splits(self):
        recent = self.stamp(3600)
        old = self.stamp(3 * 86400)
        excluded_from, excluded_to = self.stamp(100), self.stamp(50)
        unverified_from, unverified_to = self.stamp(300), self.stamp(200)
        split_at = self.stamp(40)
        self.ledger((recent, "claude", "unloaded"), (recent, "claude", "pass"),
                    (old, "codex", "fault"),
                    (self.stamp(250), "pi", "blocked"), (self.stamp(80), "pi", "blocked"),
                    (self.stamp(70), "pi", "pass"), (self.stamp(10), "pi", "pass"))
        rules = {"exclude": [{"agent": "pi", "session": "-", "from": excluded_from, "to": excluded_to,
                              "expect": {"blocked": 1, "pass": 1}, "reason": "probe"}],
                 "unverified": [{"agent": "pi", "session": "-", "from": unverified_from, "to": unverified_to,
                                 "reason": "origin"}],
                 "split": [{"agent": "pi", "at": split_at, "reason": "boundary"}]}
        (self.home / ".kafstyler/usage-rules.json").write_text(json.dumps(rules), encoding="utf-8")
        before = (self.home / ".kafstyler/gate.jsonl").read_bytes()
        report = agent_usage.summarize(self.home, days=30, gate_hours=24, now=NOW)
        self.assertEqual((self.home / ".kafstyler/gate.jsonl").read_bytes(), before)
        self.assertEqual(report["violations"], 1)
        self.assertEqual(report["gate"]["claude"]["counts"], {"pass": 1, "unloaded": 1})
        self.assertEqual(report["gate"]["codex"]["counts"], {"fault": 1})
        self.assertEqual(report["gate"]["pi"]["counts"], {"blocked": 1, "pass": 1})
        self.assertEqual((report["excluded"][0]["matched"], report["excluded"][0]["applied"]), (2, True))
        self.assertEqual(report["unverified"][0]["matched"], 1)
        self.assertEqual(report["split"][0]["before"]["counts"], {"blocked": 1})
        self.assertEqual(report["split"][0]["after"]["counts"], {"pass": 1})
        rules["exclude"][0]["expect"] = {"blocked": 1, "pass": 2}
        (self.home / ".kafstyler/usage-rules.json").write_text(json.dumps(rules), encoding="utf-8")
        mismatch = agent_usage.summarize(self.home, days=30, gate_hours=24, now=NOW)
        self.assertFalse(mismatch["excluded"][0]["applied"])
        self.assertEqual(mismatch["gate"]["pi"]["counts"], {"blocked": 2, "pass": 2})

    def test_missing_gate_ledger_fails_fast(self):
        with self.assertRaisesRegex(FileNotFoundError, "gate ledger is missing"):
            agent_usage.gate_summary(self.home, 30, 24)

    def test_unmeasured_services_are_listed_with_a_reason(self):
        raw = io.BytesIO()
        out = io.TextIOWrapper(raw, encoding="utf-8")
        with mock.patch.object(agent_usage, "gate_summary", return_value={
                "gate": {}, "excluded": [], "unverified": [], "split": [], "violations": 0}):
            with contextlib.redirect_stdout(out):
                code = agent_usage.main(["--home", str(self.home), "--json"])
        out.flush()
        report = json.loads(raw.getvalue())
        self.assertEqual(code, 0)
        names = {item["service"] for item in report["unmeasured"]}
        self.assertIn("cursor", names)
        self.assertIn("hermes", names)

    def _create_hermes_db(self, path: Path, sessions: list[str], messages: list[tuple]) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        with contextlib.closing(sqlite3.connect(path)) as conn:
            conn.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, started_at REAL NOT NULL)")
            conn.execute(
                "CREATE TABLE messages ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, role TEXT NOT NULL, "
                "content TEXT, tool_name TEXT, timestamp REAL NOT NULL, active INTEGER NOT NULL DEFAULT 1)"
            )
            conn.executemany("INSERT INTO sessions (id, started_at) VALUES (?, ?)", [(s, NOW) for s in sessions])
            conn.executemany(
                "INSERT INTO messages (session_id, role, content, tool_name, timestamp, active) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                messages,
            )
            conn.commit()
        return path

    def test_hermes_sqlite_reader_counts_answers_and_skill_views(self):
        db = self.home / ".hermes/state.db"
        self._create_hermes_db(
            db,
            ["s1", "s2"],
            [
                ("s1", "user", "hi", None, NOW - 100, 1),
                ("s1", "tool", json.dumps({"success": True, "name": "disprove"}), "skill_view", NOW - 95, 1),
                ("s1", "tool", json.dumps({"success": False, "name": "adjudicate"}), "skill_view", NOW - 94, 1),
                ("s1", "tool", json.dumps({"success": True, "name": "unknown_skill"}), "skill_view", NOW - 93, 1),
                ("s1", "assistant", "done", None, NOW - 90, 1),
                ("s1", "user", "second", None, NOW - 80, 1),
                ("s1", "assistant", "done2", None, NOW - 70, 1),
                ("s2", "user", "old", None, NOW - 40 * 86400, 1),
                ("s2", "tool", json.dumps({"success": True, "name": "canonicalize"}), "skill_view", NOW - 40 * 86400, 1),
                ("s2", "assistant", "old answer", None, NOW - 40 * 86400, 1),
                ("s2", "user", "inactive", None, NOW - 10, 0),
                ("s2", "assistant", "inactive answer", None, NOW - 5, 0),
            ],
        )
        unreadable: list[str] = []
        row = agent_usage.hermes_service_row(db, NOW - 30 * 86400, unreadable)
        self.assertEqual(unreadable, [])
        self.assertEqual(row, {"service": "hermes", "files": 2, "answers": 2, "loads": 1, "called": 1,
                               "rate": 0.5, "gated": False})

    def test_hermes_sqlite_reader_ignores_empty_or_tool_assistant_messages(self):
        db = self.home / ".hermes/state.db"
        self._create_hermes_db(
            db,
            ["s1"],
            [
                ("s1", "user", "q1", None, NOW - 100, 1),
                ("s1", "assistant", "", None, NOW - 99, 1),
                ("s1", "assistant", "   ", None, NOW - 98, 1),
                ("s1", "assistant", None, None, NOW - 97, 1),
                ("s1", "assistant", "calling tool", "skills_list", NOW - 96, 1),
                ("s1", "tool", json.dumps({"skills": ["disprove"]}), "skills_list", NOW - 95, 1),
                ("s1", "user", "q2", None, NOW - 90, 1),
                ("s1", "assistant", "", None, NOW - 89, 1),
                ("s1", "tool", json.dumps({"success": True, "name": "disprove"}), "skill_view", NOW - 88, 1),
                ("s1", "assistant", "final answer", None, NOW - 85, 1),
            ],
        )
        unreadable: list[str] = []
        row = agent_usage.hermes_service_row(db, NOW - 30 * 86400, unreadable)
        self.assertEqual(unreadable, [])
        self.assertEqual(row, {"service": "hermes", "files": 1, "answers": 1, "loads": 1, "called": 1,
                               "rate": 1.0, "gated": False})

    def test_hermes_missing_or_corrupt_db_is_never_faked_as_zero(self):
        unreadable: list[str] = []
        self.assertIsNone(agent_usage.hermes_service_row(self.home / ".hermes/state.db", NOW - 86400, unreadable))
        self.assertEqual(unreadable, [])
        bad = self.home / ".hermes/state.db"
        bad.parent.mkdir(parents=True, exist_ok=True)
        bad.write_text("not a sqlite db", encoding="utf-8")
        self.assertIsNone(agent_usage.hermes_service_row(bad, NOW - 86400, unreadable))
        self.assertEqual(len(unreadable), 1)

    def test_shown_and_render_exclude_skip_from_pass_rate_denominator(self):
        gate = agent_usage.shown(agent_usage.Counter({"pass": 1168, "unloaded": 100, "skip": 147}))
        self.assertEqual(gate["decisions"], 1268)
        self.assertEqual(gate["counts"]["skip"], 147)
        self.assertEqual(gate["pass_rate"], round(1168 / 1268, 3))
        report = {"window_days": 30, "unmeasured": [],
                  "environments": [{"env": "local", "services": [], "gate": {"codex": gate}, "unreadable": []}]}
        lines = agent_usage.render(report)
        self.assertIn("read at stop 1168/1268 = 92.1%", "\n".join(lines))

    def test_shown_only_skip_has_no_pass_rate(self):
        gate = agent_usage.shown(agent_usage.Counter({"skip": 5}))
        self.assertEqual(gate["decisions"], 0)
        self.assertIsNone(gate["pass_rate"])


if __name__ == "__main__":
    unittest.main()
