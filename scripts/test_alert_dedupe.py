from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import alert_dedupe as ad  # noqa: E402


class AlertDedupeTests(unittest.TestCase):
    def test_suppresses_same_state_and_notifies_on_transition(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sf = str(Path(tmp) / "dedupe.json")

            r1 = ad.evaluate(worker="w1", task="t1", state="RUNNING", state_file=sf, now="2026-12-30T00:00:00Z")
            self.assertEqual(r1["action"], "NOTIFY")
            self.assertEqual(r1["exit_code"], 0)
            self.assertTrue(r1["notify"])

            r2 = ad.evaluate(worker="w1", task="t1", state="RUNNING", state_file=sf, now="2026-12-30T00:01:00Z")
            self.assertEqual(r2["action"], "SUPPRESS")
            self.assertEqual(r2["exit_code"], 1)
            self.assertFalse(r2["notify"])
            self.assertEqual(r2["suppressed_count"], 1)

            r3 = ad.evaluate(worker="w1", task="t1", state="FAILED", state_file=sf, now="2026-12-30T00:02:00Z")
            self.assertEqual(r3["action"], "NOTIFY")
            self.assertEqual(r3["exit_code"], 0)
            self.assertEqual(r3["previous_state"], "RUNNING")
            self.assertEqual(r3["transition_count"], 2)

            # Different task with same worker notifies independently.
            r4 = ad.evaluate(worker="w1", task="t2", state="FAILED", state_file=sf, now="2026-12-30T00:03:00Z")
            self.assertEqual(r4["action"], "NOTIFY")
            self.assertEqual(r4["exit_code"], 0)

    def test_cli_json_and_error_on_empty_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sf = str(Path(tmp) / "dedupe.json")
            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                rc = ad.main(["--worker", " ", "--task", "t1", "--state", "OK", "--state-file", sf, "--json"])
            self.assertEqual(rc, 2)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["action"], "ERROR")


if __name__ == "__main__":
    unittest.main()
