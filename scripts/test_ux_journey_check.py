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


def _avatar_journey_pass() -> dict:
    return {
        "schema": "kafstyler-ux-journey/v2",
        "domain": "vrchat-avatar-modification",
        "persona": {
            "who": "Creator who wants to dress a base avatar without learning Unity plumbing",
            "mental_model": "Pick an outfit that fits, pay only if paid, and get an uploaded avatar",
            "context": "Changing outfits repeatedly on an already-registered base avatar",
        },
        "reusable_anchor": "registered base avatar",
        "final_outcome": "modified avatar uploaded and verified",
        "user_stories": [
            {
                "id": "s_dress",
                "situation": "I found an outfit I want to wear right now",
                "goal": "Apply it to my base avatar and upload safely",
                "payoff": "I see cost and compatibility upfront, approve only payment, and get the finished upload",
                "priority": "primary",
            }
        ],
        "journey_stages": [
            {
                "id": "st_trigger",
                "phase": "trigger",
                "story_ids": ["s_dress"],
                "user_intent": "Start from my registered base avatar",
                "user_question": "Is my base ready?",
                "action_placed_here": "Saved base avatar selector",
                "clarity_signal": "Shows active base name and last verified state",
                "delegation_guarantee": "No re-importing or project setup",
                "actor": "system",
                "hassle_eliminated": "Eliminated Unity project creation and base setup",
                "eliminable_hassle": [],
            },
            {
                "id": "st_choose",
                "phase": "choose",
                "story_ids": ["s_dress"],
                "user_intent": "Pick a compatible outfit",
                "user_question": "Does it fit, is it free or paid, and does it need auto-adapt?",
                "action_placed_here": "Tiered outfit catalog (ready/adapt x free/paid)",
                "clarity_signal": "Upfront tier, cost, and expected outcome badges",
                "delegation_guarantee": "Backed by distributed zero-token compatibility dictionary",
                "actor": "shared",
                "hassle_eliminated": "Eliminated manual compatibility search across store pages",
                "eliminable_hassle": [],
                "options_present": True,
                "option_dimensions": ["compatibility_or_state", "cost", "consequence"],
                "uses_catalog": True,
                "catalog_dictionary": {
                    "source": "distributed-dbt-compatibility-mart",
                    "distribution": "versioned-parquet-artifact",
                    "update_trigger": "catalog-release",
                    "lookup_mode": "deterministic_zero_token",
                    "unknown_behavior": "explicit_stop",
                },
                "failure_recovery": {
                    "plain_message": "This outfit is not yet supported for your base.",
                    "safe_next_step": "Pick a supported outfit; your base remains unchanged.",
                },
            },
            {
                "id": "st_boundary",
                "phase": "boundary",
                "story_ids": ["s_dress"],
                "user_intent": "Complete store payment if paid",
                "user_question": "How much am I paying and will it continue afterward?",
                "action_placed_here": "External payment link with clear resume banner",
                "clarity_signal": "Shows exact price and confirms auto-resume to build/upload",
                "delegation_guarantee": "Resumes automatically at st_execute after payment",
                "actor": "human_boundary",
                "boundary_reason": "payment",
                "resume_stage": "st_execute",
                "hassle_eliminated": "No restarting the flow after checkout",
                "eliminable_hassle": [],
                "failure_recovery": {
                    "plain_message": "Payment was not completed; nothing was modified.",
                    "safe_next_step": "Retry checkout or switch to a free outfit.",
                },
            },
            {
                "id": "st_execute",
                "phase": "execute",
                "story_ids": ["s_dress"],
                "user_intent": "Let the system adapt, check, and upload",
                "user_question": "Is my avatar safe?",
                "action_placed_here": "Progress status with preflight summary",
                "clarity_signal": "Shows adapt, preflight, and rollback protection in plain words",
                "delegation_guarantee": "Deterministic preflight and safe rollback before upload",
                "actor": "system",
                "hassle_eliminated": "Eliminated unzipping, manual wiring, and retry babysitting",
                "eliminable_hassle": [],
                "failure_recovery": {
                    "plain_message": "Preflight caught a conflict and rolled back cleanly.",
                    "safe_next_step": "Review the plain reason or pick a ready-tier outfit.",
                },
            },
            {
                "id": "st_outcome",
                "phase": "outcome",
                "story_ids": ["s_dress"],
                "user_intent": "Wear the finished avatar",
                "user_question": "Is it uploaded and ready?",
                "action_placed_here": "Completion card with verified upload state",
                "clarity_signal": "Distinguishes uploaded-verified from any pending check",
                "delegation_guarantee": "Stops only at true completion",
                "actor": "system",
                "hassle_eliminated": "No manual packaging or SDK upload dialog hunting",
                "eliminable_hassle": [],
            },
        ],
        "features": [
            {
                "id": "f_picker",
                "name": "Tiered outfit picker",
                "story_ids": ["s_dress"],
                "stage_id": "st_choose",
                "placement": "inline_primary",
            },
            {
                "id": "f_auto_upload",
                "name": "Auto-adapt, preflight, and upload",
                "story_ids": ["s_dress"],
                "stage_id": "st_execute",
                "placement": "inline_primary",
            },
            {
                "id": "f_old_wizard",
                "name": "Legacy 9-step manual setup wizard",
                "story_ids": [],
                "stage_id": "st_trigger",
                "placement": "remove",
            },
        ],
        "validation_checks": [
            {"id": "happy_path", "status": "unverified", "evidence": ""},
            {"id": "first_timer_clarity", "status": "unverified", "evidence": ""},
            {"id": "failure_recovery", "status": "unverified", "evidence": ""},
        ],
    }


def _creative_multi_touchpoint_pass() -> dict:
    """Non-Unity domain with 4 human creative/judgment touchpoints — click count must NOT fail it!"""
    return {
        "schema": "kafstyler-ux-journey/v2",
        "domain": "editorial-research-brief",
        "persona": {
            "who": "Analyst producing a high-stakes investment brief",
            "mental_model": "Collaborate on thesis and risk calls while delegating data plumbing",
            "context": "Quarterly earnings review with legal sign-off",
        },
        "reusable_anchor": "registered watchlist and template",
        "final_outcome": "verified brief published to team archive",
        "user_stories": [
            {
                "id": "s_brief",
                "situation": "Earnings just dropped and I need a sharp decision brief",
                "goal": "Judge the thesis, approve wording, and publish a verified brief",
                "payoff": "I spend my energy only on judgment while data, citations, and formatting finish automatically",
                "priority": "primary",
            }
        ],
        "journey_stages": [
            {
                "id": "st_start",
                "phase": "trigger",
                "story_ids": ["s_brief"],
                "user_intent": "Pick the company and filing",
                "user_question": "Which filing is live?",
                "action_placed_here": "Saved watchlist trigger",
                "clarity_signal": "Shows latest filing date and baseline comparison",
                "delegation_guarantee": "Pulls and normalizes figures automatically",
                "actor": "human_boundary",
                "boundary_reason": "creative_choice",
                "resume_stage": "st_fetch",
                "hassle_eliminated": "No manual EDGAR search",
                "eliminable_hassle": [],
            },
            {
                "id": "st_fetch",
                "phase": "execute",
                "story_ids": ["s_brief"],
                "user_intent": "Let the system gather and cross-check data",
                "user_question": "Are numbers sourced cleanly?",
                "action_placed_here": "Citation-linked draft summary",
                "clarity_signal": "Marks verified figures vs unverified estimates",
                "delegation_guarantee": "Zero-token schema normalization with explicit stop on missing filings",
                "actor": "system",
                "hassle_eliminated": "Eliminated spreadsheet copy-paste",
                "eliminable_hassle": [],
                "failure_recovery": {
                    "plain_message": "Source filing is missing a table.",
                    "safe_next_step": "Fall back to previous verified quarter or upload PDF.",
                },
            },
            {
                "id": "st_angle",
                "phase": "choose",
                "story_ids": ["s_brief"],
                "user_intent": "Choose the analytical angle",
                "user_question": "Which thesis emphasis fits this quarter?",
                "action_placed_here": "Three focused angle cards",
                "clarity_signal": "Shows evidence strength and open risk for each angle",
                "delegation_guarantee": "Drafts rewrite cleanly without losing citations",
                "actor": "human_boundary",
                "boundary_reason": "creative_choice",
                "resume_stage": "st_draft",
                "hassle_eliminated": "No rewriting boilerplate sections",
                "eliminable_hassle": [],
                "failure_recovery": {
                    "plain_message": "Previous angle draft saved safely.",
                    "safe_next_step": "Compare or revert with one action.",
                },
            },
            {
                "id": "st_draft",
                "phase": "execute",
                "story_ids": ["s_brief"],
                "user_intent": "Assemble the brief with citations intact",
                "user_question": "Did every citation carry over?",
                "action_placed_here": "Auto-updated draft preview",
                "clarity_signal": "Shows diff against previous angle",
                "delegation_guarantee": "No manual copy-paste of references",
                "actor": "system",
                "hassle_eliminated": "Eliminated manual citation re-linking",
                "eliminable_hassle": [],
                "failure_recovery": {
                    "plain_message": "Draft update failed; prior version preserved.",
                    "safe_next_step": "Retry update or revert to prior angle.",
                },
            },
            {
                "id": "st_review",
                "phase": "boundary",
                "story_ids": ["s_brief"],
                "user_intent": "Confirm legal disclaimer",
                "user_question": "Is compliance language current?",
                "action_placed_here": "Consent checkbox with plain summary",
                "clarity_signal": "Highlights what changed since last quarter",
                "delegation_guarantee": "Proceeds straight to packaging after approval",
                "actor": "human_boundary",
                "boundary_reason": "legal_consent",
                "resume_stage": "st_package",
                "hassle_eliminated": "No manual email approval chain",
                "eliminable_hassle": [],
                "failure_recovery": {
                    "plain_message": "Approval paused; draft preserved.",
                    "safe_next_step": "Request compliance review or cancel cleanly.",
                },
            },
            {
                "id": "st_package",
                "phase": "execute",
                "story_ids": ["s_brief"],
                "user_intent": "Package the approved brief",
                "user_question": "Is the distribution bundle ready?",
                "action_placed_here": "Pre-publish verification summary",
                "clarity_signal": "Shows recipient count and archive path",
                "delegation_guarantee": "Deterministic link and format checks before publish",
                "actor": "system",
                "hassle_eliminated": "Eliminated manual export and formatting",
                "eliminable_hassle": [],
                "failure_recovery": {
                    "plain_message": "Packaging failed; nothing was sent.",
                    "safe_next_step": "Review the flagged formatting issue and retry.",
                },
            },
            {
                "id": "st_publish",
                "phase": "boundary",
                "story_ids": ["s_brief"],
                "user_intent": "Publish to team archive",
                "user_question": "Who will receive this?",
                "action_placed_here": "Final publish button showing audience",
                "clarity_signal": "Exact recipient list visible before publish",
                "delegation_guarantee": "Archives links and timestamps automatically",
                "actor": "human_boundary",
                "boundary_reason": "irreversible_publish",
                "resume_stage": "st_done",
                "hassle_eliminated": "No manual distribution formatting",
                "eliminable_hassle": [],
                "failure_recovery": {
                    "plain_message": "Publish aborted; archive untouched.",
                    "safe_next_step": "Fix recipient list and retry.",
                },
            },
            {
                "id": "st_done",
                "phase": "outcome",
                "story_ids": ["s_brief"],
                "user_intent": "Confirm brief is live",
                "user_question": "Where is the permanent link?",
                "action_placed_here": "Archive link with citation check summary",
                "clarity_signal": "All verification statuses visible",
                "delegation_guarantee": "Full provenance stored",
                "actor": "system",
                "hassle_eliminated": "No manual filing",
                "eliminable_hassle": [],
            },
        ],
        "features": [
            {
                "id": "f_angle",
                "name": "Angle selector with evidence strength",
                "story_ids": ["s_brief"],
                "stage_id": "st_angle",
                "placement": "inline_primary",
            },
            {
                "id": "f_fetch",
                "name": "Automated filing normalization",
                "story_ids": ["s_brief"],
                "stage_id": "st_fetch",
                "placement": "inline_primary",
            },
        ],
        "validation_checks": [
            {"id": "happy_path", "status": "verified", "evidence": "Walked Q4 earnings brief end-to-end"},
            {"id": "first_timer_clarity", "status": "unverified", "evidence": ""},
            {"id": "failure_recovery", "status": "unverified", "evidence": ""},
        ],
    }


class UxJourneyCheckV2Test(unittest.TestCase):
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
            self.assertIn("[UNVERIFIED]", val.stdout)

    def test_avatar_journey_pass(self) -> None:
        res = self._validate(_avatar_journey_pass())
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("[PASS]", res.stdout)
        self.assertIn("[UNVERIFIED]", res.stdout)
        self.assertIn("human_touchpoints (informational, NOT a gate): 1", res.stdout)

    def test_creative_four_touchpoint_non_unity_pass(self) -> None:
        res = self._validate(_creative_multi_touchpoint_pass())
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("[PASS]", res.stdout)
        self.assertIn("human_touchpoints (informational, NOT a gate): 4", res.stdout)

    def test_goodhart_one_click_crammed_screen_fails_exit_1(self) -> None:
        bad = _avatar_journey_pass()
        # Crammed 1-click flow with remaining hassle and missing failure recovery
        bad["journey_stages"] = [
            {
                "id": "st_trigger",
                "phase": "trigger",
                "story_ids": ["s_dress"],
                "user_intent": "Do everything on one cluttered screen",
                "user_question": "What do all these toggles mean?",
                "action_placed_here": "Single mega-button with 20 raw flags",
                "clarity_signal": "Raw flag names only",
                "delegation_guarantee": "Hope it works",
                "actor": "system",
                "hassle_eliminated": "none",
                "eliminable_hassle": ["manual flag guessing", "manual retry on crash"],
            },
            {
                "id": "st_execute",
                "phase": "execute",
                "story_ids": ["s_dress"],
                "user_intent": "Run mega-button",
                "user_question": "Why did it fail?",
                "action_placed_here": "Run button",
                "clarity_signal": "Spinner only",
                "delegation_guarantee": "None",
                "actor": "system",
                "hassle_eliminated": "none",
                "eliminable_hassle": [],
            },
            {
                "id": "st_outcome",
                "phase": "outcome",
                "story_ids": ["s_dress"],
                "user_intent": "Finish",
                "user_question": "Did it work?",
                "action_placed_here": "Exit code text",
                "clarity_signal": "Exit 0",
                "delegation_guarantee": "None",
                "actor": "system",
                "hassle_eliminated": "none",
                "eliminable_hassle": [],
            },
        ]
        bad["features"] = [
            {
                "id": "f_mega",
                "name": "Mega button",
                "story_ids": ["s_dress"],
                "stage_id": "st_execute",
                "placement": "deferred_advanced",
            }
        ]
        res = self._validate(bad)
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("eliminable_hassle_remaining", res.stdout)
        self.assertIn("missing_failure_recovery", res.stdout)
        self.assertIn("buried_primary_feature", res.stdout)

    def test_orphan_and_buried_feature_fail_exit_1(self) -> None:
        bad = _avatar_journey_pass()
        bad["features"].append({
            "id": "f_orphan",
            "name": "Unused shiny toggle",
            "story_ids": [],
            "stage_id": "st_choose",
            "placement": "inline_primary",
        })
        res = self._validate(bad)
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("orphan_feature", res.stdout)

    def test_human_boundary_missing_resume_stage_fails_exit_1(self) -> None:
        bad = _avatar_journey_pass()
        del bad["journey_stages"][2]["resume_stage"]
        res = self._validate(bad)
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("missing_resume_stage", res.stdout)

    def test_verified_without_evidence_fails_exit_1(self) -> None:
        bad = _avatar_journey_pass()
        bad["validation_checks"][0] = {"id": "happy_path", "status": "verified", "evidence": "   "}
        res = self._validate(bad)
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("unbacked_verified_claim", res.stdout)

    def test_malformed_and_non_utf8_and_unknown_field_exit_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            utf16 = Path(tmp) / "utf16.json"
            utf16.write_bytes(json.dumps(_avatar_journey_pass()).encode("utf-16-le"))
            r1 = _run("validate", str(utf16))
            self.assertEqual(r1.returncode, 2)
            self.assertNotIn("Traceback", r1.stderr)

            bad_json = Path(tmp) / "bad.json"
            bad_json.write_text("{not json", encoding="utf-8")
            r2 = _run("validate", str(bad_json))
            self.assertEqual(r2.returncode, 2)
            self.assertNotIn("Traceback", r2.stderr)

            missing = _run("validate", str(Path(tmp) / "missing.json"))
            self.assertEqual(missing.returncode, 2)

        unknown = _avatar_journey_pass()
        unknown["extra_field"] = True
        r3 = self._validate(unknown)
        self.assertEqual(r3.returncode, 2)
        self.assertIn("unknown field", r3.stderr)

    def test_declared_only_trust_summary_surfaced(self) -> None:
        res = self._validate(_avatar_journey_pass())
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("trust_level: stages_proven=0/5, declared_only=5", res.stdout)
        self.assertIn("[DECLARED_ONLY]", res.stdout)

    def test_proven_claim_missing_transfer_kit_fails_exit_1(self) -> None:
        bad = _avatar_journey_pass()
        bad["journey_stages"][3]["proof_ref"] = {
            "kind": "transfer_kit",
            "ref": "missing-kit/transfer-kit.json",
            "proven": True,
        }
        res = self._validate(bad)
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("missing_proof_file", res.stdout)

    def test_proof_ref_path_traversal_errors_exit_2(self) -> None:
        bad = _avatar_journey_pass()
        bad["journey_stages"][3]["proof_ref"] = {
            "kind": "transfer_kit",
            "ref": "../outside/transfer-kit.json",
            "proven": True,
        }
        res = self._validate(bad)
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertIn("escapes root", res.stderr)

    def test_kafstyler_self_audit_manifest_passes_honestly(self) -> None:
        manifest = Path(__file__).resolve().parent.parent / "references" / "kafstyler-ux-journey.json"
        res = _run("validate", str(manifest))
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("[PASS] domain=kafstyler-agent-platform", res.stdout)
        self.assertIn("[DECLARED_ONLY]", res.stdout)
        self.assertIn("[UNVERIFIED]", res.stdout)


if __name__ == "__main__":
    unittest.main()
