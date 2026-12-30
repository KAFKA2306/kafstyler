"""Unit tests for scripts/safe_dispatch.py."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import safe_dispatch  # noqa: E402


class TestLlmWindow(unittest.TestCase):
    def test_blocked_windows_jst(self) -> None:
        for raw in ("2026-12-30T02:00:00+09:00", "2026-12-30T10:30:00+09:00", "2026-12-30T16:59:59+09:00"):
            res = safe_dispatch.check_llm_window(safe_dispatch.parse_now(raw))
            self.assertEqual(res["status"], "BLOCKED_WINDOW", raw)
            self.assertEqual(res["exit_code"], 2, raw)

    def test_allowed_windows_jst(self) -> None:
        for raw in ("2026-12-30T01:59:59+09:00", "2026-12-30T03:00:00+09:00", "2026-12-30T09:59:59+09:00", "2026-12-30T17:00:00+09:00"):
            res = safe_dispatch.check_llm_window(safe_dispatch.parse_now(raw))
            self.assertEqual(res["status"], "OK", raw)
            self.assertEqual(res["exit_code"], 0, raw)

    def test_invalid_now_fails_closed(self) -> None:
        rc = safe_dispatch.main(["--now", "not-a-timestamp", "--json"])
        self.assertEqual(rc, 2)


class TestGitStatus(unittest.TestCase):
    def test_missing_repo_fails_closed(self) -> None:
        res = safe_dispatch.check_git_status("/nonexistent/path/for/safe-dispatch-test")
        self.assertEqual(res["status"], "ERROR")
        self.assertEqual(res["exit_code"], 2)

    def test_dirty_warn_and_strict_block(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", tmp], check=True, capture_output=True)
            (Path(tmp) / "untracked.txt").write_text("hi\n", encoding="utf-8")

            warn_res = safe_dispatch.check_git_status(tmp, strict=False)
            self.assertEqual(warn_res["status"], "WARN")
            self.assertEqual(warn_res["untracked_count"], 1)
            self.assertEqual(warn_res["exit_code"], 0)

            strict_res = safe_dispatch.check_git_status(tmp, strict=True)
            self.assertEqual(strict_res["status"], "BLOCKED_DIRTY")
            self.assertEqual(strict_res["exit_code"], 2)


class TestDefaultModels(unittest.TestCase):
    def test_missing_default_models_fails_closed(self) -> None:
        res = safe_dispatch.check_default_models("/nonexistent/default-models.json", None)
        self.assertEqual(res["status"], "ERROR")
        self.assertEqual(res["exit_code"], 2)

    def test_missing_scan_file_fails_closed(self) -> None:
        res = safe_dispatch.check_default_models(None, ["/nonexistent/scan.md"])
        self.assertEqual(res["status"], "ERROR")
        self.assertEqual(res["exit_code"], 2)

    def test_hardcoded_model_detected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            models_path = Path(tmp) / "default-models.json"
            models_path.write_text(
                json.dumps({"providers": {"codex": {"model": "my-custom-model-v1"}}}),
                encoding="utf-8",
            )
            scan_path = Path(tmp) / "doc.md"
            scan_path.write_text("Use gpt-4o or my-custom-model-v1 directly.\n", encoding="utf-8")

            res = safe_dispatch.check_default_models(str(models_path), [str(scan_path)])
            self.assertEqual(res["status"], "HARDCODED_MODEL_DETECTED")
            self.assertEqual(res["exit_code"], 2)
            matches = res["findings"][0]["matches"]
            self.assertIn("gpt-4o", matches)
            self.assertIn("my-custom-model-v1", matches)

    def test_clean_scan_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            models_path = Path(tmp) / "default-models.json"
            models_path.write_text(
                json.dumps({"providers": {"codex": {"model": "my-custom-model-v1"}}}),
                encoding="utf-8",
            )
            scan_path = Path(tmp) / "doc.md"
            scan_path.write_text("Refer to governance/default-models.json dynamically.\n", encoding="utf-8")

            res = safe_dispatch.check_default_models(str(models_path), [str(scan_path)])
            self.assertEqual(res["status"], "OK")
            self.assertEqual(res["exit_code"], 0)


if __name__ == "__main__":
    unittest.main()
