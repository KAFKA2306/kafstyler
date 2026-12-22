import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parent / "ux_journey_check.py"


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPT), *args],
        text=True,
        capture_output=True,
        check=False,
    )


def _proven_manifest() -> dict:
    proc = _run("scaffold")
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    for stage in data["journey_stages"]:
        stage["feedback_sla"]["measured_wait_sec"] = 0.2
        stage["proof_ref"] = {"kind": "command_test", "ref": "unittest", "proven": True}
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
        self.assertIn("missing_measured_wait", res.stdout)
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

    def test_legacy_v2_warns_and_require_feel_fails(self) -> None:
        v2 = _legacy_v2_manifest()
        res_ok = self._validate(v2)
        self.assertEqual(res_ok.returncode, 0, res_ok.stdout + res_ok.stderr)
        self.assertIn("not_verified (legacy v2)", res_ok.stdout)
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
        data["journey_stages"][0]["proof_ref"]["ref"] = "unverified"
        data["journey_stages"][1]["proof_ref"]["ref"] = "nonexistent/path.py"
        # Dummy verified evidence
        data["validation_checks"][0]["evidence"] = "ok"
        res = self._validate(data)
        self.assertEqual(res.returncode, 1)
        self.assertIn("placeholder_ack_signal", res.stdout)
        self.assertIn("placeholder_pause_reason", res.stdout)
        self.assertIn("missing_retry_action", res.stdout)
        self.assertIn("inputs_not_preserved", res.stdout)
        self.assertIn("placeholder_proof_ref", res.stdout)
        self.assertIn("missing_proof_file", res.stdout)
        self.assertIn("unbacked_verified_claim", res.stdout)

    def test_proof_ref_directory_and_command_string_edge_cases(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            (root / "ok_proof.py").write_text("# proof\n", encoding="utf-8")

            for bad_ref in ("scripts", "scripts/", "nonexistent/path.py"):
                data = _proven_manifest()
                data["journey_stages"][0]["proof_ref"]["ref"] = bad_ref
                path = root / "manifest.json"
                path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                res = _run("validate", str(path), "--root", str(root))
                self.assertEqual(res.returncode, 1, f"expected FAIL for {bad_ref}: {res.stdout}")

            for good_ref in ("uv run pytest tests/", "ok_proof.py"):
                data = _proven_manifest()
                data["journey_stages"][0]["proof_ref"]["ref"] = good_ref
                path = root / "manifest.json"
                path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                res = _run("validate", str(path), "--root", str(root))
                self.assertEqual(res.returncode, 0, f"expected PASS for {good_ref}: {res.stdout}")


if __name__ == "__main__":
    unittest.main()
