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
        stage["proof_ref"] = {"kind": "command_test", "ref": "unittest", "proven": True}
    for chk in data["validation_checks"]:
        chk["status"] = "verified"
        chk["evidence"] = "observed in live CLI run"
    return data


class UxJourneyCheckTests(unittest.TestCase):
    def _validate(self, payload: bytes | dict) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "manifest.json"
            if isinstance(payload, bytes):
                path.write_bytes(payload)
            else:
                path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            return _run("validate", str(path))

    def test_proven_and_verified_passes_exit_0(self) -> None:
        res = self._validate(_proven_manifest())
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("OK:", res.stdout)

    def test_scaffold_unproven_and_unverified_fails_exit_1(self) -> None:
        proc = _run("scaffold")
        data = json.loads(proc.stdout)
        res = self._validate(data)
        self.assertEqual(res.returncode, 1)
        self.assertIn("missing_proof_ref", res.stdout)
        self.assertIn("unverified_real_use_check", res.stdout)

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


if __name__ == "__main__":
    unittest.main()
