from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
import io

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import evidence_to_done as etd  # noqa: E402


def _write_png(path: Path, payload: bytes) -> Path:
    path.write_bytes(etd.PNG_SIGNATURE + payload)
    return path


class EvidenceToDoneTests(unittest.TestCase):
    def test_valid_usage_target_passes(self) -> None:
        res = etd.evaluate("完了報告\n使用先: scripts/evidence_to_done.py\n")
        self.assertTrue(res["ok"])
        self.assertEqual(res["exit_code"], 0)
        self.assertEqual(res["errors"], [])

    def test_missing_usage_target_fails_exit_2(self) -> None:
        res = etd.evaluate("完了報告のみ\n")
        self.assertFalse(res["ok"])
        self.assertEqual(res["exit_code"], 2)

    def test_empty_and_placeholder_usage_target_fail_exit_2(self) -> None:
        for text in (
            "使用先:\n",
            "使用先:   \n",
            "使用先: TBD\n",
            "使用先: 未定\n",
            "使用先: -\n",
            "使用先: <ここに入れる>\n",
        ):
            with self.subTest(text=text):
                res = etd.evaluate(text)
                self.assertFalse(res["ok"])
                self.assertEqual(res["exit_code"], 2)

    def test_fullwidth_colon_and_bullet_accepted(self) -> None:
        res = etd.evaluate("- 使用先：docs/report.md\n")
        self.assertTrue(res["ok"])
        self.assertEqual(res["exit_code"], 0)

    def test_images_unique_valid_pngs_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            a = _write_png(Path(tmp) / "a.png", b"frame-a")
            b = _write_png(Path(tmp) / "b.png", b"frame-b")
            res = etd.evaluate("使用先: UI\n", images=[str(a), str(b)])
            self.assertTrue(res["ok"])
            self.assertEqual(res["exit_code"], 0)
            self.assertEqual(res["checks"]["images"]["duplicates"], [])

    def test_images_duplicate_md5_fails_exit_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            a = _write_png(Path(tmp) / "a.png", b"same-frame")
            b = _write_png(Path(tmp) / "b.png", b"same-frame")
            res = etd.evaluate("使用先: UI\n", images=[str(a), str(b)])
            self.assertFalse(res["ok"])
            self.assertEqual(res["exit_code"], 2)
            self.assertEqual(len(res["checks"]["images"]["duplicates"]), 1)

    def test_images_missing_empty_and_non_png_fail_exit_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "missing.png"
            empty = Path(tmp) / "empty.png"
            empty.write_bytes(b"")
            bad = Path(tmp) / "bad.png"
            bad.write_bytes(b"not a png")
            for p in (missing, empty, bad):
                with self.subTest(path=p.name):
                    res = etd.evaluate("使用先: UI\n", images=[str(p)])
                    self.assertFalse(res["ok"])
                    self.assertEqual(res["exit_code"], 2)

    def test_strict_mode_fails_on_unconfirmed_markers(self) -> None:
        for text in (
            "使用先: app\nこれは未確認です。\n",
            "使用先: app\nTODO: follow up\n",
            "使用先: app\nWIP\n",
        ):
            with self.subTest(text=text):
                res_loose = etd.evaluate(text, strict=False)
                self.assertTrue(res_loose["ok"])
                self.assertEqual(res_loose["exit_code"], 0)
                self.assertTrue(res_loose["warnings"])

                res_strict = etd.evaluate(text, strict=True)
                self.assertFalse(res_strict["ok"])
                self.assertEqual(res_strict["exit_code"], 2)

    def test_cli_json_output_and_exit_code(self) -> None:
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            rc = etd.main(["--text", "使用先: cli\n", "--json"])
        self.assertEqual(rc, 0)
        payload = json.loads(buf.getvalue())
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["exit_code"], 0)

        buf2 = io.StringIO()
        with mock.patch("sys.stdout", buf2):
            rc2 = etd.main(["--text", "no usage target\n", "--json"])
        self.assertEqual(rc2, 2)
        payload2 = json.loads(buf2.getvalue())
        self.assertFalse(payload2["ok"])
        self.assertEqual(payload2["exit_code"], 2)


if __name__ == "__main__":
    unittest.main()
