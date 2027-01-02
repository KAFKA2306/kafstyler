from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "item_evidence_fetch.py"


def _write_json(path: Path, data: object) -> Path:
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


class ItemEvidenceFetchTests(unittest.TestCase):
    def run_fetch(self, item: dict, dispatches: object) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            item_path = _write_json(root / "item.json", {"ok": True, "result": {"item": item}})
            dispatch_path = _write_json(root / "dispatch.json", dispatches)
            return subprocess.run(
                [sys.executable, str(SCRIPT), "--item-fixture", str(item_path), "--dispatch-fixture", str(dispatch_path)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )

    def test_complete_item_with_dispatch_and_pr_exits_zero(self) -> None:
        result = self.run_fetch(
            {"number": 528, "title": "evidence", "status": "done", "links": [
                {"kind": "dispatch", "ref": "ctx_a", "report": {"subject": "full report", "body": "complete"}},
                "pr:96",
            ]},
            {"ctx_a": {"dispatchId": "ctx_a", "state": "succeeded", "agent": "codex", "workspace": "w528"}},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        output = json.loads(result.stdout)
        self.assertTrue(output["complete"])
        self.assertEqual(output["dispatches"][0]["status"], "ok")
        self.assertEqual(output["prs"], ["96"])

    def test_missing_and_unreadable_dispatches_exit_two(self) -> None:
        for fixture in ({}, {"ctx_a": {"dispatchId": "ctx_a", "state": "succeeded"}}):
            with self.subTest(fixture=fixture):
                result = self.run_fetch(
                    {"number": 1, "links": ["dispatch:ctx_a"]}, fixture
                )
                self.assertEqual(result.returncode, 2)
                output = json.loads(result.stdout)
                self.assertFalse(output["complete"])
                self.assertNotEqual(output["dispatches"][0]["status"], "ok")

    def test_full_dispatch_report_recovers_truncated_item_summary(self) -> None:
        result = self.run_fetch(
            {"number": 2, "links": [{"kind": "dispatch", "ref": "ctx_a", "report": {"subject": "short", "body": "truncated…"}}]},
            {"ctx_a": {"dispatchId": "ctx_a", "state": "succeeded", "workspace": "w2", "report": {"subject": "actual full subject", "body": "full untruncated dispatch evidence"}}},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        dispatch = json.loads(result.stdout)["dispatches"][0]
        self.assertEqual(dispatch["report_subject"], "actual full subject")
        self.assertEqual(dispatch["report_body"], "full untruncated dispatch evidence")

    def test_item_without_evidence_exits_two(self) -> None:
        result = self.run_fetch({"number": 3, "links": []}, {})
        self.assertEqual(result.returncode, 2)
        self.assertFalse(json.loads(result.stdout)["complete"])


if __name__ == "__main__":
    unittest.main()
