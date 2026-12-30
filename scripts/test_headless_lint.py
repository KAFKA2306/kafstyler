#!/usr/bin/env python3
"""Unit tests for scripts/headless_lint.py."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import headless_lint  # noqa: E402


class HeadlessLintTests(unittest.TestCase):
    def test_python_subprocess_flagged_when_missing_creationflags(self) -> None:
        src = (
            "import subprocess\n"
            "subprocess.run(['echo', 'hi'])\n"
            "subprocess.Popen(['cmd'])\n"
            "subprocess.call(['dir'])\n"
        )
        violations = headless_lint.lint_python_text(src, "a.py")
        self.assertEqual(len(violations), 3)
        self.assertTrue(all(v["rule"] == "py-subprocess-no-window" for v in violations))

    def test_python_subprocess_passes_with_creationflags_or_no_window(self) -> None:
        src = (
            "import subprocess\n"
            "from subprocess import Popen, CREATE_NO_WINDOW\n"
            "subprocess.run(['echo'], creationflags=subprocess.CREATE_NO_WINDOW)\n"
            "Popen(['echo'], creationflags=CREATE_NO_WINDOW)\n"
            "subprocess.call(['echo'], creationflags=0x08000000)\n"
        )
        self.assertEqual(headless_lint.lint_python_text(src, "ok.py"), [])

    def test_python_comments_and_strings_ignored(self) -> None:
        src = (
            "# subprocess.run(['ignored'])\n"
            "MSG = \"subprocess.Popen(['ignored'])\"\n"
        )
        self.assertEqual(headless_lint.lint_python_text(src, "c.py"), [])

    def test_powershell_start_process_rules(self) -> None:
        src = (
            "# Start-Process notepad.exe\n"
            "<#\nStart-Process calc.exe\n#>\n"
            "Start-Process notepad.exe\n"
            "Start-Process notepad.exe -WindowStyle Hidden\n"
            "Start-Process notepad.exe -NoNewWindow\n"
        )
        violations = headless_lint.lint_powershell_text(src, "s.ps1")
        self.assertEqual(len(violations), 1)
        self.assertEqual(violations[0]["line"], 5)
        self.assertEqual(violations[0]["rule"], "ps-start-process-window")

    def test_xml_and_json_definition_rules(self) -> None:
        xml_src = (
            "<!-- conhost.exe python.exe -->\n"
            "<Command>conhost.exe</Command>\n"
            "<Command>conhost.exe --headless</Command>\n"
            "<Command>C:\\Python312\\python.exe</Command>\n"
            "<Command>C:\\Python312\\pythonw.exe</Command>\n"
        )
        xml_v = headless_lint.lint_definition_text(xml_src, "task.xml", is_xml=True)
        rules = [v["rule"] for v in xml_v]
        self.assertEqual(rules, ["def-conhost-headless", "def-pythonw-missing"])

        json_src = (
            "// conhost.exe python.exe\n"
            '{"cmd": "conhost.exe foo"}\n'
            '{"cmd": "conhost.exe --headless foo"}\n'
        )
        json_v = headless_lint.lint_definition_text(json_src, "task.json", is_xml=False)
        self.assertEqual(len(json_v), 1)
        self.assertEqual(json_v[0]["rule"], "def-conhost-headless")

    def test_cli_exit_codes_and_json_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ok_file = Path(tmp) / "ok.py"
            ok_file.write_text("x = 1\n", encoding="utf-8")
            bad_file = Path(tmp) / "bad.py"
            bad_file.write_text("import subprocess\nsubprocess.run(['ls'])\n", encoding="utf-8")

            buf = StringIO()
            with redirect_stdout(buf):
                rc_ok = headless_lint.main([str(ok_file), "--json"])
            self.assertEqual(rc_ok, 0)
            payload_ok = json.loads(buf.getvalue())
            self.assertTrue(payload_ok["ok"])
            self.assertEqual(payload_ok["violation_count"], 0)

            buf2 = StringIO()
            with redirect_stdout(buf2):
                rc_bad = headless_lint.main([tmp, "--json"])
            self.assertEqual(rc_bad, 2)
            payload_bad = json.loads(buf2.getvalue())
            self.assertFalse(payload_bad["ok"])
            self.assertEqual(payload_bad["violation_count"], 1)

            buf3 = StringIO()
            with redirect_stdout(buf3):
                rc_missing = headless_lint.main([str(Path(tmp) / "nope.py")])
            self.assertEqual(rc_missing, 2)


if __name__ == "__main__":
    unittest.main()
