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

import state_watch as sw  # noqa: E402


class StateWatchTests(unittest.TestCase):
    def test_canonical_sha256_json_key_order_independent(self) -> None:
        a = sw.compute_canonical_sha256(b'{"b": 1, "a": 2}\n', mode="auto")
        b = sw.compute_canonical_sha256(b'{"a":2,"b":1}', mode="auto")
        self.assertEqual(a, b)

    def test_three_state_transitions_and_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "state.json"
            src = Path(tmp) / "data.json"
            src.write_text('{"x": 1, "y": 2}\n', encoding="utf-8")

            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                rc1 = sw.main(["--file", str(src), "--state", str(state), "--json"])
            self.assertEqual(rc1, 0)
            res1 = json.loads(buf.getvalue())
            self.assertEqual(res1["status"], "CHANGED")
            self.assertTrue(res1["canonical_sha256"])

            # Reformatting JSON without semantic change -> NO_DIFF (exit 1)
            src.write_text('{\n  "y": 2,\n  "x": 1\n}\n', encoding="utf-8")
            buf2 = io.StringIO()
            with mock.patch("sys.stdout", buf2):
                rc2 = sw.main(["--file", str(src), "--state", str(state), "--json"])
            self.assertEqual(rc2, 1)
            self.assertEqual(json.loads(buf2.getvalue())["status"], "NO_DIFF")

            # Missing file -> FETCH_ERROR (exit 2)
            buf3 = io.StringIO()
            with mock.patch("sys.stdout", buf3):
                rc3 = sw.main(["--file", str(Path(tmp) / "missing.json"), "--state", str(state), "--json"])
            self.assertEqual(rc3, 2)
            self.assertEqual(json.loads(buf3.getvalue())["status"], "FETCH_ERROR")

    def test_corrupt_state_file_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "state.json"
            state.write_text("{not-json", encoding="utf-8")
            res = sw.evaluate(b"hello", source="text", state_file=str(state))
            self.assertEqual(res["status"], "FETCH_ERROR")
            self.assertEqual(res["exit_code"], 2)


if __name__ == "__main__":
    unittest.main()
