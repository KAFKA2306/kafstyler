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


class DoctorAndRecoveryTests(RepoCase):
    def test_classify_error_policies(self):
        self.assertTrue(preflight.classify_error_signal("ECONNRESET")["retryable"])
        self.assertEqual(preflight.classify_error_signal("ECONNRESET")["max_retries"], 2)
        self.assertEqual(preflight.classify_error_signal("HTTP 429 rate limit")["max_retries"], 0)
        self.assertEqual(preflight.classify_error_signal("No audited ZDR providers")["exit_code"], 2)
        self.assertEqual(preflight.classify_error_signal("Pending SSE event exceeded")["exit_code"], 2)
        self.assertEqual(preflight.classify_error_signal("MSYS Program Files/Git/v1")["error_class"], "cli_path_mangling")
        self.assertEqual(preflight.classify_error_signal("__pycache__")["error_class"], "dirty_generated_cache")
        self.assertEqual(preflight.classify_error_signal("WindowsApps\\python.exe")["error_class"], "stub_runtime")
        self.assertEqual(preflight.classify_error_signal("CAPTCHA required")["error_class"], "true_human_gate")
        self.assertEqual(preflight.classify_error_signal("queue_saturated")["error_class"], "local_queue_saturated")
        self.assertEqual(preflight.classify_error_signal("queue_saturated")["max_retries"], 1)
        self.assertEqual(preflight.classify_error_signal("gpu_vram_busy")["error_class"], "local_gpu_vram_busy")
        self.assertFalse(preflight.classify_error_signal("gpu_vram_busy")["retryable"])
        self.assertEqual(preflight.classify_error_signal("ECONNREFUSED")["error_class"], "local_server_down")
        self.assertTrue(preflight.classify_error_signal("ECONNREFUSED")["escalate"])
        self.assertEqual(preflight.classify_error_signal("UND_ERR_SOCKET")["error_class"], "socket_drop")
        self.assertEqual(preflight.classify_error_signal("AI.Error: No audited ZDR (Zero Data Retention) providers")["error_class"], "zdr_unavailable")
        self.assertEqual(
            preflight.classify_error_signal("OpenCode is rate-limited and retrying. Your Vercel Token Pass 5-hour limit is used up.")["error_class"],
            "rate_limit",
        )
        self.assertEqual(preflight.classify_error_signal("rate limited")["error_class"], "rate_limit")
        self.assertEqual(preflight.classify_error_signal("usage limit")["error_class"], "rate_limit")
        self.assertEqual(preflight.classify_error_signal("command not found")["error_class"], "missing_prerequisite")
        unknown = preflight.classify_error_signal("weird vendor kaboom")
        self.assertEqual(unknown["error_class"], "unknown")
        self.assertFalse(unknown["retryable"])
        self.assertEqual(unknown["max_retries"], 0)
        self.assertTrue(unknown["escalate"])
        self.assertEqual(unknown["exit_code"], 2)
        self.assertEqual(unknown["action"], "inspect redacted error signal before acting")

    def test_doctor_lints_config_without_printing_secrets(self):
        cfg = self.repo / "opencode.json"
        cfg.write_text(json.dumps({
            "providers": {
                "vercel": {"settings": {"encoding": "json"}, "apiKey": "TOP_SECRET_VALUE", "type": "openai-compatible"}
            },
            "compaction": {"auto": True},
        }), encoding="utf-8")
        log = self.repo / "opencode.log"
        log.write_text('timestamp=2099-01-01T00:00:00Z level=ERROR cause="AI.Error: No audited ZDR (Zero Data Retention) providers are available"\n', encoding="utf-8")
        pi_settings = self.repo / "settings.json"
        pi_settings.write_text(json.dumps({
            "retry": {"maxRetries": 4, "provider": {"timeoutMs": 7200000}},
            "httpIdleTimeoutMs": 7200000,
        }), encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = preflight.doctor_main([
                "--repo", str(self.repo),
                "--opencode-config", str(cfg),
                "--opencode-log", str(log),
                "--pi-settings", str(pi_settings),
                "--plugin-mirror", str(self.repo / "no-mirror"),
                "--sync-state", str(self.repo / "no-state.json"),
            ])
        self.assertEqual(rc, 2)
        text = out.getvalue()
        self.assertNotIn("TOP_SECRET_VALUE", text)
        data = json.loads(text)
        self.assertEqual(data["checks"]["opencode_config"]["status"], "warn")
        self.assertEqual(data["checks"]["opencode_log"]["counts"]["zdr_unavailable"], 1)
        self.assertEqual(data["checks"]["pi_settings"]["status"], "warn")
        self.assertEqual(len(data["checks"]["pi_settings"]["warnings"]), 2)

        out_ack = io.StringIO()
        with contextlib.redirect_stdout(out_ack):
            rc_ack = preflight.doctor_main([
                "--repo", str(self.repo),
                "--opencode-config", str(cfg),
                "--opencode-log", str(log),
                "--pi-settings", str(pi_settings),
                "--plugin-mirror", str(self.repo / "no-mirror"),
                "--sync-state", str(self.repo / "no-state.json"),
                "--acknowledged-before", "2099-01-01T00:00:01Z",
            ])
        self.assertNotEqual(rc_ack, 2)
        ack_data = json.loads(out_ack.getvalue())
        self.assertEqual(ack_data["checks"]["opencode_log"]["acknowledged_errors"]["zdr_unavailable"], 1)
        self.assertEqual(ack_data["checks"]["opencode_log"]["counts"], {})

        err_ack = io.StringIO()
        with contextlib.redirect_stderr(err_ack):
            rc_bad = preflight.doctor_main(["--repo", str(self.repo), "--acknowledged-before", "not-a-date"])
        self.assertEqual(rc_bad, 2)

    def test_consolidate_precheck_changed_noop_and_missing(self):
        mem = self.repo / "memory"
        mem.mkdir()
        (mem / "a.md").write_text("hello", encoding="utf-8")
        state = Path(self.temp.name) / "state.json"

        out1 = io.StringIO()
        with contextlib.redirect_stdout(out1):
            rc1 = preflight.consolidate_precheck_main(["--input", str(mem), "--state-file", str(state), "--commit-state"])
        self.assertEqual(rc1, 0)
        self.assertEqual(json.loads(out1.getvalue())["status"], "changed")

        out2 = io.StringIO()
        with contextlib.redirect_stdout(out2):
            rc2 = preflight.consolidate_precheck_main(["--input", str(mem), "--state-file", str(state)])
        self.assertEqual(rc2, 1)
        self.assertEqual(json.loads(out2.getvalue())["status"], "noop")

        (mem / "a.md").write_text("updated", encoding="utf-8")
        out3 = io.StringIO()
        with contextlib.redirect_stdout(out3):
            rc3 = preflight.consolidate_precheck_main(["--input", str(mem), "--state-file", str(state)])
        self.assertEqual(rc3, 0)
        self.assertEqual(json.loads(out3.getvalue())["delta"]["modified"], ["memory/a.md"])

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc4 = preflight.consolidate_precheck_main(["--input", str(self.repo / "missing"), "--state-file", str(state)])
        self.assertEqual(rc4, 2)


    def test_local_llm_lock_free_busy_release_and_validation(self):
        lock_dir = Path(self.temp.name) / "locks"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = preflight.local_llm_lock_main(["--slot", "local-muse", "--lock-dir", str(lock_dir), "--check"])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out.getvalue())["status"], "free")

        # Invalid slot and wait-ms > 30000
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc_bad_slot = preflight.local_llm_lock_main(["--slot", "../bad", "--lock-dir", str(lock_dir), "--check"])
        self.assertEqual(rc_bad_slot, 2)
        err2 = io.StringIO()
        with contextlib.redirect_stderr(err2):
            rc_bad_wait = preflight.local_llm_lock_main(["--slot", "ok-slot", "--lock-dir", str(lock_dir), "--wait-ms", "30001", "--check"])
        self.assertEqual(rc_bad_wait, 2)

        # Hold lock and verify --check and --run return busy (exit 1) without running second command
        lock_path = lock_dir / "local-muse.lock"
        meta_path = lock_dir / "local-muse.meta.json"
        lock_dir.mkdir(parents=True, exist_ok=True)
        meta_path.write_text(json.dumps({"pid": 12345, "started_at_utc": "2026-12-20T00:00:00+00:00", "label": "holder", "slot": "local-muse"}), encoding="utf-8")
        marker = Path(self.temp.name) / "should_not_exist.txt"
        with lock_path.open("a+") as held:
            preflight._locking(held)
            out_busy = io.StringIO()
            with contextlib.redirect_stdout(out_busy):
                rc_busy = preflight.local_llm_lock_main(["--slot", "local-muse", "--lock-dir", str(lock_dir), "--check"])
            self.assertEqual(rc_busy, 1)
            busy_payload = json.loads(out_busy.getvalue())
            self.assertEqual(busy_payload["status"], "busy")
            self.assertEqual(busy_payload["holder"]["label"], "holder")

            out_run_busy = io.StringIO()
            with contextlib.redirect_stdout(out_run_busy):
                rc_run_busy = preflight.local_llm_lock_main([
                    "--slot", "local-muse", "--lock-dir", str(lock_dir),
                    "--run", "--", sys.executable, "-c", f"from pathlib import Path; Path({str(marker)!r}).write_text('ran')",
                ])
            self.assertEqual(rc_run_busy, 1)
            self.assertEqual(json.loads(out_run_busy.getvalue())["action"], "defer_or_fallback")
            self.assertFalse(marker.exists())

        # After lock released, --run succeeds and propagates failure cleanly, always releasing lock
        rc_ok = preflight.local_llm_lock_main([
            "--slot", "local-muse", "--lock-dir", str(lock_dir), "--label", "ok-test",
            "--run", "--", sys.executable, "-c", "pass",
        ])
        self.assertEqual(rc_ok, 0)
        self.assertFalse(meta_path.exists())

        rc_fail = preflight.local_llm_lock_main([
            "--slot", "local-muse", "--lock-dir", str(lock_dir),
            "--run", "--", sys.executable, "-c", "raise SystemExit(7)",
        ])
        self.assertEqual(rc_fail, 7)
        self.assertFalse(meta_path.exists())

        out_free = io.StringIO()
        with contextlib.redirect_stdout(out_free):
            rc_free = preflight.local_llm_lock_main(["--slot", "local-muse", "--lock-dir", str(lock_dir), "--check"])
        self.assertEqual(rc_free, 0)

    def test_trim_output_passthrough_errors_minified_and_save_dir(self):
        small = "line1\nline2\n"
        out, trimmed = preflight.trim_output_text(small, max_lines=10, max_bytes=1024)
        self.assertFalse(trimmed)
        self.assertEqual(out, small)

        lines = [f"head {i}" for i in range(5)]
        lines += ["ok middle 1", "ERROR: boom happened", "ERROR: boom happened", "WARNING: slow timeout", "ok middle 2"]
        lines += [f"tail {i}" for i in range(5)]
        big = "\n".join(lines) + "\n"
        save_dir = Path(self.temp.name) / "saved"
        out2, trimmed2 = preflight.trim_output_text(big, max_lines=10, max_bytes=4096, head=3, tail=3, max_errors=5, save_dir=save_dir)
        self.assertTrue(trimmed2)
        self.assertIn("[trimmed: 15 lines,", out2)
        self.assertIn("[saved_full:", out2)
        self.assertIn("head 0", out2)
        self.assertIn("L7: ERROR: boom happened", out2)
        self.assertEqual(out2.count("ERROR: boom happened"), 1)
        self.assertIn("L9: WARNING: slow timeout", out2)
        self.assertIn("tail 4", out2)
        saved_files = list(save_dir.glob("trimmed-*.txt"))
        self.assertEqual(len(saved_files), 1)
        self.assertEqual(saved_files[0].read_text(encoding="utf-8"), big)

        minified = "X" * 200_000
        out3, trimmed3 = preflight.trim_output_text(minified, max_lines=10, max_bytes=1024, head=2, tail=2)
        self.assertTrue(trimmed3)
        self.assertLessEqual(len(out3.encode("utf-8")), 1024 + 512)


if __name__ == "__main__":
    unittest.main()
