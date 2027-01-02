from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "item_evidence_fetch.py"
sys.path.insert(0, str(SCRIPT.parent))
import item_evidence_fetch as fetcher  # noqa: E402


def _write_json(path: Path, data: object) -> Path:
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def _reader_sequence(*responses):
    remaining = iter(responses)

    def read(_command):
        return next(remaining)

    return read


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
                {"kind": "dispatch", "ref": "ctx_a", "report": {"subject": "short", "body": "item summary"}},
                "pr:96",
            ]},
            {"ctx_a": {"dispatchId": "ctx_a", "state": "succeeded", "agent": "codex", "workspace": "w528", "report": {"subject": "full report", "body": "complete"}}},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        output = json.loads(result.stdout)
        self.assertTrue(output["complete"])
        self.assertEqual(output["dispatches"][0]["status"], "ok")
        self.assertEqual(output["prs"], ["96"])

    def test_missing_and_unreadable_dispatches_exit_two(self) -> None:
        for fixture in ({}, {"ctx_a": {"dispatchId": "ctx_a", "state": "succeeded"}}):
            with self.subTest(fixture=fixture):
                result = self.run_fetch({"number": 1, "links": ["dispatch:ctx_a"]}, fixture)
                self.assertEqual(result.returncode, 2)
                output = json.loads(result.stdout)
                self.assertFalse(output["complete"])
                self.assertNotEqual(output["dispatches"][0]["status"], "ok")

    def test_full_dispatch_report_overrides_truncated_item_summary(self) -> None:
        result = self.run_fetch(
            {"number": 2, "links": [{"kind": "dispatch", "ref": "ctx_a", "report": {"subject": "short", "body": "truncated…"}}]},
            {"ctx_a": {"dispatchId": "ctx_a", "state": "succeeded", "workspace": "w2", "report": {"subject": "actual full subject", "body": "full untruncated dispatch evidence"}}},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        dispatch = json.loads(result.stdout)["dispatches"][0]
        self.assertEqual(dispatch["report_subject"], "actual full subject")
        self.assertEqual(dispatch["report_body"], "full untruncated dispatch evidence")

    def test_truncated_worker_read_never_counts_as_complete(self) -> None:
        reads = _reader_sequence(
            {"ok": True, "result": {"dispatchId": "ctx_a", "state": "succeeded"}},
            {"ok": True, "result": {"transcript": {"messages": [{"role": "assistant", "blocks": [{"type": "text", "text": "report… (truncated)"}]}]}}},
        )
        item = {"number": 4, "links": [{"kind": "dispatch", "ref": "ctx_a", "report": {"subject": "item summary", "body": "item fallback"}}]}
        result = fetcher.fetch({"ok": True, "result": {"item": item}}, orca_reader=reads)
        self.assertEqual(result["dispatches"][0]["status"], "truncated")
        self.assertFalse(result["complete"])
        self.assertEqual(result["missing_evidence"][0]["status"], "truncated")

    def test_clipped_json_flag_never_counts_as_complete(self) -> None:
        reads = _reader_sequence(
            {"ok": True, "result": {"dispatchId": "ctx_a", "state": "succeeded"}},
            {"ok": True, "clipped": True, "result": {"transcript": {"messages": []}}},
        )
        item = {"number": 6, "links": ["dispatch:ctx_a"]}
        result = fetcher.fetch({"ok": True, "result": {"item": item}}, orca_reader=reads)
        self.assertEqual(result["dispatches"][0]["status"], "truncated")
        self.assertFalse(result["complete"])

    def test_item_link_fallback_does_not_pass_when_worker_show_fails(self) -> None:
        def reads(_command):
            raise RuntimeError("worker-show unavailable")

        item = {"number": 5, "links": [{"kind": "dispatch", "ref": "ctx_a", "report": {"subject": "item summary", "body": "fallback text"}}]}
        result = fetcher.fetch({"ok": True, "result": {"item": item}}, orca_reader=reads)
        self.assertEqual(result["dispatches"][0]["status"], "unreadable")
        self.assertFalse(result["complete"])

    def test_live_item_show_args_do_not_forward_unsupported_bot_flag(self) -> None:
        calls = []

        def reads(command):
            calls.append(command)
            return {"ok": True, "result": {"item": {"number": 33, "links": []}}}

        output = StringIO()
        with redirect_stdout(output):
            self.assertEqual(fetcher.main(["--item", "33"], orca_reader=reads), 2)
        self.assertEqual(calls, [["bot", "item", "show", "33", "--json"]])

    def test_bot_flag_fails_loud_with_unsupported_message(self) -> None:
        with self.assertRaisesRegex(SystemExit, "--bot is unsupported"):
            fetcher.main(["--item", "33", "--bot", "puff"])

    def test_item_without_evidence_exits_two(self) -> None:
        result = self.run_fetch({"number": 3, "links": []}, {})
        self.assertEqual(result.returncode, 2)
        self.assertFalse(json.loads(result.stdout)["complete"])


if __name__ == "__main__":
    unittest.main()
