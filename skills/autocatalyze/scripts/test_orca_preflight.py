import contextlib
import io
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
import types
from unittest.mock import patch

preflight = runpy.run_path(str(Path(__file__).with_name("orca-preflight.py")))
preflight = types.SimpleNamespace(**preflight)


class RepoCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name) / "repo"
        self.repo.mkdir()
        self.git("init", "-b", "main")
        self.git("config", "user.email", "test@example.org")
        self.git("config", "user.name", "Test")
        (self.repo / "tracked").write_text("ok", encoding="utf-8")
        self.git("add", "tracked")
        self.git("commit", "-m", "initial")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True, text=True).stdout.strip()


class InspectTests(RepoCase):
    def test_ready_schema(self):
        result = preflight.inspect(self.repo)
        self.assertEqual(set(result), {"status", "checkout", "branch", "head", "worktree_count", "local_branches", "clean", "stash_empty", "reasons"})
        self.assertEqual(result["status"], "ready")

    def test_dirty_wrong_branch_multiple_worktrees_and_stash(self):
        (self.repo / "tracked").write_text("dirty", encoding="utf-8")
        self.assertIn("checkout contains", preflight.inspect(self.repo)["reasons"][0])
        (self.repo / "tracked").write_text("ok", encoding="utf-8")
        self.git("checkout", "-b", "other")
        self.assertEqual(preflight.inspect(self.repo)["status"], "blocked")
        self.git("checkout", "main")
        other = Path(self.temp.name) / "other"
        subprocess.run(["git", "-C", str(self.repo), "worktree", "add", str(other), "-b", "extra"], check=True, capture_output=True)
        self.assertTrue(any("worktree" in r for r in preflight.inspect(self.repo)["reasons"]))

    def test_stash(self):
        (self.repo / "tracked").write_text("changed", encoding="utf-8")
        self.git("stash", "push", "-m", "test")
        self.assertIn("stash entries need review", preflight.inspect(self.repo)["reasons"])

    def test_non_repo_error_exit(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = preflight.main(["--repo", str(Path(self.temp.name) / "missing")])
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(out.getvalue())["status"], "error")


class GateTests(RepoCase):
    def args(self, **kwargs):
        values = dict(repo=self.repo, ensure_dir=[], require_path=[], require_env=[], require_cmd=[], require_head=None, check=[])
        values.update(kwargs)
        return type("Args", (), values)()

    def test_path_directory_env_secret_and_command(self):
        newdir = self.repo / "logs" / "deep"
        preflight._run_checks(self.args(ensure_dir=[str(newdir)]))
        self.assertTrue(newdir.is_dir())
        with self.assertRaisesRegex(ValueError, "required path"):
            preflight._run_checks(self.args(require_path=[str(self.repo / "absent")]))
        secret = "never-print-this"
        with patch.dict(os.environ, {"PREFLIGHT_SECRET": secret}):
            preflight._run_checks(self.args(require_env=["PREFLIGHT_SECRET"], require_cmd=["git"]))
            with patch.dict(os.environ, {"PREFLIGHT_SECRET": ""}):
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    self.assertEqual(preflight.gate_main(["--require-env", "PREFLIGHT_SECRET"]), 2)
                self.assertNotIn(secret, err.getvalue())

    def test_head_and_check_fail_fast(self):
        head = self.git("rev-parse", "HEAD")
        preflight._run_checks(self.args(require_head=[head[:12]]))
        with self.assertRaisesRegex(ValueError, "HEAD"):
            preflight._run_checks(self.args(require_head=["deadbeef"]))
        with patch.object(preflight.subprocess, "run", return_value=subprocess.CompletedProcess([], 7)) as run:
            with self.assertRaisesRegex(ValueError, "precondition"):
                preflight._run_checks(self.args(check=["deterministic-check --argument value"]))
            self.assertFalse(run.call_args.kwargs["shell"])

    def test_lock_contention_and_release(self):
        lock_path = self.repo / "lock"
        with lock_path.open("a+") as first, lock_path.open("a+") as second:
            preflight._locking(first)
            with self.assertRaises(OSError):
                preflight._locking(second)
        with lock_path.open("a+") as third:
            preflight._locking(third)

    def test_verify_command_path_tokenization(self):
        seen = []
        raw = 'tool "folder with spaces/file.txt"' if os.name != "nt" else 'tool folder^ with^ spaces/file.txt'
        with patch.object(preflight.subprocess, "run", side_effect=lambda cmd, **kw: seen.append((cmd, kw)) or subprocess.CompletedProcess(cmd, 0)):
            preflight._run_verifications([raw], str(self.repo))
        expected = ["tool", "folder with spaces/file.txt"] if os.name != "nt" else __import__("shlex").split(raw, posix=False)
        self.assertEqual(seen[0][0], expected)
        self.assertFalse(seen[0][1]["shell"])
        with patch.object(preflight.subprocess, "run", return_value=subprocess.CompletedProcess([], 3)):
            with self.assertRaisesRegex(ValueError, "verification"):
                preflight._run_verifications(["failing-check"], str(self.repo))

    def test_handoff_verification_pass_fail(self):
        calls = []
        with patch.object(preflight, "_run_verifications", side_effect=lambda cmds, cwd: calls.append((cmds, cwd))):
            preflight._run_verifications(["verify"], str(self.repo))
        self.assertEqual(calls, [(["verify"], str(self.repo))])
        with patch.object(preflight.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)):
            self.assertEqual(preflight._run_verifications(["verify"], str(self.repo)), None)
        with patch.object(preflight.subprocess, "run", return_value=subprocess.CompletedProcess([], 1)):
            with self.assertRaisesRegex(ValueError, "verification"):
                preflight._run_verifications(["verify"], str(self.repo))


class HandoffTests(RepoCase):
    def packet(self):
        head = self.git("rev-parse", "HEAD")
        return {
            "intent": {"request": "飛躍を完了する", "source": "item:170"},
            "decisions": [
                {"decision": "決定的検証を追加する", "rationale": "再現性を保つため", "evidence": [f"commit:{head[:7]}", "event:e2121", "dispatch:ctx_b5609d510e52", "path:tracked"]},
            ],
            "next_action": {"action": "テストを実行する", "done_when": "すべて通る"},
            "verification": [
                {"command": "run-passed", "result": "passed", "exit_code": 0},
                {"command": "run-failed", "result": "failed", "exit_code": 1},
                {"command": "run-later", "result": "not_run", "exit_code": None, "reason": "後で実行"},
            ],
        }

    def write_packet(self, packet=None, raw=None):
        self.packet_counter = getattr(self, "packet_counter", 0) + 1
        path = Path(self.temp.name) / f"packet-{self.packet_counter}.json"
        if raw is None:
            raw = json.dumps(packet, ensure_ascii=False).encode("utf-8")
        path.write_bytes(raw)
        return path

    def assert_invalid(self, packet=None, raw=None, message=None):
        path = self.write_packet(packet, raw)
        with self.assertRaisesRegex(ValueError, message) as caught:
            preflight._load_handoff(str(path), self.repo)
        self.assertNotIn("\n", str(caught.exception))

    def test_valid_packet_render_order(self):
        packet = self.packet()
        path = self.write_packet(packet)
        rendered = preflight._load_handoff(str(path), self.repo)
        markers = ["## 意図", "## 決定と根拠", "## 次の行動", "## 検証結果"]
        positions = [rendered.index(marker) for marker in markers]
        self.assertEqual(positions, sorted(positions))
        self.assertLess(rendered.index("飛躍を完了する"), rendered.index("決定的検証を追加する"))
        self.assertLess(rendered.index("決定的検証を追加する"), rendered.index("テストを実行する"))
        self.assertLess(rendered.index("テストを実行する"), rendered.index("run-passed"))
        self.assertIn("commit:" + self.git("rev-parse", "HEAD")[:7], rendered)
        self.assertIn("not_run (exit_code=null)", rendered)
        self.assertIn("後で実行", rendered)

    def test_schema_rejections(self):
        cases = []
        missing_intent = self.packet()
        del missing_intent["intent"]
        cases.append((missing_intent, None, "missing key"))
        empty_decisions = self.packet()
        empty_decisions["decisions"] = []
        cases.append((empty_decisions, None, "decisions"))
        missing_evidence = self.packet()
        del missing_evidence["decisions"][0]["evidence"]
        cases.append((missing_evidence, None, "evidence"))
        missing_commit = self.packet()
        missing_commit["intent"]["source"] = "commit:" + "0" * 40
        cases.append((missing_commit, None, "commit does not exist"))
        escape = self.packet()
        (Path(self.temp.name) / "outside").write_text("x", encoding="utf-8")
        escape["decisions"][0]["evidence"] = ["path:../outside"]
        cases.append((escape, None, "escapes repository"))
        absolute = self.packet()
        absolute["decisions"][0]["evidence"] = ["path:" + str(self.repo / "tracked")]
        cases.append((absolute, None, "relative"))
        passed_bad = self.packet()
        passed_bad["verification"][0]["exit_code"] = 1
        cases.append((passed_bad, None, "passed requires"))
        failed_zero = self.packet()
        failed_zero["verification"][1]["exit_code"] = 0
        cases.append((failed_zero, None, "failed requires"))
        not_run_no_reason = self.packet()
        del not_run_no_reason["verification"][2]["reason"]
        cases.append((not_run_no_reason, None, "reason"))
        not_run_exit = self.packet()
        not_run_exit["verification"][2]["exit_code"] = 0
        cases.append((not_run_exit, None, "not_run requires"))
        bool_exit = self.packet()
        bool_exit["verification"][0]["exit_code"] = True
        cases.append((bool_exit, None, "passed requires"))
        bool_failed = self.packet()
        bool_failed["verification"][1]["exit_code"] = False
        cases.append((bool_failed, None, "failed requires"))
        unknown_top = self.packet()
        unknown_top["extra"] = 1
        cases.append((unknown_top, None, "unknown key"))
        unknown_nested = self.packet()
        unknown_nested["verification"][0]["reason"] = "unexpected"
        cases.append((unknown_nested, None, "unknown key"))
        cases.append((None, b"{not json", "not valid JSON"))
        cases.append((None, b"", "empty"))
        cases.append((None, b'{"intent":\x00}', "NUL"))
        cases.append((None, b'{"request":"\\u0000"}', "NUL"))
        padded = self.packet()
        padded["intent"]["request"] = "a" * 32_001
        cases.append((padded, None, "32,000 bytes"))
        for packet, raw, message in cases:
            with self.subTest(message=message, packet=packet, raw=raw):
                self.assert_invalid(packet, raw, message)

    def test_rendered_size_limit(self):
        item = {"command": "c", "result": "passed", "exit_code": 0}
        packet = {
            "intent": {"request": "x", "source": "item:1"},
            "decisions": [{"decision": "d", "rationale": "r", "evidence": ["event:e1"]}],
            "next_action": {"action": "a", "done_when": "w"},
            "verification": [item] * 662,
        }
        raw = json.dumps(packet, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.assertLessEqual(len(raw), 32_000)
        self.assertGreater(len(preflight._render_handoff(packet).encode("utf-8")), 32_000)
        self.assert_invalid(raw=raw, message="rendered handoff")

    def test_handoff_cli_selection_and_no_runner_on_invalid_packet(self):
        bad = self.packet()
        bad["decisions"] = []
        bad_path = self.write_packet(bad)
        valid_path = self.write_packet(self.packet())
        err = io.StringIO()
        with patch.object(preflight.subprocess, "Popen") as popen, contextlib.redirect_stderr(err):
            rc = preflight.handoff_main(["--repo", str(self.repo), "--handoff", str(bad_path), "--runner", "codex", "--local-only"])
            self.assertEqual(rc, 2)
            popen.assert_not_called()
            lines = [line for line in err.getvalue().splitlines() if line.strip()]
            self.assertEqual(len(lines), 1)
            err.truncate(0)
            err.seek(0)
            rc = preflight.handoff_main(["--repo", str(self.repo), "--task", "x", "--handoff", str(valid_path), "--runner", "codex"])
            self.assertEqual(rc, 2)
            popen.assert_not_called()
            self.assertIn("exactly one", err.getvalue())
            err.truncate(0)
            err.seek(0)
            rc = preflight.handoff_main(["--repo", str(self.repo), "--runner", "codex"])
            self.assertEqual(rc, 2)
            popen.assert_not_called()
            self.assertIn("required", err.getvalue())

    def test_gate_handoff_validation_and_side_effect_order(self):
        bad = self.packet()
        bad["verification"][0]["exit_code"] = 3
        bad_path = self.write_packet(bad)
        newdir = self.repo / "should-not-exist"
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = preflight.gate_main(["--repo", str(self.repo), "--handoff", str(bad_path), "--ensure-dir", str(newdir)])
        self.assertEqual(rc, 2)
        self.assertFalse(newdir.exists())
        lines = [line for line in err.getvalue().splitlines() if line.strip()]
        self.assertEqual(len(lines), 1)
        self.assertIn("passed requires", lines[0])
        valid_path = self.write_packet(self.packet())
        gate_dir = self.repo / "allowed"
        self.assertEqual(preflight.gate_main(["--repo", str(self.repo), "--handoff", str(valid_path), "--ensure-dir", str(gate_dir)]), 0)
        self.assertTrue(gate_dir.is_dir())


if __name__ == "__main__":
    unittest.main()
