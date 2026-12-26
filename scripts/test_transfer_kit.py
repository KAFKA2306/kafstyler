from contextlib import redirect_stderr, redirect_stdout
import copy
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import transfer_kit as tk


GATE = """import sys
import time
from pathlib import Path

fixture = Path(sys.argv[1])
mode = sys.argv[2] if len(sys.argv) > 2 else "ok"
if mode == "crash":
    print("boom", file=sys.stderr)
    raise SystemExit(2)
if mode == "sleep":
    time.sleep(2)
if mode == "always-pass":
    print("PASS marker")
    raise SystemExit(0)
state = fixture / "state.txt"
text = state.read_text(encoding="utf-8") if state.is_file() else ""
if "BAD" in text:
    print("[FAIL] marker")
    raise SystemExit(1)
print("PASS marker")
raise SystemExit(0)
"""

BRIEF = """# Demo human brief

## 前提

- machine gate passed on the exact build under test.
- real device and account are ready for manual checking.

## 確認手順

### 1. Main scenario

1. Open the real menu.
2. Select the generated item.
3. Record what appears and capture evidence.

## この確認でしか確定できない失敗

- The generated item is absent or mislabeled in real use.
- Existing gestures stop working after the change.

## 結果表

| # | 項目 | 期待結果 | 実測 | 合否 | 証跡 |
|---|------|----------|------|------|------|
| 1 | main | works as specified | | | |

## 停止条件と報告

- Stop the trial when a real-use failure appears and report captured evidence.
"""


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def base_manifest(root: Path) -> dict:
    evidence = root / "evidence.txt"
    evidence.write_text("field evidence\n", encoding="utf-8")
    return {
        "schema": tk.SCHEMA,
        "kit": "demo-kit",
        "domain": "demo-domain",
        "title": "Demo transfer kit",
        "purpose": "Prevent a proven field failure with a deterministic gate and a human check.",
        "provenance": {
            "source_case": "A field run passed preview QA but failed in real use; this kit captures the proven cause.",
            "evidence": [
                {"id": "field-evidence", "path": "evidence.txt", "sha256": sha256(evidence),
                 "summary": "Observed field failure and the passing machine result."}
            ],
        },
        "machine_gate": {
            "entry": "check.py",
            "command": ["{python}", "{kit}/check.py", "{fixture}"],
            "timeout_seconds": 30,
            "exit_codes": {"pass": 0, "fail": 1, "error": 2},
            "cases": [
                {"id": "positive-basic", "kind": "positive", "fixture": "fixtures/positive",
                 "args": ["ok"], "expect_exit": 0, "expect_contains": ["PASS marker"],
                 "expect_not_contains": ["[FAIL]"]},
                {"id": "negative-basic", "kind": "negative", "fixture": "fixtures/negative",
                 "args": ["ok"], "expect_exit": 1, "expect_contains": ["[FAIL] marker"]},
            ],
        },
        "human_gate": {
            "brief": "human-check.md",
            "sections": {
                "prerequisites": "前提",
                "procedure": "確認手順",
                "unprovable": "この確認でしか確定できない失敗",
                "result_record": "結果表",
                "stop_conditions": "停止条件と報告",
            },
        },
        "workflow_changes": [
            {"action": "change", "step": "pre-upload check",
             "change": "require machine gate pass before human check",
             "reason": "generated files alone did not prove runtime meaning"},
            {"action": "retire", "step": "preview screenshot as final proof",
             "reason": "preview passed while the final build was broken"},
        ],
    }


def make_kit(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "check.py").write_text(GATE, encoding="utf-8", newline="\n")
    for name, state in (("positive", "GOOD"), ("negative", "BAD")):
        folder = root / "fixtures" / name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "state.txt").write_text(state, encoding="utf-8", newline="\n")
    (root / "human-check.md").write_text(BRIEF, encoding="utf-8", newline="\n")
    manifest = root / tk.MANIFEST_NAME
    manifest.write_text(json.dumps(base_manifest(root), ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return manifest


def run_cli(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = tk.main(list(argv))
        except SystemExit as exc:
            code = int(exc.code)
    return code, out.getvalue(), err.getvalue()


class TransferKitTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "kit"
        self.manifest_path = make_kit(self.root)
        self.manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))

    def write_manifest(self, manifest: dict) -> None:
        self.manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")

    def contract_errors(self, mutate=None) -> list[str]:
        manifest = copy.deepcopy(self.manifest)
        if mutate is not None:
            mutate(manifest)
        return tk.validate_contract(manifest, self.root)


class ValidContractTests(TransferKitTestCase):
    def test_valid_contract_passes_static_validation(self):
        report = tk.validate_kit(self.manifest_path, self.root, execute=False)
        self.assertEqual(report["status"], "pass")
        self.assertEqual(report["errors"], [])
        self.assertFalse(report["executed"])
        self.assertEqual(report["summary"], {"positive": 1, "negative": 1, "evidence": 1, "workflow_changes": 2})

    def test_execute_mode_runs_positive_and_negative_cases(self):
        report = tk.validate_kit(self.manifest_path, self.root, execute=True)
        self.assertEqual(report["status"], "pass")
        self.assertEqual(len(report["cases"]), 2)
        self.assertEqual([case["actual_exit"] for case in report["cases"]], [0, 1])
        self.assertTrue(all(case["passed"] for case in report["cases"]))

    def test_english_human_section_headings_are_supported(self):
        brief = self.root / "human-check.md"
        text = brief.read_text(encoding="utf-8")
        for old, new in (
            ("前提", "Prerequisites"), ("確認手順", "Procedure"),
            ("この確認でしか確定できない失敗", "Limits"), ("結果表", "Results"),
            ("停止条件と報告", "Stop and report"),
        ):
            text = text.replace(old, new)
        brief.write_text(text, encoding="utf-8")
        manifest = copy.deepcopy(self.manifest)
        manifest["human_gate"]["sections"] = {
            "prerequisites": "Prerequisites", "procedure": "Procedure", "unprovable": "Limits",
            "result_record": "Results", "stop_conditions": "Stop and report",
        }
        self.assertEqual(tk.validate_contract(manifest, self.root), [])

    def test_validate_execute_is_read_only_for_kit_files(self):
        before = {
            str(path.relative_to(self.root)): sha256(path)
            for path in sorted(self.root.rglob("*")) if path.is_file()
        }
        report = tk.validate_kit(self.manifest_path, self.root, execute=True)
        self.assertEqual(report["status"], "pass")
        after = {
            str(path.relative_to(self.root)): sha256(path)
            for path in sorted(self.root.rglob("*")) if path.is_file()
        }
        self.assertEqual(before, after)


class ContractNegativeTests(TransferKitTestCase):
    def test_wrong_schema_is_rejected(self):
        errors = self.contract_errors(lambda m: m.__setitem__("schema", "other/v9"))
        self.assertTrue(any("schema: expected" in error for error in errors))

    def test_unknown_field_typo_is_rejected(self):
        errors = self.contract_errors(lambda m: m["machine_gate"].__setitem__("exit_code", {"pass": 0}))
        self.assertTrue(any("machine_gate.exit_code: unknown field" in error for error in errors))

    def test_missing_provenance_is_rejected(self):
        errors = self.contract_errors(lambda m: m.pop("provenance"))
        self.assertTrue(any("provenance" in error for error in errors))

    def test_empty_evidence_list_is_rejected(self):
        errors = self.contract_errors(lambda m: m["provenance"].__setitem__("evidence", []))
        self.assertTrue(any("provenance.evidence: must be a non-empty list" in error for error in errors))

    def test_evidence_hash_mismatch_is_rejected(self):
        errors = self.contract_errors(lambda m: m["provenance"]["evidence"][0].__setitem__("sha256", "0" * 64))
        self.assertTrue(any("does not match evidence file" in error for error in errors))

    def test_evidence_path_outside_kit_is_rejected(self):
        errors = self.contract_errors(lambda m: m["provenance"]["evidence"][0].__setitem__("path", "../outside.txt"))
        self.assertTrue(any("escapes the kit root" in error for error in errors))

    def test_hand_wavy_placeholder_text_is_rejected(self):
        errors = self.contract_errors(lambda m: m.__setitem__("purpose", "TODO: describe what this kit prevents"))
        self.assertTrue(any("purpose" in error and "placeholder" in error for error in errors))

    def test_no_negative_cases_is_rejected(self):
        errors = self.contract_errors(lambda m: m["machine_gate"].__setitem__(
            "cases", [case for case in m["machine_gate"]["cases"] if case["kind"] == "positive"]))
        self.assertTrue(any("at least one negative case" in error for error in errors))

    def test_no_positive_cases_is_rejected(self):
        errors = self.contract_errors(lambda m: m["machine_gate"].__setitem__(
            "cases", [case for case in m["machine_gate"]["cases"] if case["kind"] == "negative"]))
        self.assertTrue(any("at least one positive case" in error for error in errors))

    def test_positive_case_expecting_fail_exit_is_contradictory(self):
        errors = self.contract_errors(lambda m: m["machine_gate"]["cases"][0].__setitem__("expect_exit", 1))
        self.assertTrue(any("positive case must expect pass exit 0" in error for error in errors))

    def test_negative_case_expecting_pass_exit_is_contradictory(self):
        errors = self.contract_errors(lambda m: m["machine_gate"]["cases"][1].__setitem__("expect_exit", 0))
        self.assertTrue(any("negative case must expect fail exit 1" in error for error in errors))

    def test_duplicate_case_id_is_rejected(self):
        errors = self.contract_errors(lambda m: m["machine_gate"]["cases"][1].__setitem__("id", "positive-basic"))
        self.assertTrue(any("duplicate case id" in error for error in errors))

    def test_duplicate_trial_id_is_rejected_even_when_case_ids_differ(self):
        def mutate(manifest):
            cases = manifest["machine_gate"]["cases"]
            cases[0]["trial_id"] = "item137-cold-run"
            cases[1]["trial_id"] = "item137-cold-run"
        errors = self.contract_errors(mutate)
        self.assertTrue(any("duplicate trial id: item137-cold-run" in error for error in errors))

    def test_distinct_trial_ids_are_accepted(self):
        def mutate(manifest):
            cases = manifest["machine_gate"]["cases"]
            cases[0]["trial_id"] = "item137-cold-run"
            cases[1]["trial_id"] = "item137-warm-run"
        self.assertEqual(self.contract_errors(mutate), [])

    def test_cli_rejects_reimported_trial_with_different_case_id(self):
        manifest = copy.deepcopy(self.manifest)
        manifest["machine_gate"]["cases"][0]["trial_id"] = "item525-request-001"
        manifest["machine_gate"]["cases"][1]["trial_id"] = "item525-request-001"
        self.write_manifest(manifest)
        code, out, _ = run_cli("validate", str(self.root), "--json")
        self.assertEqual(code, 1)
        self.assertIn("duplicate trial id: item525-request-001", out)

    def test_missing_fixture_is_rejected(self):
        errors = self.contract_errors(lambda m: m["machine_gate"]["cases"][0].__setitem__("fixture", "fixtures/absent"))
        self.assertTrue(any("referenced path does not exist" in error for error in errors))

    def test_absolute_fixture_path_is_rejected(self):
        errors = self.contract_errors(lambda m: m["machine_gate"]["cases"][0].__setitem__("fixture", str(self.root / "fixtures" / "positive")))
        self.assertTrue(any("must be relative to the kit root" in error for error in errors))

    def test_nonzero_pass_exit_code_is_rejected(self):
        def mutate(m):
            m["machine_gate"]["exit_codes"] = {"pass": 3, "fail": 1, "error": 2}
        errors = self.contract_errors(mutate)
        self.assertTrue(any("exit_codes.pass: must be 0" in error for error in errors))

    def test_duplicate_exit_codes_are_rejected(self):
        errors = self.contract_errors(lambda m: m["machine_gate"]["exit_codes"].__setitem__("error", 1))
        self.assertTrue(any("must be distinct" in error for error in errors))

    def test_empty_expected_behavior_is_rejected(self):
        errors = self.contract_errors(lambda m: m["machine_gate"]["cases"][0].__setitem__("expect_contains", []))
        self.assertTrue(any("must contain at least one item" in error for error in errors))

    def test_unknown_placeholder_is_rejected(self):
        errors = self.contract_errors(lambda m: m["machine_gate"]["cases"][0].__setitem__("args", ["{env}"]))
        self.assertTrue(any("unknown placeholder '{env}'" in error for error in errors))

    def test_command_must_reference_declared_entry(self):
        errors = self.contract_errors(lambda m: m["machine_gate"].__setitem__(
            "command", ["{python}", "{kit}/other.py", "{fixture}"]))
        self.assertTrue(any("must contain '{kit}/check.py'" in error for error in errors))

    def test_missing_brief_file_is_rejected(self):
        errors = self.contract_errors(lambda m: m["human_gate"].__setitem__("brief", "missing.md"))
        self.assertTrue(any("referenced file does not exist" in error for error in errors))

    def test_missing_human_section_heading_is_rejected(self):
        brief = self.root / "human-check.md"
        brief.write_text(brief.read_text(encoding="utf-8").replace("## 結果表", "## Other"), encoding="utf-8")
        errors = self.contract_errors()
        self.assertTrue(any("heading '結果表' not found" in error for error in errors))

    def test_human_brief_placeholder_marker_is_rejected(self):
        brief = self.root / "human-check.md"
        brief.write_text(brief.read_text(encoding="utf-8").replace("works as specified", "TODO: fill"), encoding="utf-8")
        errors = self.contract_errors()
        self.assertTrue(any("unfinished placeholder marker" in error for error in errors))

    def test_human_brief_needs_enough_procedure_items(self):
        brief = self.root / "human-check.md"
        text = brief.read_text(encoding="utf-8")
        text = text.replace("1. Open the real menu.\n2. Select the generated item.\n3. Record what appears and capture evidence.\n", "1. Only one step.\n")
        brief.write_text(text, encoding="utf-8")
        errors = self.contract_errors()
        self.assertTrue(any("human_gate.sections.procedure" in error and "at least 3" in error for error in errors))

    def test_human_brief_result_section_needs_table(self):
        brief = self.root / "human-check.md"
        text = brief.read_text(encoding="utf-8")
        start = text.index("## 結果表")
        end = text.index("## 停止条件と報告")
        brief.write_text(text[:start] + "## 結果表\n\n- just a bullet\n\n" + text[end:], encoding="utf-8")
        errors = self.contract_errors()
        self.assertTrue(any("must contain a Markdown result table" in error for error in errors))

    def test_empty_workflow_changes_is_rejected(self):
        errors = self.contract_errors(lambda m: m.__setitem__("workflow_changes", []))
        self.assertTrue(any("workflow_changes: must be a non-empty list" in error for error in errors))

    def test_change_without_change_text_is_rejected(self):
        errors = self.contract_errors(lambda m: m["workflow_changes"][0].pop("change"))
        self.assertTrue(any("workflow_changes[0].change" in error for error in errors))

    def test_retire_with_change_text_is_rejected(self):
        errors = self.contract_errors(lambda m: m["workflow_changes"][1].__setitem__("change", "replace with something"))
        self.assertTrue(any("must be omitted when action is 'retire'" in error for error in errors))

    def test_invalid_workflow_action_is_rejected(self):
        errors = self.contract_errors(lambda m: m["workflow_changes"][0].__setitem__("action", "keep"))
        self.assertTrue(any("expected 'change' or 'retire'" in error for error in errors))


class ExecuteNegativeTests(TransferKitTestCase):
    def test_negative_fixture_passing_wrongly_is_caught(self):
        manifest = copy.deepcopy(self.manifest)
        manifest["machine_gate"]["cases"][1]["args"] = ["always-pass"]
        self.write_manifest(manifest)
        report = tk.validate_kit(self.manifest_path, self.root, execute=True)
        self.assertEqual(report["status"], "fail")
        self.assertEqual(report["cases"][1]["actual_exit"], 0)
        self.assertTrue(any("case negative-basic: exit 0 != expected 1" in error for error in report["errors"]))

    def test_missing_expected_output_is_caught(self):
        manifest = copy.deepcopy(self.manifest)
        manifest["machine_gate"]["cases"][0]["expect_contains"] = ["NEVER PRINTED"]
        self.write_manifest(manifest)
        report = tk.validate_kit(self.manifest_path, self.root, execute=True)
        self.assertEqual(report["status"], "fail")
        self.assertTrue(any("missing output" in error and "NEVER PRINTED" in error for error in report["errors"]))

    def test_forbidden_output_in_positive_case_is_caught(self):
        manifest = copy.deepcopy(self.manifest)
        manifest["machine_gate"]["cases"][0]["expect_not_contains"] = ["PASS marker"]
        self.write_manifest(manifest)
        report = tk.validate_kit(self.manifest_path, self.root, execute=True)
        self.assertEqual(report["status"], "fail")
        self.assertTrue(any("forbidden output present" in error for error in report["errors"]))

    def test_intended_error_exit_is_not_silently_accepted_as_positive(self):
        manifest = copy.deepcopy(self.manifest)
        manifest["machine_gate"]["cases"][0]["args"] = ["crash"]
        self.write_manifest(manifest)
        report = tk.validate_kit(self.manifest_path, self.root, execute=True)
        self.assertEqual(report["status"], "fail")
        self.assertEqual(report["cases"][0]["actual_exit"], 2)
        self.assertTrue(any("exit 2 != expected 0" in error for error in report["errors"]))

    def test_timeout_is_a_gate_failure(self):
        manifest = copy.deepcopy(self.manifest)
        manifest["machine_gate"]["cases"][0]["args"] = ["sleep"]
        manifest["machine_gate"]["timeout_seconds"] = 1
        self.write_manifest(manifest)
        report = tk.validate_kit(self.manifest_path, self.root, execute=True)
        self.assertEqual(report["status"], "fail")
        self.assertTrue(any("timed out after 1 seconds" in error for error in report["errors"]))

    def test_static_validation_does_not_run_gate(self):
        (self.root / "check.py").write_text("raise SystemExit(1)\n", encoding="utf-8")
        static = tk.validate_kit(self.manifest_path, self.root, execute=False)
        executed = tk.validate_kit(self.manifest_path, self.root, execute=True)
        self.assertEqual(static["status"], "pass")
        self.assertEqual(executed["status"], "fail")


class CliAndScaffoldTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)

    def test_validate_cli_exit_codes_and_json(self):
        root = self.base / "kit"
        manifest = make_kit(root)
        code, out, _ = run_cli("validate", str(root))
        self.assertEqual(code, 0)
        self.assertIn("RESULT: PASS contract + 2/2 gate cases", out)
        self.assertIn("TRUST PARTITION:", out)
        code, out, _ = run_cli("validate", str(root), "--execute")
        self.assertEqual(code, 0)
        self.assertIn("RESULT: PASS contract + 2/2 gate cases", out)
        code, out, _ = run_cli("validate", str(root), "--execute", "--json")
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["status"], "pass")
        self.assertTrue(payload["executed"])
        self.assertEqual(len(payload["cases"]), 2)
        self.assertTrue(manifest.is_file())

    def test_validate_external_manifest_with_root_override(self):
        root = self.base / "readonly-kit"
        make_kit(root)
        manifest = root / tk.MANIFEST_NAME
        external = self.base / "temp-manifest.json"
        external.write_text(manifest.read_text(encoding="utf-8"), encoding="utf-8")
        manifest.unlink()
        code, out, _ = run_cli("validate", "--manifest", str(external), "--root", str(root), "--execute")
        self.assertEqual(code, 0)
        self.assertIn("RESULT: PASS contract + 2/2 gate cases", out)
        self.assertFalse((root / tk.MANIFEST_NAME).exists())

    def test_missing_manifest_in_kit_dir_is_protocol_failure(self):
        root = self.base / "empty-kit"
        root.mkdir()
        code, _, _ = run_cli("validate", str(root))
        self.assertEqual(code, 1)

    def test_invalid_json_is_protocol_failure(self):
        root = self.base / "bad-json"
        root.mkdir()
        (root / tk.MANIFEST_NAME).write_text("{broken", encoding="utf-8")
        code, out, _ = run_cli("validate", str(root))
        self.assertEqual(code, 1)
        self.assertIn("invalid JSON", out)

    def test_invalid_utf8_manifest_is_protocol_failure(self):
        root = self.base / "bad-utf8"
        root.mkdir()
        (root / tk.MANIFEST_NAME).write_bytes(b"\xff\xfe{}")
        code, out, _ = run_cli("validate", str(root))
        self.assertEqual(code, 1)
        self.assertIn("not valid UTF-8", out)

    def test_usage_errors_return_two(self):
        code, _, err = run_cli("validate", str(self.base / "missing-dir"))
        self.assertEqual(code, 2)
        self.assertIn("does not exist", err)
        code, _, _ = run_cli("validate")
        self.assertEqual(code, 2)
        code, _, err = run_cli("validate", "--manifest", str(self.base / "missing.json"))
        self.assertEqual(code, 2)
        self.assertIn("manifest does not exist", err)

    def test_scaffold_creates_starter_that_fails_until_completed(self):
        target = self.base / "starter"
        code, out, _ = run_cli(
            "scaffold", str(target), "--kit", "demo-kit", "--domain", "demo-domain",
            "--title", "Demo transfer kit",
        )
        self.assertEqual(code, 0)
        self.assertIn("Created transfer-kit starter", out)
        for name in ("transfer-kit.json", "check.py", "human-check.md", "fixtures/positive", "fixtures/negative"):
            self.assertTrue((target / name).exists(), name)
        code, out, _ = run_cli("validate", str(target))
        self.assertEqual(code, 1)
        self.assertIn("TODO", (target / "transfer-kit.json").read_text(encoding="utf-8"))
        self.assertIn("placeholder", out)
        for structural_error in ("does not exist", "unknown field", "missing required field", "must contain '{kit}/check.py'"):
            self.assertNotIn(structural_error, out)

    def test_scaffold_rejects_nonempty_target_and_bad_slug(self):
        target = self.base / "occupied"
        target.mkdir()
        (target / "existing.txt").write_text("x", encoding="utf-8")
        code, _, err = run_cli(
            "scaffold", str(target), "--kit", "demo-kit", "--domain", "demo-domain",
            "--title", "Demo transfer kit",
        )
        self.assertEqual(code, 2)
        self.assertIn("not an empty directory", err)
        code, _, err = run_cli(
            "scaffold", str(self.base / "bad"), "--kit", "Bad Slug", "--domain", "demo-domain",
            "--title", "Demo transfer kit",
        )
        self.assertEqual(code, 2)
        self.assertIn("must match", err)


class ErrorCaseTests(TransferKitTestCase):
    def add_error_case(self, manifest: dict, **overrides) -> dict:
        case = {
            "id": "error-crash", "kind": "error", "fixture": "fixtures/negative",
            "args": ["crash"], "expect_exit": 2, "expect_contains": ["boom"],
            "expect_not_contains": ["PASS marker"],
        }
        case.update(overrides)
        manifest["machine_gate"]["cases"].append(case)
        return case

    def test_valid_error_case_passes_contract_and_execution(self):
        manifest = copy.deepcopy(self.manifest)
        self.add_error_case(manifest)
        self.write_manifest(manifest)
        static = tk.validate_kit(self.manifest_path, self.root, execute=False)
        self.assertEqual(static["status"], "pass")
        self.assertEqual(static["summary"]["error"], 1)
        self.assertEqual(static["summary"]["positive"], 1)
        self.assertEqual(static["summary"]["negative"], 1)
        executed = tk.validate_kit(self.manifest_path, self.root, execute=True)
        self.assertEqual(executed["status"], "pass")
        self.assertEqual(len(executed["cases"]), 3)
        self.assertEqual(executed["cases"][2]["kind"], "error")
        self.assertEqual(executed["cases"][2]["actual_exit"], 2)
        self.assertTrue(executed["cases"][2]["passed"])
        code, out, _ = run_cli("validate", str(self.root), "--execute")
        self.assertEqual(code, 0)
        self.assertIn("1 positive, 1 negative, 1 error cases", out)
        self.assertIn("PASS case error-crash (error, exit=2)", out)
        self.assertIn("RESULT: PASS contract + 3/3 gate cases", out)

    def test_error_case_failing_with_fail_exit_is_caught(self):
        manifest = copy.deepcopy(self.manifest)
        self.add_error_case(
            manifest, fixture="fixtures/negative", args=["ok"], expect_contains=["[FAIL] marker"],
        )
        self.write_manifest(manifest)
        report = tk.validate_kit(self.manifest_path, self.root, execute=True)
        self.assertEqual(report["status"], "fail")
        self.assertEqual(report["cases"][2]["actual_exit"], 1)
        self.assertTrue(any("case error-crash: exit 1 != expected 2" in error for error in report["errors"]))

    def test_error_case_returning_pass_exit_is_caught(self):
        manifest = copy.deepcopy(self.manifest)
        self.add_error_case(
            manifest, fixture="fixtures/positive", args=["ok"], expect_contains=["PASS marker"],
            expect_not_contains=[],
        )
        self.write_manifest(manifest)
        report = tk.validate_kit(self.manifest_path, self.root, execute=True)
        self.assertEqual(report["status"], "fail")
        self.assertEqual(report["cases"][2]["actual_exit"], 0)
        self.assertTrue(any("case error-crash: exit 0 != expected 2" in error for error in report["errors"]))

    def test_error_case_is_not_executed_in_static_validation(self):
        manifest = copy.deepcopy(self.manifest)
        self.add_error_case(
            manifest, fixture="fixtures/positive", args=["always-pass"], expect_contains=["PASS marker"],
            expect_not_contains=[],
        )
        self.write_manifest(manifest)
        static = tk.validate_kit(self.manifest_path, self.root, execute=False)
        self.assertEqual(static["status"], "pass")
        self.assertFalse(static["executed"])
        self.assertEqual(static["cases"], [])
        executed = tk.validate_kit(self.manifest_path, self.root, execute=True)
        self.assertEqual(executed["status"], "fail")
        self.assertEqual(executed["cases"][2]["actual_exit"], 0)

    def test_error_case_missing_expected_output_is_caught(self):
        manifest = copy.deepcopy(self.manifest)
        self.add_error_case(manifest, expect_contains=["boom", "NEVER PRINTED"])
        self.write_manifest(manifest)
        report = tk.validate_kit(self.manifest_path, self.root, execute=True)
        self.assertEqual(report["status"], "fail")
        self.assertTrue(any("missing output" in error and "NEVER PRINTED" in error for error in report["errors"]))

    def test_error_case_forbidden_output_is_caught(self):
        manifest = copy.deepcopy(self.manifest)
        self.add_error_case(manifest, expect_not_contains=["boom"])
        self.write_manifest(manifest)
        report = tk.validate_kit(self.manifest_path, self.root, execute=True)
        self.assertEqual(report["status"], "fail")
        self.assertTrue(any("forbidden output present" in error and "boom" in error for error in report["errors"]))

    def test_invalid_kind_value_is_rejected(self):
        manifest = copy.deepcopy(self.manifest)
        self.add_error_case(manifest, kind="warning")
        errors = tk.validate_contract(manifest, self.root)
        self.assertTrue(any("expected 'positive', 'negative', or 'error'" in error for error in errors))

    def test_unknown_field_on_error_case_is_rejected(self):
        manifest = copy.deepcopy(self.manifest)
        self.add_error_case(manifest, expect="error")
        errors = tk.validate_contract(manifest, self.root)
        self.assertTrue(any("machine_gate.cases[2].expect: unknown field" in error for error in errors))

    def test_error_case_expecting_pass_exit_is_contradictory(self):
        manifest = copy.deepcopy(self.manifest)
        self.add_error_case(manifest, expect_exit=0)
        errors = tk.validate_contract(manifest, self.root)
        self.assertTrue(any("error case must expect error exit 2" in error for error in errors))

    def test_error_case_expecting_fail_exit_is_contradictory(self):
        manifest = copy.deepcopy(self.manifest)
        self.add_error_case(manifest, expect_exit=1)
        errors = tk.validate_contract(manifest, self.root)
        self.assertTrue(any("error case must expect error exit 2" in error for error in errors))

    def test_error_case_uses_configured_error_exit_code(self):
        manifest = copy.deepcopy(self.manifest)
        manifest["machine_gate"]["exit_codes"]["error"] = 3
        self.add_error_case(manifest, expect_exit=2)
        errors = tk.validate_contract(manifest, self.root)
        self.assertTrue(any("error case must expect error exit 3" in error for error in errors))
        manifest["machine_gate"]["cases"][2]["expect_exit"] = 3
        self.assertEqual(tk.validate_contract(manifest, self.root), [])

    def test_error_case_requires_error_exit_code_definition(self):
        manifest = copy.deepcopy(self.manifest)
        del manifest["machine_gate"]["exit_codes"]["error"]
        self.add_error_case(manifest)
        errors = tk.validate_contract(manifest, self.root)
        self.assertTrue(any("machine_gate.exit_codes.error: missing required field" in error for error in errors))

    def test_missing_exit_codes_is_rejected_without_crash(self):
        manifest = copy.deepcopy(self.manifest)
        manifest["machine_gate"].pop("exit_codes")
        self.add_error_case(manifest)
        errors = tk.validate_contract(manifest, self.root)
        self.assertTrue(any("machine_gate.exit_codes: expected object" in error for error in errors))

    def test_duplicate_case_id_with_error_case_is_rejected(self):
        manifest = copy.deepcopy(self.manifest)
        self.add_error_case(manifest, id="positive-basic")
        errors = tk.validate_contract(manifest, self.root)
        self.assertTrue(any("duplicate case id" in error for error in errors))


class ErrorScaffoldTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)

    def test_scaffold_includes_error_case_template(self):
        target = self.base / "starter"
        code, _, err = run_cli(
            "scaffold", str(target), "--kit", "demo-kit", "--domain", "demo-domain",
            "--title", "Demo transfer kit",
        )
        self.assertEqual(code, 0, err)
        self.assertTrue((target / "fixtures" / "error").is_dir())
        manifest = json.loads((target / "transfer-kit.json").read_text(encoding="utf-8"))
        error_cases = [case for case in manifest["machine_gate"]["cases"] if case["kind"] == "error"]
        self.assertEqual(len(error_cases), 1)
        self.assertEqual(error_cases[0]["id"], "error-basic")
        self.assertEqual(error_cases[0]["expect_exit"], 2)
        code, out, _ = run_cli("validate", str(target))
        self.assertEqual(code, 1)
        for structural_error in ("does not exist", "unknown field", "missing required field"):
            self.assertNotIn(structural_error, out)


class TrustPartitionAndAntiVacuityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)

    def test_rule_id_paired_pass_vs_unpaired_fail(self):
        root = self.base / "paired"
        make_kit(root)
        manifest_path = root / tk.MANIFEST_NAME
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["machine_gate"]["cases"][0]["rule_id"] = "core-rule"
        manifest["machine_gate"]["cases"][1]["rule_id"] = "core-rule"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        report = tk.validate_kit(manifest_path, root)
        self.assertEqual(report["status"], "pass")
        self.assertEqual(len(report["trust_partition"]["proven"]), 2)
        self.assertEqual(len(report["trust_partition"]["tested"]), 0)

        manifest["machine_gate"]["cases"][0]["rule_id"] = "other-rule"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        bad_report = tk.validate_kit(manifest_path, root)
        self.assertEqual(bad_report["status"], "fail")
        self.assertTrue(any("without a paired positive case" in e for e in bad_report["errors"]))

    def test_falsify_probes_pass_and_fail(self):
        root = self.base / "probe"
        make_kit(root)
        manifest_path = root / tk.MANIFEST_NAME
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["machine_gate"]["falsify_probes"] = [
            {"id": "broken-fails", "command": ["{python}", "-B", "-c", "raise SystemExit(1)"], "fixture": "fixtures/negative"}
        ]
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        report = tk.validate_kit(manifest_path, root)
        self.assertEqual(report["status"], "pass")
        self.assertIn("falsify:broken-fails", report["trust_partition"]["proven"])

        manifest["machine_gate"]["falsify_probes"] = [
            {"id": "broken-passes", "command": ["{python}", "-B", "-c", "raise SystemExit(0)"], "fixture": "fixtures/negative"}
        ]
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        bad_report = tk.validate_kit(manifest_path, root)
        self.assertEqual(bad_report["status"], "fail")
        self.assertTrue(any("falsify_probe broken-passes" in e for e in bad_report["errors"]))

    def test_target_hashes_fresh_vs_stale(self):
        root = self.base / "hashes"
        make_kit(root)
        target = root / "artifact.txt"
        target.write_text("fresh", encoding="utf-8")
        manifest_path = root / tk.MANIFEST_NAME
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["provenance"]["target_hashes"] = [
            {"path": "artifact.txt", "sha256": hashlib.sha256(b"fresh").hexdigest()}
        ]
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        self.assertEqual(tk.validate_kit(manifest_path, root)["status"], "pass")

        target.write_text("mutated", encoding="utf-8")
        stale_report = tk.validate_kit(manifest_path, root)
        self.assertEqual(stale_report["status"], "fail")
        self.assertTrue(any("stale artifact hash" in e for e in stale_report["errors"]))

    def test_unreasoned_human_gate_rejected(self):
        root = self.base / "hg"
        make_kit(root)
        manifest_path = root / tk.MANIFEST_NAME
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["human_gate"]["reason"] = "assume it is fine"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        report = tk.validate_kit(manifest_path, root)
        self.assertEqual(report["status"], "fail")
        self.assertTrue(any("human_gate.reason" in e for e in report["errors"]))


if __name__ == "__main__":
    unittest.main()
