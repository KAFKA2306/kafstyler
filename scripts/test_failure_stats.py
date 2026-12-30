"""Unit tests for scripts/failure_stats.py."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import agent_hooks  # noqa: E402
import failure_stats  # noqa: E402


def _write_ledger(home: Path, entries: list[dict | str]) -> Path:
    ledger = home / agent_hooks.MARK / "gate.jsonl"
    ledger.parent.mkdir(parents=True, exist_ok=True)
    lines = [e if isinstance(e, str) else json.dumps(e, ensure_ascii=False) for e in entries]
    ledger.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return ledger


class TestFailureStats(unittest.TestCase):
    def test_missing_ledger_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = failure_stats.main(["--home", tmp, "--json"])
            self.assertEqual(rc, 1)
            report = json.loads(buf.getvalue())
            self.assertEqual(report["status"], "ERROR")
            self.assertEqual(report["environments"][0]["status"], "ERROR")
            self.assertTrue(report["environments"][0]["unreadable"])

    def test_malformed_line_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            _write_ledger(
                home,
                [
                    {"at": "2026-12-30T00:00:00+0900", "agent": "claude", "outcome": "pass", "detail": "adjudicate"},
                    "{not-json",
                ],
            )
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = failure_stats.main(["--home", tmp, "--now", "2026-12-30T09:00:00+09:00", "--json"])
            self.assertEqual(rc, 1)
            report = json.loads(buf.getvalue())
            self.assertEqual(report["status"], "ERROR")
            self.assertEqual(report["environments"][0]["malformed_lines"], 1)

    def test_aggregation_and_ratios(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            _write_ledger(
                home,
                [
                    # Outside 7-day window -> ignored
                    {"at": "2026-12-01T00:00:00+0900", "agent": "claude", "outcome": "fault", "detail": "OldError: old"},
                    # Inside 7-day window
                    {"at": "2026-12-29T10:00:00+0900", "agent": "claude", "outcome": "pass", "detail": "disprove"},
                    {"at": "2026-12-29T11:00:00+0900", "agent": "claude", "outcome": "blocked", "detail": ""},
                    {"at": "2026-12-29T12:00:00+0900", "agent": "claude", "outcome": "unloaded", "detail": ""},
                    {
                        "at": "2026-12-29T13:00:00+0900",
                        "agent": "claude",
                        "outcome": "fault",
                        "detail": "FileNotFoundError: transcript missing",
                    },
                    {
                        "at": "2026-12-29T14:00:00+0900",
                        "agent": "codex",
                        "outcome": "fault",
                        "detail": "FileNotFoundError: transcript missing",
                    },
                ],
            )
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = failure_stats.main(
                    ["--home", tmp, "--days", "7", "--top", "5", "--now", "2026-12-30T09:00:00+09:00", "--json"]
                )
            self.assertEqual(rc, 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(report["status"], "OK")
            env = report["environments"][0]
            self.assertEqual(env["total_decisions"], 5)
            self.assertEqual(env["total_failures"], 4)
            self.assertEqual(env["failure_rate"], 0.8)

            claude = env["agents"]["claude"]
            self.assertEqual(claude["total_decisions"], 4)
            self.assertEqual(claude["total_failures"], 3)
            self.assertEqual(claude["outcomes"]["blocked"]["count"], 1)
            self.assertEqual(claude["outcomes"]["unloaded"]["count"], 1)
            self.assertEqual(claude["outcomes"]["fault"]["count"], 1)
            self.assertEqual(claude["outcomes"]["fault"]["top_reasons"][0]["error_kind"], "FileNotFoundError")

    def test_text_output_contains_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            _write_ledger(
                home,
                [{"at": "2026-12-29T10:00:00+0900", "agent": "pi", "outcome": "blocked", "detail": ""}],
            )
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = failure_stats.main(["--home", tmp, "--now", "2026-12-30T09:00:00+09:00"])
            self.assertEqual(rc, 0)
            text = buf.getvalue()
            self.assertIn("failure-stats window: last 7 days", text)
            self.assertIn("pi: decisions=1 failures=1", text)
            self.assertIn("blocked: 1", text)


if __name__ == "__main__":
    unittest.main()
