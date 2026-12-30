from __future__ import annotations

import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import needs_you_lint as nyl  # noqa: E402


class NeedsYouLintTests(unittest.TestCase):
    def test_valid_item_passes(self) -> None:
        item = {
            "question": "どちらの方式を採用しますか？",
            "options": ["案A", "案B"],
            "recommended": 0,
        }
        res = nyl.evaluate(item, require_recommended=True)
        self.assertTrue(res["ok"])
        self.assertEqual(res["exit_code"], 0)

    def test_invalid_question_options_and_recommended_fail_exit_2(self) -> None:
        item = {
            "question": "TBD",
            "options": ["案A", "案A"],
            "recommended": 5,
        }
        res = nyl.evaluate(item)
        self.assertFalse(res["ok"])
        self.assertEqual(res["exit_code"], 2)
        self.assertTrue(len(res["errors"]) >= 3)

    def test_bool_recommended_and_missing_required_fail(self) -> None:
        item_bool = {"question": "Q?", "options": ["A", "B"], "recommended": True}
        self.assertEqual(nyl.evaluate(item_bool)["exit_code"], 2)

        item_missing = {"question": "Q?", "options": ["A", "B"]}
        self.assertEqual(nyl.evaluate(item_missing, require_recommended=False)["exit_code"], 0)
        self.assertEqual(nyl.evaluate(item_missing, require_recommended=True)["exit_code"], 2)

    def test_cli_invalid_json_fails_closed(self) -> None:
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            rc = nyl.main(["--text", "{bad-json", "--json"])
        self.assertEqual(rc, 2)
        self.assertFalse(json.loads(buf.getvalue())["ok"])


if __name__ == "__main__":
    unittest.main()
