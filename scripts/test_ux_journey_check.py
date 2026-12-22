import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parent / "ux_journey_check.py"


def _run(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPT), *args],
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        env=env,
        check=False,
    )


def _proven_manifest() -> dict:
    proc = _run("scaffold")
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    for stage in data["journey_stages"]:
        stage["feedback_sla"]["measured_wait_sec"] = 0.2
        stage["feedback_sla"]["source_evidence"] = {
            "file": str(SCRIPT),
            "contains": "def evaluate_manifest",
        }
        stage["proof_ref"] = {
            "kind": "command_test",
            "ref": "python -B -c pass",
            "argv": ["{python}", "-B", "-c", "pass"],
            "proven": True,
        }
        if "selection_feel" in stage:
            stage["selection_feel"]["source_evidence"] = {
                "file": str(SCRIPT),
                "contains": "def evaluate_manifest",
            }
    for chk in data["validation_checks"]:
        chk["status"] = "verified"
        chk["evidence"] = "observed in live CLI run"
    return data


def _legacy_v2_manifest() -> dict:
    data = _proven_manifest()
    data["schema"] = "kafstyler-ux-journey/v2"
    for stage in data["journey_stages"]:
        stage.pop("feedback_sla", None)
        stage.pop("selection_feel", None)
        if "failure_recovery" in stage:
            stage["failure_recovery"].pop("retry_action", None)
            stage["failure_recovery"].pop("preserves_inputs", None)
    return data


class UxJourneyCheckTests(unittest.TestCase):
    def _validate(self, payload: bytes | dict, *extra: str) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "manifest.json"
            if isinstance(payload, bytes):
                path.write_bytes(payload)
            else:
                path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            return _run("validate", str(path), *extra)

    def test_proven_and_verified_passes_exit_0(self) -> None:
        res = self._validate(_proven_manifest())
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("OK:", res.stdout)

    def test_scaffold_unproven_and_unverified_fails_exit_1(self) -> None:
        proc = _run("scaffold")
        data = json.loads(proc.stdout)
        self.assertEqual(data["schema"], "kafstyler-ux-journey/v3")
        res = self._validate(data)
        self.assertEqual(res.returncode, 1)
        self.assertIn("missing_proof_ref", res.stdout)
        self.assertIn("unmeasured_wait", res.stdout)
        self.assertIn("evidence_not_found_in_source", res.stdout)
        self.assertIn("unverified_real_use_check", res.stdout)

    def test_v3_feel_gates_fail_when_violated(self) -> None:
        data = _proven_manifest()
        # Trigger: wait exceeds SLA without intentional_pause_reason
        data["journey_stages"][0]["feedback_sla"]["measured_wait_sec"] = 5.0
        # Choose: missing inline help and default path
        data["journey_stages"][1]["selection_feel"]["inline_help_present"] = False
        data["journey_stages"][1]["selection_feel"]["default_path_ready"] = False
        # Execute: retry_action blank and inputs not preserved without reset_reason
        data["journey_stages"][3]["failure_recovery"]["retry_action"] = ""
        data["journey_stages"][3]["failure_recovery"]["preserves_inputs"] = False
        res = self._validate(data)
        self.assertEqual(res.returncode, 1)
        self.assertIn("wait_exceeds_sla", res.stdout)
        self.assertIn("hidden_long_wait", res.stdout)
        self.assertIn("missing_inline_help", res.stdout)
        self.assertIn("missing_default_path", res.stdout)
        self.assertIn("missing_retry_action", res.stdout)
        self.assertIn("inputs_not_preserved", res.stdout)

    def test_v3_exceptions_pass_with_explicit_reasons(self) -> None:
        data = _proven_manifest()
        data["journey_stages"][2]["feedback_sla"]["measured_wait_sec"] = 4.0
        data["journey_stages"][2]["feedback_sla"]["intentional_pause_reason"] = "Human payment confirmation"
        data["journey_stages"][3]["failure_recovery"]["preserves_inputs"] = False
        data["journey_stages"][3]["failure_recovery"]["reset_reason"] = "Token expired; must clear secret input"
        res = self._validate(data)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_legacy_v2_rejected_exit_1_unconditionally(self) -> None:
        v2 = _legacy_v2_manifest()
        res_default = self._validate(v2)
        self.assertEqual(res_default.returncode, 1, res_default.stdout + res_default.stderr)
        self.assertIn("feel_checks_required", res_default.stdout)
        res_strict = self._validate(v2, "--require-feel")
        self.assertEqual(res_strict.returncode, 1)
        self.assertIn("feel_checks_required", res_strict.stdout)

    def test_orphan_feature_and_missing_resume_fail_exit_1(self) -> None:
        data = _proven_manifest()
        data["features"].append({
            "id": "f_orphan",
            "name": "Orphan feature",
            "story_ids": [],
            "stage_id": "st_execute",
            "placement": "inline_primary",
        })
        for stage in data["journey_stages"]:
            if stage["actor"] == "human_boundary":
                stage.pop("resume_stage", None)
        res = self._validate(data)
        self.assertEqual(res.returncode, 1)
        self.assertIn("orphan_feature", res.stdout)
        self.assertIn("missing_resume_stage", res.stdout)

    def test_bad_utf8_bom_and_malformed_json_exit_2(self) -> None:
        bom = b"\xef\xbb\xbf" + json.dumps(_proven_manifest()).encode("utf-8")
        res_bom = self._validate(bom)
        self.assertEqual(res_bom.returncode, 2)

        res_bad = self._validate(b"{not-json")
        self.assertEqual(res_bad.returncode, 2)

    def test_non_finite_and_bool_wait_values_rejected_exit_2(self) -> None:
        raw_nan = json.dumps(_proven_manifest()).replace("0.2", "NaN", 1).encode("utf-8")
        self.assertEqual(self._validate(raw_nan).returncode, 2)

        raw_inf = json.dumps(_proven_manifest()).replace("0.2", "Infinity", 1).encode("utf-8")
        self.assertEqual(self._validate(raw_inf).returncode, 2)

        bool_data = _proven_manifest()
        bool_data["journey_stages"][0]["feedback_sla"]["measured_wait_sec"] = True
        self.assertEqual(self._validate(bool_data).returncode, 2)

    def test_placeholders_and_missing_paths_fail_exit_1(self) -> None:
        data = _proven_manifest()
        # Placeholder ack_signal, pause_reason, retry_action, reset_reason
        data["journey_stages"][0]["feedback_sla"]["ack_signal"] = "ok"
        data["journey_stages"][2]["feedback_sla"]["measured_wait_sec"] = 5.0
        data["journey_stages"][2]["feedback_sla"]["intentional_pause_reason"] = "TODO"
        data["journey_stages"][3]["failure_recovery"]["retry_action"] = "x"
        data["journey_stages"][3]["failure_recovery"]["preserves_inputs"] = False
        data["journey_stages"][3]["failure_recovery"]["reset_reason"] = "TBD"
        # Dummy proof_ref and nonexistent path-like ref
        data["journey_stages"][0]["proof_ref"] = {"kind": "command_test", "ref": "unverified", "proven": True}
        data["journey_stages"][1]["proof_ref"] = {"kind": "command_test", "ref": "nonexistent/path.py", "proven": True}
        # Dummy verified evidence
        data["validation_checks"][0]["evidence"] = "ok"
        res = self._validate(data)
        self.assertEqual(res.returncode, 1)
        self.assertIn("placeholder_ack_signal", res.stdout)
        self.assertIn("placeholder_pause_reason", res.stdout)
        self.assertIn("missing_retry_action", res.stdout)
        self.assertIn("inputs_not_preserved", res.stdout)
        self.assertIn("placeholder_proof_ref", res.stdout)
        self.assertIn("proof_verification_failed", res.stdout)
        self.assertIn("unbacked_verified_claim", res.stdout)

    def test_proof_ref_directory_and_command_string_edge_cases(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            (root / "ok_proof.py").write_text("# proof\ndef real_proof():\n    return True\n", encoding="utf-8")

            for bad_ref in ("scripts", "scripts/", "nonexistent/path.py"):
                data = _proven_manifest()
                data["journey_stages"][0]["proof_ref"] = {"kind": "command_test", "ref": bad_ref, "proven": True}
                path = root / "manifest.json"
                path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                res = _run("validate", str(path), "--root", str(root))
                self.assertEqual(res.returncode, 1, f"expected FAIL for {bad_ref}: {res.stdout}")

            # Comment-only evidence inside .py MUST be rejected
            comment_data = _proven_manifest()
            comment_data["journey_stages"][0]["feedback_sla"]["source_evidence"] = {"file": "ok_proof.py", "contains": "# proof"}
            path = root / "manifest.json"
            path.write_text(json.dumps(comment_data, ensure_ascii=False), encoding="utf-8")
            res_comment = _run("validate", str(path), "--root", str(root))
            self.assertEqual(res_comment.returncode, 1, res_comment.stdout)
            self.assertIn("evidence_not_found_in_source", res_comment.stdout)

            # Real non-comment code evidence + executed argv MUST pass
            good_data = _proven_manifest()
            for stage in good_data["journey_stages"]:
                stage["feedback_sla"]["source_evidence"] = {"file": "ok_proof.py", "contains": "def real_proof"}
                if "selection_feel" in stage:
                    stage["selection_feel"]["source_evidence"] = {"file": "ok_proof.py", "contains": "def real_proof"}
            path.write_text(json.dumps(good_data, ensure_ascii=False), encoding="utf-8")
            res_good = _run("validate", str(path), "--root", str(root))
            self.assertEqual(res_good.returncode, 0, res_good.stdout)
            self.assertIn("TRUST PARTITION:", res_good.stdout)

    def test_cp932_em_dash_does_not_crash(self) -> None:
        import os

        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "cp932"
        data = _proven_manifest()
        data["domain"] = "KaihenFactory — 実務試用ドメイン"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "manifest.json"
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            res_text = _run("validate", str(path), env=env)
            self.assertEqual(res_text.returncode, 0, res_text.stderr)
            self.assertNotIn("UnicodeEncodeError", res_text.stderr)
            res_json = _run("validate", str(path), "--json", env=env)
            self.assertEqual(res_json.returncode, 0, res_json.stderr)
            parsed = json.loads(res_json.stdout)
            self.assertEqual(parsed["status"], "PASS")
            self.assertIn("—", parsed["domain"])

    def test_null_measured_wait_returns_unmeasured_wait_exit_1(self) -> None:
        data = _proven_manifest()
        data["journey_stages"][0]["feedback_sla"]["measured_wait_sec"] = None
        res = self._validate(data)
        self.assertEqual(res.returncode, 1)
        self.assertIn("unmeasured_wait", res.stdout)
        self.assertIn("実測なし", res.stdout)

    def test_job_elapsed_wait_scope(self) -> None:
        # PASS: long elapsed time with progress_visible=True and valid source_evidence
        data = _proven_manifest()
        fs = data["journey_stages"][3]["feedback_sla"]
        fs["wait_scope"] = "job_elapsed"
        fs["measured_wait_sec"] = 6.47
        fs["max_wait_sec"] = 2.0
        fs["progress_visible"] = True
        fs["progress_signal"] = "Uploading 3/5 files..."
        fs["source_evidence"] = {"file": str(SCRIPT), "contains": "def _verify_source_evidence"}
        res_ok = self._validate(data)
        self.assertEqual(res_ok.returncode, 0, res_ok.stdout + res_ok.stderr)

        # FAIL: progress_visible=False
        data_no_prog = json.loads(json.dumps(data))
        data_no_prog["journey_stages"][3]["feedback_sla"]["progress_visible"] = False
        res_no_prog = self._validate(data_no_prog)
        self.assertEqual(res_no_prog.returncode, 1)
        self.assertIn("hidden_long_wait", res_no_prog.stdout)

        # FAIL: missing source_evidence
        data_no_ev = json.loads(json.dumps(data))
        data_no_ev["journey_stages"][3]["feedback_sla"].pop("source_evidence", None)
        res_no_ev = self._validate(data_no_ev)
        self.assertEqual(res_no_ev.returncode, 1)
        self.assertIn("self_declared_feel", res_no_ev.stdout)

        # FAIL: mismatched source_evidence
        data_bad_ev = json.loads(json.dumps(data))
        data_bad_ev["journey_stages"][3]["feedback_sla"]["source_evidence"]["contains"] = "NONEXISTENT_MARKER_XYZ"
        res_bad_ev = self._validate(data_bad_ev)
        self.assertEqual(res_bad_ev.returncode, 1)
        self.assertIn("evidence_not_found_in_source", res_bad_ev.stdout)

    def test_inline_help_source_evidence_required(self) -> None:
        # Missing source_evidence -> FAIL (self_declared_feel)
        data = _proven_manifest()
        data["journey_stages"][1]["selection_feel"].pop("source_evidence", None)
        res_missing = self._validate(data)
        self.assertEqual(res_missing.returncode, 1)
        self.assertIn("self_declared_feel", res_missing.stdout)

        # Contains not found in file -> FAIL (evidence_not_found_in_source)
        data_bad = _proven_manifest()
        data_bad["journey_stages"][1]["selection_feel"]["source_evidence"]["contains"] = "NOT_IN_THIS_FILE_987"
        res_bad = self._validate(data_bad)
        self.assertEqual(res_bad.returncode, 1)
        self.assertIn("evidence_not_found_in_source", res_bad.stdout)

        # Valid source_evidence -> PASS
        res_ok = self._validate(_proven_manifest())
        self.assertEqual(res_ok.returncode, 0, res_ok.stdout + res_ok.stderr)

    def test_self_referencing_source_evidence_rejected_exit_1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ux.json"
            for ref in ("ux.json", "./ux.json", str(path.resolve())):
                data = _proven_manifest()
                data["journey_stages"][1]["selection_feel"]["source_evidence"] = {
                    "file": ref,
                    "contains": "kafstyler-ux-journey/v3",
                }
                path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                res = _run("validate", str(path))
                self.assertEqual(res.returncode, 1, f"expected FAIL for {ref}: {res.stdout}")
                self.assertIn("self_referencing_evidence", res.stdout)

    def test_ui_ack_requires_source_evidence(self) -> None:
        data = _proven_manifest()
        data["journey_stages"][0]["feedback_sla"].pop("source_evidence", None)
        res = self._validate(data)
        self.assertEqual(res.returncode, 1)
        self.assertIn("self_declared_feel", res.stdout)
        self.assertIn("実測ログ", res.stdout)

    def test_source_evidence_outside_explicit_root_rejected_exit_1(self) -> None:
        with tempfile.TemporaryDirectory() as outer:
            outer_path = Path(outer)
            root = outer_path / "repo"
            root.mkdir()
            outside_file = outer_path / "outside.txt"
            outside_file.write_text("ack_ms=120\n", encoding="utf-8")
            inside_file = root / "bench.txt"
            inside_file.write_text("ack_ms=120\n", encoding="utf-8")

            manifest_path = root / "manifest.json"
            for bad_ref in (str(outside_file.resolve()), "../outside.txt"):
                data = _proven_manifest()
                for stage in data["journey_stages"]:
                    stage["feedback_sla"]["source_evidence"] = {"file": "bench.txt", "contains": "ack_ms=120"}
                    if "selection_feel" in stage:
                        stage["selection_feel"]["source_evidence"] = {"file": "bench.txt", "contains": "ack_ms=120"}
                data["journey_stages"][0]["feedback_sla"]["source_evidence"] = {
                    "file": bad_ref,
                    "contains": "ack_ms=120",
                }
                manifest_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                res = _run("validate", str(manifest_path), "--root", str(root))
                self.assertEqual(res.returncode, 1, f"expected FAIL for {bad_ref}: {res.stdout}")
                self.assertIn("evidence_outside_root", res.stdout)

    def test_command_test_execution_and_target_sha256(self) -> None:
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            code_file = root / "target.py"
            code_file.write_text("def ok_check():\n    return True\n", encoding="utf-8")
            sha = hashlib.sha256(code_file.read_bytes()).hexdigest()

            data = _proven_manifest()
            for stage in data["journey_stages"]:
                stage["feedback_sla"]["source_evidence"] = {"file": "target.py", "contains": "def ok_check"}
                if "selection_feel" in stage:
                    stage["selection_feel"]["source_evidence"] = {"file": "target.py", "contains": "def ok_check"}
            data["journey_stages"][0]["feedback_sla"]["source_evidence"] = {
                "file": "target.py",
                "contains": "def ok_check",
                "target_sha256": sha,
            }
            data["journey_stages"][0]["proof_ref"] = {
                "kind": "command_test",
                "ref": "run real check",
                "argv": ["{python}", "-B", "-c", "raise SystemExit(0)"],
                "proven": True,
            }
            manifest_path = root / "manifest.json"
            manifest_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            res_ok = _run("validate", str(manifest_path), "--root", str(root), "--json")
            self.assertEqual(res_ok.returncode, 0, res_ok.stdout)
            payload = json.loads(res_ok.stdout)
            self.assertEqual(len(payload["trust_partition"]["proven"]), 5)

            # Mutate file -> stale hash must fail
            code_file.write_text("def ok_check():\n    return False\n", encoding="utf-8")
            res_stale = _run("validate", str(manifest_path), "--root", str(root))
            self.assertEqual(res_stale.returncode, 1)
            self.assertIn("stale_evidence_hash", res_stale.stdout)

            # Restore file, fail command_test argv
            code_file.write_text("def ok_check():\n    return True\n", encoding="utf-8")
            data["journey_stages"][0]["proof_ref"]["argv"] = ["{python}", "-B", "-c", "raise SystemExit(1)"]
            manifest_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            res_fail = _run("validate", str(manifest_path), "--root", str(root))
            self.assertEqual(res_fail.returncode, 1)
            self.assertIn("proof_verification_failed", res_fail.stdout)

    def test_failure_recovery_wait_condition_and_next_check(self) -> None:
        # PASS: wait_condition + next_check without retry_action
        data = _proven_manifest()
        rec = data["journey_stages"][3]["failure_recovery"]
        rec.pop("retry_action", None)
        rec["wait_condition"] = "Market closed or filing disclosure pending"
        rec["next_check"] = "Next scheduled run at 09:00 JST after exchange open"
        res_ok = self._validate(data)
        self.assertEqual(res_ok.returncode, 0, res_ok.stdout + res_ok.stderr)

        # FAIL: wait_condition without next_check
        data_no_next = json.loads(json.dumps(data))
        data_no_next["journey_stages"][3]["failure_recovery"].pop("next_check", None)
        res_no_next = self._validate(data_no_next)
        self.assertEqual(res_no_next.returncode, 1)
        self.assertIn("missing_next_check", res_no_next.stdout)

        # FAIL: both missing
        data_none = json.loads(json.dumps(data))
        data_none["journey_stages"][3]["failure_recovery"].pop("wait_condition", None)
        data_none["journey_stages"][3]["failure_recovery"].pop("next_check", None)
        res_none = self._validate(data_none)
        self.assertEqual(res_none.returncode, 1)
        self.assertIn("missing_retry_action", res_none.stdout)

        # FAIL: placeholder / whitespace wait_condition
        for bad in ("TODO", "   "):
            data_bad = json.loads(json.dumps(data))
            data_bad["journey_stages"][3]["failure_recovery"]["wait_condition"] = bad
            res_bad = self._validate(data_bad)
            self.assertEqual(res_bad.returncode, 1, f"expected FAIL for {bad!r}: {res_bad.stdout}")
            self.assertIn("missing_retry_action", res_bad.stdout)
            self.assertIn("placeholder_wait_condition", res_bad.stdout)

        # FAIL: explicit retry_action="TODO" alongside valid wait_condition+next_check
        data_bad_retry = json.loads(json.dumps(data))
        data_bad_retry["journey_stages"][3]["failure_recovery"]["retry_action"] = "TODO"
        res_bad_retry = self._validate(data_bad_retry)
        self.assertEqual(res_bad_retry.returncode, 1, res_bad_retry.stdout)
        self.assertIn("placeholder_retry_action", res_bad_retry.stdout)

        # FAIL: explicit wait_condition="TODO" or next_check="TODO" alongside valid retry_action
        for field, err_code in (("wait_condition", "placeholder_wait_condition"), ("next_check", "placeholder_next_check")):
            data_mixed = _proven_manifest()
            data_mixed["journey_stages"][3]["failure_recovery"][field] = "TODO"
            res_mixed = self._validate(data_mixed)
            self.assertEqual(res_mixed.returncode, 1, f"expected FAIL for {field}=TODO: {res_mixed.stdout}")
            self.assertIn(err_code, res_mixed.stdout)

    def test_report_status_wait_scope(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_file = root / "state.json"
            state_file.write_text('{"as_of": "2026-12-23", "status": "ok"}\n', encoding="utf-8")

            data = _proven_manifest()
            for stage in data["journey_stages"]:
                stage["feedback_sla"]["source_evidence"] = {"file": "state.json", "contains": '"status": "ok"'}
                if "selection_feel" in stage:
                    stage["selection_feel"]["source_evidence"] = {"file": "state.json", "contains": '"status": "ok"'}
            fs = data["journey_stages"][0]["feedback_sla"]
            fs.pop("measured_wait_sec", None)
            fs["wait_scope"] = "report_status"
            fs["status_signal"] = "as_of=2026-12-23, fetch_status=ok (missing/failed shown explicitly)"
            fs["source_evidence"] = {"file": "state.json", "contains": '"as_of": "2026-12-23"'}

            manifest_path = root / "manifest.json"
            manifest_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            res_ok = _run("validate", str(manifest_path), "--root", str(root))
            self.assertEqual(res_ok.returncode, 0, res_ok.stdout + res_ok.stderr)

            # FAIL: missing status_signal
            data_no_sig = json.loads(json.dumps(data))
            data_no_sig["journey_stages"][0]["feedback_sla"].pop("status_signal", None)
            manifest_path.write_text(json.dumps(data_no_sig, ensure_ascii=False), encoding="utf-8")
            res_no_sig = _run("validate", str(manifest_path), "--root", str(root))
            self.assertEqual(res_no_sig.returncode, 1)
            self.assertIn("missing_status_signal", res_no_sig.stdout)

            # FAIL: placeholder status_signal
            data_todo_sig = json.loads(json.dumps(data))
            data_todo_sig["journey_stages"][0]["feedback_sla"]["status_signal"] = "TODO"
            manifest_path.write_text(json.dumps(data_todo_sig, ensure_ascii=False), encoding="utf-8")
            res_todo_sig = _run("validate", str(manifest_path), "--root", str(root))
            self.assertEqual(res_todo_sig.returncode, 1)
            self.assertIn("missing_status_signal", res_todo_sig.stdout)

            # FAIL: missing source_evidence
            data_no_ev = json.loads(json.dumps(data))
            data_no_ev["journey_stages"][0]["feedback_sla"].pop("source_evidence", None)
            manifest_path.write_text(json.dumps(data_no_ev, ensure_ascii=False), encoding="utf-8")
            res_no_ev = _run("validate", str(manifest_path), "--root", str(root))
            self.assertEqual(res_no_ev.returncode, 1)
            self.assertIn("self_declared_feel", res_no_ev.stdout)

            # FAIL: self-referencing source_evidence
            data_self = json.loads(json.dumps(data))
            data_self["journey_stages"][0]["feedback_sla"]["source_evidence"] = {
                "file": "manifest.json",
                "contains": "report_status",
            }
            manifest_path.write_text(json.dumps(data_self, ensure_ascii=False), encoding="utf-8")
            res_self = _run("validate", str(manifest_path), "--root", str(root))
            self.assertEqual(res_self.returncode, 1)
            self.assertIn("self_referencing_evidence", res_self.stdout)


if __name__ == "__main__":
    unittest.main()
