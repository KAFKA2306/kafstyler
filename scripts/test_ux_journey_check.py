#!/usr/bin/env python3
from __future__ import annotations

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


def _avatar_pass_manifest() -> dict:
    return {
        "schema": "kafstyler-ux-journey/v1",
        "domain": "vrchat-avatar-modification",
        "anchor": "base-avatar-registered-once",
        "final_outcome": "modified avatar uploaded to target platform",
        "uses_selection": True,
        "budgets": {"max_eliminable_friction": 0, "max_target_human_choices": 2},
        "catalog": {
            "tiers": {
                "ready_free": 12,
                "ready_paid": 8,
                "adapt_free": 5,
                "adapt_paid": 14,
                "unsupported_with_reason": 3,
            },
            "cost_visible": True,
        },
        "dictionary": {
            "source": "distributed-dbt-compatibility-mart",
            "distribution": "versioned-parquet-artifact",
            "update_trigger": "catalog-release",
            "lookup_mode": "deterministic_zero_token",
            "unknown_behavior": "explicit_stop",
        },
        "current_flow": [
            {"id": "c1", "label": "Setup project", "actor": "human", "kind": "setup"},
            {"id": "c2", "label": "Download and unpack", "actor": "human", "kind": "download_unpack"},
            {"id": "c3", "label": "Check compatibility", "actor": "human", "kind": "compatibility_check"},
            {"id": "c4", "label": "Manual wiring", "actor": "human", "kind": "manual_wiring"},
            {"id": "c5", "label": "Upload", "actor": "human", "kind": "irreversible_publish", "reaches_final_outcome": True},
        ],
        "target_flow": [
            {"id": "t1", "label": "Pick outfit from tiered catalog", "actor": "human", "kind": "choice"},
            {"id": "t2", "label": "Pay on external store if paid", "actor": "human", "kind": "payment", "resume_step": "t3"},
            {"id": "t3", "label": "Auto-adapt and apply profile", "actor": "system", "kind": "auto_adapt"},
            {"id": "t4", "label": "Preflight validation", "actor": "system", "kind": "preflight"},
            {"id": "t5", "label": "Upload final avatar", "actor": "system", "kind": "publish", "reaches_final_outcome": True},
        ],
    }


def _investment_pass_manifest() -> dict:
    return {
        "schema": "kafstyler-ux-journey/v1",
        "domain": "investment-research-workflow",
        "anchor": "registered-portfolio-watchlist",
        "final_outcome": "verified trade brief archived and ready for execution",
        "uses_selection": True,
        "catalog": {
            "tiers": {
                "ready_free": 4,
                "ready_paid": 2,
                "adapt_free": 3,
                "adapt_paid": 1,
            },
            "cost_visible": True,
        },
        "dictionary": {
            "source": "sec-edgar-normalized-schema-map",
            "distribution": "versioned-json-dictionary",
            "update_trigger": "filing-schema-change",
            "lookup_mode": "deterministic_zero_token",
            "unknown_behavior": "explicit_stop",
        },
        "current_flow": [
            {"id": "c1", "label": "Search filings", "actor": "human", "kind": "search_lookup"},
            {"id": "c2", "label": "Map metrics manually", "actor": "human", "kind": "jargon_input"},
            {"id": "c3", "label": "Retry broken sheet", "actor": "human", "kind": "manual_retry"},
        ],
        "target_flow": [
            {"id": "t1", "label": "Select analysis template", "actor": "human", "kind": "choice"},
            {"id": "t2", "label": "Approve legal disclaimer", "actor": "human", "kind": "legal_consent", "resume_step": "t3"},
            {"id": "t3", "label": "Generate verified brief", "actor": "system", "kind": "execute", "reaches_final_outcome": True},
        ],
    }


class UxJourneyCheckTest(unittest.TestCase):
    def _validate(self, data: dict) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "manifest.json"
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            return _run("validate", str(path))

    def test_scaffold_passes_validate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "starter.json"
            res = _run("scaffold", "--output", str(out))
            self.assertEqual(res.returncode, 0, res.stderr)
            val = _run("validate", str(out))
            self.assertEqual(val.returncode, 0, val.stdout + val.stderr)
            self.assertIn("[PASS]", val.stdout)

    def test_avatar_pass_manifest(self) -> None:
        res = self._validate(_avatar_pass_manifest())
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("[PASS]", res.stdout)
        self.assertIn("human_steps: 5 -> 2", res.stdout)

    def test_second_domain_investment_pass_manifest(self) -> None:
        res = self._validate(_investment_pass_manifest())
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("[PASS]", res.stdout)
        self.assertIn("investment-research-workflow", res.stdout)

    def test_bloated_manual_flow_fails_exit_1(self) -> None:
        bad = _avatar_pass_manifest()
        bad["target_flow"].insert(
            2,
            {"id": "t_bad", "label": "Manual wiring again", "actor": "human", "kind": "manual_wiring"},
        )
        res = self._validate(bad)
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("[FAIL]", res.stdout)
        self.assertIn("eliminable_friction_exceeded", res.stdout)

    def test_missing_resume_step_fails_exit_1(self) -> None:
        bad = _avatar_pass_manifest()
        del bad["target_flow"][1]["resume_step"]
        res = self._validate(bad)
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("missing_resume_step", res.stdout)

    def test_unknown_field_errors_exit_2(self) -> None:
        bad = _avatar_pass_manifest()
        bad["unexpected_field"] = True
        res = self._validate(bad)
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertIn("unknown field", res.stderr)

    def test_missing_file_errors_exit_2(self) -> None:
        res = _run("validate", "C:/nonexistent/ux_journey_missing.json")
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertIn("not found", res.stderr)

    def test_non_utf8_file_errors_exit_2_without_traceback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "utf16.json"
            path.write_bytes(json.dumps(_avatar_pass_manifest()).encode("utf-16-le"))
            res = _run("validate", str(path))
            self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
            self.assertIn("[ERROR]", res.stderr)
            self.assertNotIn("Traceback", res.stderr)


if __name__ == "__main__":
    unittest.main()
