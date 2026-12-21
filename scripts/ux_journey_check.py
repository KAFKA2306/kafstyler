#!/usr/bin/env python3
"""2クリック・エンドツーエンド体験の摩擦予算チェッカー（標準ライブラリのみ、0トークン、決定的）。

任意のドメイン（VRChatアバター、投資ワークフロー、動画パイプライン、CLIツール等）で、
現状フローと目標フローを比較し、削れる手間・人間の境界・カタログ層・自動再開を機械検証する。

サブコマンド:
  scaffold [--output PATH]  最小のスターターJSONを出力
  validate <manifest.json>  マニフェストを検証し、サマリーと合否を表示

終了コード:
  0 = 合格（PASS）
  1 = 契約違反・摩擦予算超過（FAIL）
  2 = 使い方・JSON形式・必須/未知フィールドのエラー（ERROR）
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

SCHEMA = "kafstyler-ux-journey/v1"

ACTORS = frozenset({"human", "system"})

NECESSARY_BOUNDARY_KINDS = frozenset({
    "choice",
    "payment",
    "legal_consent",
    "irreversible_publish",
    "physical_verify",
})

EXTERNAL_RESUME_KINDS = frozenset({
    "payment",
    "legal_consent",
    "physical_verify",
})

ELIMINABLE_FRICTION_KINDS = frozenset({
    "setup",
    "download_unpack",
    "search_lookup",
    "compatibility_check",
    "manual_wiring",
    "jargon_input",
    "manual_retry",
    "restart_after_boundary",
})

SYSTEM_KINDS = frozenset({
    "auto_adapt",
    "profile_apply",
    "preflight",
    "execute",
    "publish",
    "verify",
    "resume",
})

REQUIRED_CATALOG_TIERS = ("ready_free", "ready_paid", "adapt_free", "adapt_paid")
OPTIONAL_CATALOG_TIERS = ("unsupported_with_reason",)
ALL_CATALOG_TIERS = frozenset(REQUIRED_CATALOG_TIERS + OPTIONAL_CATALOG_TIERS)

TOP_REQUIRED = ("schema", "domain", "anchor", "final_outcome", "current_flow", "target_flow")
TOP_OPTIONAL = ("uses_selection", "budgets", "catalog", "dictionary")

BUDGET_OPTIONAL = ("max_eliminable_friction", "max_target_human_choices")
STEP_REQUIRED = ("id", "label", "actor", "kind")
STEP_OPTIONAL = ("reaches_final_outcome", "resume_step")

CATALOG_REQUIRED = ("tiers", "cost_visible")
CATALOG_OPTIONAL = ("notes",)

DICTIONARY_REQUIRED = ("source", "distribution", "update_trigger", "lookup_mode", "unknown_behavior")
DICTIONARY_OPTIONAL = ("version",)


def _nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _check_keys(
    obj: Any,
    path: str,
    required: tuple[str, ...],
    optional: tuple[str, ...],
    input_errors: list[str],
) -> bool:
    if not isinstance(obj, dict):
        input_errors.append(f"{path}: expected object")
        return False
    for key in required:
        if key not in obj:
            input_errors.append(f"{path}.{key}: missing required field")
    allowed = set(required) | set(optional)
    for key in obj:
        if key not in allowed:
            input_errors.append(f"{path}.{key}: unknown field")
    return True


def _validate_flow_structure(
    flow: Any,
    path: str,
    input_errors: list[str],
) -> list[dict[str, Any]]:
    if not isinstance(flow, list) or not flow:
        input_errors.append(f"{path}: must be a non-empty list of steps")
        return []
    steps: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, step in enumerate(flow):
        base = f"{path}[{idx}]"
        if not _check_keys(step, base, STEP_REQUIRED, STEP_OPTIONAL, input_errors):
            continue
        step_id = step.get("id")
        if not _nonempty_str(step_id):
            input_errors.append(f"{base}.id: must be a non-empty string")
        elif step_id in seen_ids:
            input_errors.append(f"{base}.id: duplicate step id '{step_id}'")
        else:
            seen_ids.add(step_id)
        if not _nonempty_str(step.get("label")):
            input_errors.append(f"{base}.label: must be a non-empty string")
        actor = step.get("actor")
        if actor not in ACTORS:
            input_errors.append(f"{base}.actor: must be one of {sorted(ACTORS)}")
        kind = step.get("kind")
        if not _nonempty_str(kind):
            input_errors.append(f"{base}.kind: must be a non-empty string")
        else:
            if actor == "human" and kind not in NECESSARY_BOUNDARY_KINDS and kind not in ELIMINABLE_FRICTION_KINDS:
                input_errors.append(
                    f"{base}.kind: unknown human kind '{kind}'"
                )
            elif actor == "system" and kind not in SYSTEM_KINDS:
                input_errors.append(
                    f"{base}.kind: unknown system kind '{kind}'"
                )
        if "reaches_final_outcome" in step and not isinstance(step["reaches_final_outcome"], bool):
            input_errors.append(f"{base}.reaches_final_outcome: must be a boolean")
        if "resume_step" in step and not _nonempty_str(step["resume_step"]):
            input_errors.append(f"{base}.resume_step: must be a non-empty string")
        steps.append(step)
    return steps


def _validate_structure(manifest: Any) -> tuple[list[str], dict[str, Any] | None]:
    input_errors: list[str] = []
    if not _check_keys(manifest, "$", TOP_REQUIRED, TOP_OPTIONAL, input_errors):
        return input_errors, None

    if manifest.get("schema") != SCHEMA:
        input_errors.append(f"$.schema: expected '{SCHEMA}', got {manifest.get('schema')!r}")

    for field in ("domain", "anchor", "final_outcome"):
        if not _nonempty_str(manifest.get(field)):
            input_errors.append(f"$.{field}: must be a non-empty string")

    if "uses_selection" in manifest and not isinstance(manifest["uses_selection"], bool):
        input_errors.append("$.uses_selection: must be a boolean")

    if "budgets" in manifest:
        budgets = manifest["budgets"]
        if _check_keys(budgets, "$.budgets", (), BUDGET_OPTIONAL, input_errors):
            for key in BUDGET_OPTIONAL:
                if key in budgets:
                    val = budgets[key]
                    if not isinstance(val, int) or isinstance(val, bool) or val < 0:
                        input_errors.append(f"$.budgets.{key}: must be a non-negative integer")

    _validate_flow_structure(manifest.get("current_flow"), "$.current_flow", input_errors)
    _validate_flow_structure(manifest.get("target_flow"), "$.target_flow", input_errors)

    if "catalog" in manifest:
        catalog = manifest["catalog"]
        if _check_keys(catalog, "$.catalog", CATALOG_REQUIRED, CATALOG_OPTIONAL, input_errors):
            tiers = catalog.get("tiers")
            if not isinstance(tiers, dict):
                input_errors.append("$.catalog.tiers: must be an object")
            else:
                for tier_key, tier_val in tiers.items():
                    if tier_key not in ALL_CATALOG_TIERS:
                        input_errors.append(f"$.catalog.tiers.{tier_key}: unknown tier")
                    elif not isinstance(tier_val, int) or isinstance(tier_val, bool) or tier_val < 0:
                        input_errors.append(f"$.catalog.tiers.{tier_key}: must be a non-negative integer")
            if not isinstance(catalog.get("cost_visible"), bool):
                input_errors.append("$.catalog.cost_visible: must be a boolean")
            if "notes" in catalog and not _nonempty_str(catalog["notes"]):
                input_errors.append("$.catalog.notes: must be a non-empty string")

    if "dictionary" in manifest:
        dictionary = manifest["dictionary"]
        if _check_keys(dictionary, "$.dictionary", DICTIONARY_REQUIRED, DICTIONARY_OPTIONAL, input_errors):
            for key in DICTIONARY_REQUIRED:
                if not _nonempty_str(dictionary.get(key)):
                    input_errors.append(f"$.dictionary.{key}: must be a non-empty string")
            if "version" in dictionary and not _nonempty_str(dictionary["version"]):
                input_errors.append("$.dictionary.version: must be a non-empty string")

    if input_errors:
        return input_errors, None
    return [], manifest


def evaluate_manifest(manifest: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    budgets = manifest.get("budgets", {})
    max_eliminable = budgets.get("max_eliminable_friction", 0)
    max_choices = budgets.get("max_target_human_choices", 2)

    current_flow: list[dict[str, Any]] = manifest["current_flow"]
    target_flow: list[dict[str, Any]] = manifest["target_flow"]

    current_human = [s for s in current_flow if s["actor"] == "human"]
    target_human = [s for s in target_flow if s["actor"] == "human"]
    target_eliminable = [s for s in target_human if s["kind"] in ELIMINABLE_FRICTION_KINDS]
    target_choices = [s for s in target_human if s["kind"] == "choice"]
    target_boundaries = [s for s in target_human if s["kind"] in NECESSARY_BOUNDARY_KINDS]

    failures: list[str] = []

    if len(target_eliminable) > max_eliminable:
        ids = ", ".join(f"{s['id']}({s['kind']})" for s in target_eliminable)
        failures.append(
            f"eliminable_friction_exceeded: target has {len(target_eliminable)} > max {max_eliminable} [{ids}]"
        )

    if len(target_choices) > max_choices:
        ids = ", ".join(s["id"] for s in target_choices)
        failures.append(
            f"human_choices_exceeded: target has {len(target_choices)} choices > max {max_choices} [{ids}]"
        )

    if len(target_human) >= len(current_human):
        failures.append(
            f"no_human_step_reduction: current={len(current_human)} -> target={len(target_human)}"
        )

    if not any(s.get("reaches_final_outcome") is True for s in target_flow):
        failures.append(
            "final_outcome_not_reached: no step in target_flow sets reaches_final_outcome=true"
        )

    # Auto-resume check after external boundaries
    index_by_id = {s["id"]: idx for idx, s in enumerate(target_flow)}
    for idx, step in enumerate(target_flow):
        if step["actor"] == "human" and step["kind"] in EXTERNAL_RESUME_KINDS:
            resume_id = step.get("resume_step")
            if not resume_id:
                failures.append(
                    f"missing_resume_step: external boundary '{step['id']}' ({step['kind']}) lacks resume_step"
                )
            elif resume_id not in index_by_id:
                failures.append(
                    f"invalid_resume_step: '{step['id']}' resume_step '{resume_id}' not found in target_flow"
                )
            else:
                target_idx = index_by_id[resume_id]
                target_step = target_flow[target_idx]
                if target_idx <= idx:
                    failures.append(
                        f"non_downstream_resume_step: '{step['id']}' resume_step '{resume_id}' is not downstream"
                    )
                elif target_step["actor"] != "system":
                    failures.append(
                        f"non_system_resume_step: '{step['id']}' resume_step '{resume_id}' must be actor=system"
                    )

    # Tiered discovery catalog check
    uses_selection = manifest.get("uses_selection", False)
    catalog = manifest.get("catalog")
    tier_coverage: list[str] = []
    if uses_selection and catalog is None:
        failures.append("missing_catalog: uses_selection=true requires a tiered catalog")
    if catalog is not None:
        tiers = catalog["tiers"]
        tier_coverage = [t for t in REQUIRED_CATALOG_TIERS if t in tiers]
        missing_tiers = [t for t in REQUIRED_CATALOG_TIERS if t not in tiers]
        if missing_tiers:
            failures.append(f"incomplete_catalog_tiers: missing {missing_tiers}")
        if catalog["cost_visible"] is not True:
            failures.append("cost_not_visible: catalog.cost_visible must be true")

    # Distributed zero-token dictionary check (required when catalog is present)
    dictionary = manifest.get("dictionary")
    if uses_selection and dictionary is None:
        failures.append("missing_dictionary: uses_selection=true requires distributed dictionary metadata")
    if dictionary is not None:
        if dictionary["lookup_mode"] != "deterministic_zero_token":
            failures.append(
                f"invalid_lookup_mode: expected 'deterministic_zero_token', got '{dictionary['lookup_mode']}'"
            )
        if dictionary["unknown_behavior"] != "explicit_stop":
            failures.append(
                f"invalid_unknown_behavior: expected 'explicit_stop', got '{dictionary['unknown_behavior']}'"
            )

    eliminated_count = max(0, len([s for s in current_human if s["kind"] in ELIMINABLE_FRICTION_KINDS]) - len(target_eliminable))

    report = {
        "schema": SCHEMA,
        "status": "PASS" if not failures else "FAIL",
        "domain": manifest["domain"],
        "anchor": manifest["anchor"],
        "final_outcome": manifest["final_outcome"],
        "current_human_steps": len(current_human),
        "target_human_steps": len(target_human),
        "target_human_choices": len(target_choices),
        "target_eliminable_friction": len(target_eliminable),
        "eliminated_friction_steps": eliminated_count,
        "remaining_necessary_boundaries": [
            {"id": s["id"], "kind": s["kind"]} for s in target_boundaries
        ],
        "catalog_tier_coverage": tier_coverage,
        "failures": failures,
    }
    return (0 if not failures else 1), report


def scaffold_template() -> dict[str, Any]:
    return {
        "schema": SCHEMA,
        "domain": "example-domain",
        "anchor": "pre-registered reusable base anchor",
        "final_outcome": "final completed and verified outcome",
        "uses_selection": True,
        "budgets": {
            "max_eliminable_friction": 0,
            "max_target_human_choices": 2,
        },
        "catalog": {
            "tiers": {
                "ready_free": 1,
                "ready_paid": 1,
                "adapt_free": 1,
                "adapt_paid": 1,
                "unsupported_with_reason": 0,
            },
            "cost_visible": True,
        },
        "dictionary": {
            "source": "versioned compatibility dictionary",
            "distribution": "read-only distributed artifact",
            "update_trigger": "release or schema update",
            "lookup_mode": "deterministic_zero_token",
            "unknown_behavior": "explicit_stop",
        },
        "current_flow": [
            {"id": "c1", "label": "Manual setup", "actor": "human", "kind": "setup"},
            {"id": "c2", "label": "Search compatible items", "actor": "human", "kind": "search_lookup"},
            {"id": "c3", "label": "Manual wiring", "actor": "human", "kind": "manual_wiring"},
            {"id": "c4", "label": "Complete outcome", "actor": "human", "kind": "irreversible_publish", "reaches_final_outcome": True},
        ],
        "target_flow": [
            {"id": "t1", "label": "Pick item from tiered catalog", "actor": "human", "kind": "choice"},
            {"id": "t2", "label": "Complete external payment if paid", "actor": "human", "kind": "payment", "resume_step": "t3"},
            {"id": "t3", "label": "Auto-adapt and apply profile", "actor": "system", "kind": "auto_adapt"},
            {"id": "t4", "label": "Run preflight checks", "actor": "system", "kind": "preflight"},
            {"id": "t5", "label": "Publish final outcome", "actor": "system", "kind": "publish", "reaches_final_outcome": True},
        ],
    }


def _print_report(report: dict[str, Any]) -> None:
    boundaries = ", ".join(
        f"{b['id']}({b['kind']})" for b in report["remaining_necessary_boundaries"]
    ) or "none"
    tiers = ", ".join(report["catalog_tier_coverage"]) or "none"
    print(f"[{report['status']}] domain={report['domain']}")
    print(f"  anchor: {report['anchor']}")
    print(f"  final_outcome: {report['final_outcome']}")
    print(
        f"  human_steps: {report['current_human_steps']} -> {report['target_human_steps']} "
        f"(choices={report['target_human_choices']}, eliminable_remaining={report['target_eliminable_friction']}, "
        f"eliminated={report['eliminated_friction_steps']})"
    )
    print(f"  remaining_boundaries: {boundaries}")
    print(f"  catalog_tiers: {tiers}")
    for failure in report["failures"]:
        print(f"  FAIL: {failure}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="2-click end-to-end UX journey and friction-budget checker (0-token, stdlib only)."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    scaffold_p = subparsers.add_parser("scaffold", help="Emit a minimal starter manifest JSON")
    scaffold_p.add_argument("--output", help="Optional output file path (defaults to stdout)")

    validate_p = subparsers.add_parser("validate", help="Validate a UX journey manifest JSON")
    validate_p.add_argument("manifest", help="Path to manifest JSON file")
    validate_p.add_argument("--json", action="store_true", help="Output structured JSON report")

    args = parser.parse_args(argv)

    if args.command == "scaffold":
        payload = json.dumps(scaffold_template(), indent=2, ensure_ascii=False) + "\n"
        if args.output:
            out_path = Path(args.output)
            out_path.write_text(payload, encoding="utf-8")
        else:
            sys.stdout.write(payload)
        return 0

    manifest_path = Path(args.manifest)
    if not manifest_path.is_file():
        print(f"[ERROR] manifest file not found: {manifest_path}", file=sys.stderr)
        return 2
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        print(f"[ERROR] failed to parse JSON: {exc}", file=sys.stderr)
        return 2

    input_errors, valid_manifest = _validate_structure(raw)
    if input_errors or valid_manifest is None:
        for err in input_errors:
            print(f"[ERROR] {err}", file=sys.stderr)
        return 2

    code, report = evaluate_manifest(valid_manifest)
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        _print_report(report)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
