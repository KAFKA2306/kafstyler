import contextlib
import io
import json
import hashlib
import os
import shutil
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
import types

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
    def test_lock_contention_and_release(self):
        lock_path = self.repo / "lock"
        with lock_path.open("a+") as first, lock_path.open("a+") as second:
            preflight._locking(first)
            with self.assertRaises(OSError):
                preflight._locking(second)
        with lock_path.open("a+") as third:
            preflight._locking(third)


@unittest.skipIf(os.name == "nt", "POSIX fixture launcher; no real provider is contacted")
class HandoffSkillTests(RepoCase):
    def setUp(self):
        super().setUp()
        self.bin = Path(self.temp.name) / "bin"
        self.bin.mkdir()
        self.capture = self.repo / ".git/captured-request"
        for name in preflight.RUNNERS:
            script = self.bin / name
            script.write_text(
                "#!" + sys.executable + "\nimport pathlib, sys\n"
                "payload = sys.argv[1][9:] if sys.argv[1].startswith('--prompt=') else sys.stdin.read()\n"
                "pathlib.Path('.git/captured-request').write_text(payload, encoding='utf-8')\n",
                encoding="utf-8",
            )
            script.chmod(0o700)

    def handoff(self, entry, runner, *extra):
        return subprocess.run(
            [sys.executable, "-B", str(entry), "handoff", "--repo", str(self.repo),
             "--runner", runner, "--task", "-", "--local-only", *extra],
            input="approved task only\n", text=True, capture_output=True,
            env={**os.environ, "PATH": str(self.bin) + os.pathsep + os.environ["PATH"]},
        )

    def test_same_canonical_body_reaches_each_handoff_runner(self):
        entry = Path(__file__).with_name("orca-preflight.py")
        root = entry.resolve().parents[3]
        for runner in preflight.RUNNERS:
            with self.subTest(runner=runner):
                skill = "adjudicate" if runner == "agy" else "autocatalyze"
                extra = ["--skill", skill] if runner == "agy" else []
                raw = (root / "skills" / skill / "SKILL.md").read_bytes()
                result = self.handoff(entry, runner, *extra)
                self.assertEqual(result.returncode, 0, result.stderr)
                payload = self.capture.read_text(encoding="utf-8")
                self.assertIn(raw.decode("utf-8").replace("\r\n", "\n"), payload)
                self.assertTrue(payload.endswith("## Approved work item\n\napproved task only\n"))
                self.assertIn(f"skill={skill} sha256={hashlib.sha256(raw).hexdigest()}", result.stderr)

    def test_missing_skill_stops_before_runner_starts(self):
        root = Path(self.temp.name) / "isolated-kafstyler"
        entry = root / "skills/autocatalyze/scripts/orca-preflight.py"
        entry.parent.mkdir(parents=True)
        (root / "scripts").mkdir()
        existing = Path(__file__).with_name("orca-preflight.py").resolve()
        shutil.copyfile(existing, entry)
        shutil.copyfile(existing.parents[3] / "scripts/agent_hooks.py", root / "scripts/agent_hooks.py")
        result = self.handoff(entry, "codex")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("SKILL.md", result.stderr)
        self.assertFalse(self.capture.exists())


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
        gate = Path(self.temp.name) / ".kafstyler" / "gate.jsonl"
        gate.parent.mkdir(parents=True, exist_ok=True)
        gate.write_text(
            json.dumps({"at": "2026-12-30T00:00:00Z", "agent": "codex", "session": "fixture", "outcome": "pass", "detail": ""}) + "\n",
            encoding="utf-8",
        )
        records = Path(self.temp.name) / "records.json"
        records.write_text(json.dumps({"automations": [], "runs": []}), encoding="utf-8")
        cfg = self.repo / "opencode.json"
        sync_state = self.repo / "sync-state.json"
        sync_state.write_text(json.dumps({"status": "ok", "commit": "abc123def456"}), encoding="utf-8")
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
                "--sync-state", str(sync_state),
                "--agent-home", str(self.temp.name), "--delivery-records", str(records),
            ])
        self.assertEqual(rc, 2)
        text = out.getvalue()
        self.assertNotIn("TOP_SECRET_VALUE", text)
        data = json.loads(text)
        self.assertEqual(data["checks"]["opencode_config"]["status"], "warn")
        self.assertEqual(data["checks"]["opencode_log"]["counts"]["zdr_unavailable"], 1)
        self.assertEqual(data["checks"]["pi_settings"]["status"], "warn")
        self.assertEqual(len(data["checks"]["pi_settings"]["warnings"]), 2)
        self.assertEqual(data["checks"]["plugin_mirror"]["last_sha"], "abc123def456")

        out_ack = io.StringIO()
        with contextlib.redirect_stdout(out_ack):
            rc_ack = preflight.doctor_main([
                "--repo", str(self.repo),
                "--opencode-config", str(cfg),
                "--opencode-log", str(log),
                "--pi-settings", str(pi_settings),
                "--plugin-mirror", str(self.repo / "no-mirror"),
                "--sync-state", str(self.repo / "no-state.json"),
                "--agent-home", str(self.temp.name), "--delivery-records", str(records),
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

    def test_cdd_check_catches_violations_and_ignores_string_literals(self):
        repo = Path(self.temp.name) / "cdd_repo"
        repo.mkdir()
        (repo / "clean.py").write_text(
            'MARKER = "# TRUSTED: not a comment"\n'
            "def f():\n"
            "    try:\n"
            "        return 1\n"
            "    except ValueError:  # TRUSTED: explicit boundary for malformed input\n"
            "        return None\n",
            encoding="utf-8",
        )
        ok_res = preflight.run_cdd_check(repo)
        self.assertEqual(ok_res["status"], "ok")
        self.assertEqual(len(ok_res["trust_partition"]["trusted"]), 1)

        (repo / "bad.py").write_text(
            "import time\n"
            "from unittest.mock import MagicMock\n"
            "def g():\n"
            "    try:\n"
            "        time.sleep(0.01)\n"
            "    except:\n"
            "        pass\n"
            "    try:\n"
            "        return 1\n"
            "    except ValueError:\n"
            "        return False\n"
            "    try:\n"
            "        return 1\n"
            "    except ValueError:  # TRUSTED: TODO fix later\n"
            "        pass\n",
            encoding="utf-8",
        )
        bad_res = preflight.run_cdd_check(repo)
        self.assertEqual(bad_res["status"], "fail")
        joined = "\n".join(bad_res["violations"])
        self.assertIn("disallowed mock import", joined)
        self.assertIn("unannotated time.sleep", joined)
        self.assertIn("bare except:", joined)
        self.assertIn("silent except handler", joined)
        self.assertIn("unreasoned # TRUSTED: annotation", joined)

    def test_doctor_plugin_mirror_states(self):
        repo = Path(self.temp.name) / "mirror_repo"
        repo.mkdir()
        subprocess.run(["git", "-C", str(repo), "init", "-b", "main"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@example.org"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.name", "T"], check=True, capture_output=True)
        (repo / "a.txt").write_text("ok\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "."], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], check=True, capture_output=True)
        head = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()

        mirror = Path(self.temp.name) / "mirror"
        mirror.mkdir()
        sync_state = Path(self.temp.name) / "sync-state.json"
        empty = Path(self.temp.name) / "missing.json"
        records = Path(self.temp.name) / "records.json"
        records.write_text(json.dumps({"automations": [], "runs": []}), encoding="utf-8")
        gate = Path(self.temp.name) / ".kafstyler" / "gate.jsonl"
        gate.parent.mkdir(parents=True, exist_ok=True)
        gate.write_text(
            json.dumps({"at": "2026-12-30T00:00:00Z", "agent": "codex", "session": "fixture", "outcome": "pass", "detail": ""}) + "\n",
            encoding="utf-8",
        )

        # Synced OK -> exit 0
        sync_state.write_text(json.dumps({"status": "ok", "commit": head}), encoding="utf-8")
        rc_ok = preflight.doctor_main([
            "--repo", str(repo), "--plugin-mirror", str(mirror), "--sync-state", str(sync_state),
            "--opencode-config", str(empty), "--opencode-log", str(empty), "--pi-settings", str(empty),
            "--agent-home", str(self.temp.name), "--delivery-records", str(records), "--skip-runtimes",
        ])
        self.assertEqual(rc_ok, 0)

        # Drifted SHA -> exit 2
        sync_state.write_text(json.dumps({"status": "ok", "commit": "0" * 40}), encoding="utf-8")
        rc_drift = preflight.doctor_main([
            "--repo", str(repo), "--plugin-mirror", str(mirror), "--sync-state", str(sync_state),
            "--opencode-config", str(empty), "--opencode-log", str(empty), "--pi-settings", str(empty),
            "--agent-home", str(self.temp.name), "--delivery-records", str(records), "--skip-runtimes",
        ])
        self.assertEqual(rc_drift, 2)

        # sync_status error -> exit 2
        sync_state.write_text(json.dumps({"status": "error", "commit": {}}), encoding="utf-8")
        rc_err = preflight.doctor_main([
            "--repo", str(repo), "--plugin-mirror", str(mirror), "--sync-state", str(sync_state),
            "--opencode-config", str(empty), "--opencode-log", str(empty), "--pi-settings", str(empty),
            "--agent-home", str(self.temp.name), "--delivery-records", str(records), "--skip-runtimes",
        ])
        self.assertEqual(rc_err, 2)

        # Corrupt JSON -> exit 2
        sync_state.write_text("{bad-json", encoding="utf-8")
        rc_corrupt = preflight.doctor_main([
            "--repo", str(repo), "--plugin-mirror", str(mirror), "--sync-state", str(sync_state),
            "--opencode-config", str(empty), "--opencode-log", str(empty), "--pi-settings", str(empty),
            "--agent-home", str(self.temp.name), "--delivery-records", str(records), "--skip-runtimes",
        ])
        self.assertEqual(rc_corrupt, 2)

    def test_delivery_is_not_green_when_stuck_or_unmeasured(self):
        def run(number, status, error=None):
            return {"automationId": "a", "createdAt": number, "status": status, "error": error}

        records = {
            "automations": [{"id": "a", "name": "daily", "enabled": True}],
            "runs": [
                run(1, "completed"),
                run(2, "completed", "answered together, result not posted"),
                run(3, "dispatch_failed", "503 queue_full"),
                run(4, "skipped_precheck", "Precheck exited with code 1."),
                run(5, "dispatched"),
            ],
            "items": [
                {"status": "done", "closedAt": 1, "closeNote": None, "links": [{"kind": "dispatch"}]},
                {"status": "done", "closedAt": 1, "closeNote": "pushed", "links": []},
            ],
        }
        summary = preflight.summarize_delivery(records)
        self.assertEqual((summary["runs"]["attempted"], summary["runs"]["delivered"]), (3, 1))
        self.assertEqual(summary["stuck_automations"][0]["failed_in_a_row"], 2)
        self.assertEqual(summary["items"]["done_without_evidence"], 1)

        path = Path(self.temp.name) / "records.json"
        path.write_text(json.dumps(records), encoding="utf-8")
        self.assertEqual(preflight._check_delivery(path)["status"], "warn")
        missing = preflight._check_delivery(Path(self.temp.name) / "absent.json")
        self.assertEqual((missing["status"], missing["measured"]), ("warn", False))

        records["runs"].append(run(6, "completed"))
        path.write_text(json.dumps(records), encoding="utf-8")
        self.assertEqual(preflight._check_delivery(path)["status"], "ok")

    def test_done_counts_as_used_only_with_a_concrete_use_line(self):
        since = preflight.USE_REQUIRED_SINCE_MS
        def item(number, note=None, comments=(), closed=since):
            return {"number": number, "status": "done", "closedAt": closed, "closeNote": note, "comments": list(comments)}

        items = [
            item(1, "pushed\n使用先: KaihenFactory の日次ビルド"),
            item(2, "pushed", ["確認した\n使用先： 毎朝の自律改善"]),
            item(3, "使用先: 未使用"),
            item(4, "使用先:\n次の行"),
            item(5, "使用先: 不明", ["本文の途中の 使用先: x"]),
            item(6, "pushed"),
        ]
        records = {"automations": [], "runs": [], "items": items}
        counts = preflight.summarize_delivery(records)["items"]
        self.assertEqual(
            (counts["done"], counts["used"], counts["line_without_use"], counts["use_unrecorded"]), (6, 2, 3, 1)
        )
        path = Path(self.temp.name) / "records.json"
        path.write_text(json.dumps(records), encoding="utf-8")
        check = preflight._check_delivery(path)
        self.assertEqual((check["status"], check["done_without_use"]), ("warn", [3, 4, 5, 6]))

        records["items"] = items[:2] + [item(7, "old", closed=since - 1)]
        path.write_text(json.dumps(records), encoding="utf-8")
        self.assertEqual(preflight._check_delivery(path)["status"], "ok")

    def test_windows_stub_detection(self):
        self.assertTrue(preflight._is_windows_stub(r"C:\Users\u\AppData\Local\Microsoft\WindowsApps\python.exe"))
        self.assertTrue(preflight._is_windows_stub(r"C:\Windows\System32\python.exe"))
        self.assertTrue(preflight._is_windows_stub("C:/Windows/System32/python.exe"))
        self.assertFalse(preflight._is_windows_stub(r"C:\Users\u\AppData\Roaming\uv\python\python.exe"))
        self.assertFalse(preflight._is_windows_stub(None))

    def test_find_windows_python_shadow(self):
        import os

        root = Path(self.temp.name) / "winpath"
        sys32 = root / "System32"
        real_dir = root / "RealPy"
        sys32.mkdir(parents=True)
        real_dir.mkdir(parents=True)
        real_py = real_dir / "python.exe"
        real_py.write_bytes(b"MZ")

        # Negative: no extensionless python before real_py
        clean_path = os.pathsep.join([str(sys32), str(real_dir)])
        self.assertIsNone(preflight._find_windows_python_shadow(str(real_py), clean_path, is_windows=True))

        # Positive: 0-byte extensionless python before real_py is detected
        shadow = sys32 / "python"
        shadow.write_bytes(b"")
        found = preflight._find_windows_python_shadow(str(real_py), clean_path, is_windows=True)
        self.assertEqual(found, (str(shadow), 0))

        # Positive: shadow in the same directory as real_py is detected
        same_shadow = real_dir / "python"
        same_shadow.write_bytes(b"")
        self.assertEqual(
            preflight._find_windows_python_shadow(str(real_py), str(real_dir), is_windows=True),
            (str(same_shadow), 0),
        )

        # Negative: real_py directory precedes shadow directory
        safe_path = os.pathsep.join([str(real_dir), str(sys32)])
        same_shadow.unlink()
        self.assertIsNone(preflight._find_windows_python_shadow(str(real_py), safe_path, is_windows=True))

        # Negative: non-Windows mode never flags extensionless python
        self.assertIsNone(preflight._find_windows_python_shadow(str(real_py), clean_path, is_windows=False))

        # Positive: non-empty extensionless python under System32 is still flagged
        shadow.write_bytes(b"stub")
        self.assertEqual(
            preflight._find_windows_python_shadow(str(real_py), clean_path, is_windows=True),
            (str(shadow), 4),
        )


class OpsRulesTests(RepoCase):
    """Item 617: operational invariants are machine-checked, with a negative and a positive case for each."""

    def automation(self, aid, name, prompt, enabled=True):
        return {"id": aid, "name": name, "prompt": prompt, "enabled": enabled}

    def records(self, automations, items=()):
        path = Path(self.temp.name) / f"records-{len(automations)}-{len(items)}.json"
        path.write_text(json.dumps({"automations": list(automations), "runs": [], "items": list(items)}), encoding="utf-8")
        return path

    def test_live_backup_files_fail_and_clean_pass(self):
        self.assertEqual(preflight._check_ops_rules(self.repo, self.records([]))["live_backup_files"], [])
        (self.repo / "active.env.bak1").write_text("x", encoding="utf-8")
        (self.repo / "tool.staged").write_text("x", encoding="utf-8")
        (self.repo / "sync.ps1.kafstyler-bak-20261223").write_text("x", encoding="utf-8")
        result = preflight._check_ops_rules(self.repo, self.records([]))
        self.assertEqual(result["status"], "warn")
        self.assertEqual(result["live_backup_files"], ["active.env.bak1", "sync.ps1.kafstyler-bak-20261223", "tool.staged"])

    def test_production_agent_dirs_backup_files_fail_and_clean_pass(self):
        home = Path(self.temp.name) / "home"
        (home / ".pi" / "agent" / "_archive-x").mkdir(parents=True)
        self.assertEqual(preflight._check_ops_rules(self.repo, self.records([]), home)["production_backup_files"], [])
        (home / ".pi" / "agent" / "_archive-x" / "models.json.bak-1").write_text("x", encoding="utf-8")
        (home / ".gemini" / "config").mkdir(parents=True)
        (home / ".gemini" / "config" / "hooks.json.bak").write_text("x", encoding="utf-8")
        result = preflight._check_ops_rules(self.repo, self.records([]), home)
        self.assertEqual(result["status"], "warn")
        self.assertEqual(len(result["production_backup_files"]), 2)
        self.assertTrue(all(".bak" in Path(p).name for p in result["production_backup_files"]))

    def test_superseded_doc_needs_banner_at_top(self):
        doc = self.repo / "old-design.md"
        doc.write_text("---\nsuperseded_by: new-design\n---\n# Old\n\nbody\n", encoding="utf-8")
        self.git("add", "old-design.md")
        self.assertEqual(preflight._check_ops_rules(self.repo, self.records([]))["superseded_without_banner"], ["old-design.md"])
        doc.write_text("---\nsuperseded_by: new-design\n---\n# Old\n\n> Superseded by new-design.\n", encoding="utf-8")
        self.assertEqual(preflight._check_ops_rules(self.repo, self.records([]))["superseded_without_banner"], [])

    def test_duplicate_enabled_automations_and_disabled_waits(self):
        clean = self.records([self.automation("aaaaaaaa-1", "news", "do X"), self.automation("bbbbbbbb-2", "other", "do Y")])
        self.assertEqual(preflight._check_ops_rules(self.repo, clean)["status"], "ok")

        dup = self.records([
            self.automation("aaaaaaaa-1", "news", "do X"),
            self.automation("cccccccc-3", "news copy", "do   X"),
        ])
        result = preflight._check_ops_rules(self.repo, dup)
        self.assertEqual(result["status"], "warn")
        self.assertEqual(result["automation"]["duplicate_enabled"], [["aaaaaaaa-1", "cccccccc-3"]])

        waits = self.records(
            [self.automation("dddddddd-4", "retired", "old", enabled=False), self.automation("eeeeeeee-5", "live", "new")],
            items=[
                {"number": 7, "status": "planned", "wait": {"text": "dddddddd で再確認"}},
                {"number": 8, "status": "done", "wait": {"text": "dddddddd で再確認"}},
            ],
        )
        result = preflight._check_ops_rules(self.repo, waits)
        self.assertEqual(result["status"], "warn")
        self.assertEqual(result["automation"]["disabled_wait_refs"], [
            {"item": 7, "automation_prefix": "dddddddd", "automation_name": "retired"},
        ])

    def test_unmeasured_automations_are_not_green(self):
        result = preflight._check_ops_rules(self.repo, Path(self.temp.name) / "missing.json")
        self.assertFalse(result["automation"]["measured"])
        self.assertEqual(result["status"], "warn")


if __name__ == "__main__":
    unittest.main()
