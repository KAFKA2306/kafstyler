#!/usr/bin/env python3
"""カスタマージャーニー・ユーザーストーリー・機能配置・委任安心感・摩擦排除の構造検証器。

標準ライブラリのみ・0トークン・決定的。クリック数ではなく、以下の体験の質を検証する:
  - ユーザーストーリー（「この場面でこれを使う！」と payoff）
  - カスタマージャーニー（trigger / choose / execute / boundary / recovery / outcome）
  - 欲しい機能がほしいところにある配置監査（孤児機能・埋没プライマリ機能の排除）
  - わかりやすさと委任の安心感（平易な言葉、事前の状態・費用・結果、失敗回復、自動再開）
  - めんどくささの構造排除（残存 hassles の排除、再利用土台、反復参照の0トークン辞書）
  - 実利用検証の正直さ（verified には根拠必須、unverified は明示警告）

サブコマンド:
  scaffold [--output PATH]  最小のスターターJSON（v3）を出力
  validate <manifest.json>  マニフェスト（v3、または legacy v2）を検証し、サマリーと合否を表示

終了コード:
  0 = 合格（PASS）
  1 = 契約違反（FAIL）
  2 = 使い方・ファイル読込・UTF-8/JSON形式・必須/未知フィールドのエラー（ERROR）
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import shlex
import subprocess
import sys
from typing import Any

SCHEMA = "kafstyler-ux-journey/v3"
LEGACY_SCHEMA = "kafstyler-ux-journey/v2"
SUPPORTED_SCHEMAS = frozenset({SCHEMA, LEGACY_SCHEMA})

PRIORITIES = frozenset({"primary", "secondary"})
PHASES = frozenset({"trigger", "choose", "execute", "boundary", "recovery", "outcome"})
REQUIRED_PHASES = frozenset({"trigger", "execute", "outcome"})
RECOVERY_REQUIRED_PHASES = frozenset({"choose", "execute", "boundary"})
ACTORS = frozenset({"system", "human_boundary", "shared"})
BOUNDARY_REASONS = frozenset({
    "payment",
    "legal_consent",
    "irreversible_publish",
    "physical_verify",
    "creative_choice",
})
PLACEMENTS = frozenset({
    "inline_primary",
    "contextual_progressive",
    "deferred_advanced",
    "remove",
})
REQUIRED_CHECKS = ("happy_path", "first_timer_clarity", "failure_recovery")
CHECK_STATUSES = frozenset({"verified", "unverified", "failed"})

RAW_LEAK_RE = re.compile(
    r"(?:\b(?:TODO|TBD|FIXME|PLACEHOLDER)\b|\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b)",
    re.IGNORECASE,
)
PLACEHOLDER_EXACT = frozenset({
    "todo", "tbd", "fixme", "placeholder", "unverified",
    "n/a", "na", "none", "null", "ok", "x", "xxx", "dummy",
})
PATH_LIKE_RE = re.compile(
    r"(?:[/\\]|\.(?:py|json|md|txt|log|png|mp4|toml|ya?ml)$)",
    re.IGNORECASE,
)


def _is_finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _is_substantive_text(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    s = value.strip()
    if len(s) < 3:
        return False
    if s.lower() in PLACEHOLDER_EXACT:
        return False
    if RAW_LEAK_RE.search(s):
        return False
    return True


def _reject_non_finite(token: str) -> Any:
    raise ValueError(f"non-finite JSON constant not allowed: {token}")

TOP_REQUIRED = (
    "schema",
    "domain",
    "persona",
    "final_outcome",
    "user_stories",
    "journey_stages",
    "features",
    "validation_checks",
)
TOP_OPTIONAL = ("reusable_anchor",)

PERSONA_REQUIRED = ("who", "mental_model", "context")
STORY_REQUIRED = ("id", "situation", "goal", "payoff", "priority")

STAGE_REQUIRED = (
    "id",
    "phase",
    "story_ids",
    "user_intent",
    "user_question",
    "action_placed_here",
    "clarity_signal",
    "delegation_guarantee",
    "actor",
    "hassle_eliminated",
    "eliminable_hassle",
)
STAGE_OPTIONAL = (
    "failure_recovery",
    "boundary_reason",
    "resume_stage",
    "options_present",
    "option_dimensions",
    "uses_catalog",
    "catalog_dictionary",
    "feedback_sla",
    "selection_feel",
    "proof_ref",
)

PROOF_REF_REQUIRED = ("kind", "ref", "proven")
PROOF_REF_OPTIONAL = ("argv", "timeout_seconds")
PROOF_KINDS = frozenset({"transfer_kit", "command_test"})
WAIT_SCOPES = frozenset({"ui_ack", "job_elapsed", "report_status"})
SOURCE_EVIDENCE_REQUIRED = ("file", "contains")
SOURCE_EVIDENCE_OPTIONAL = ("target_sha256",)

RECOVERY_REQUIRED = ("plain_message", "safe_next_step")
RECOVERY_OPTIONAL = ("retry_action", "wait_condition", "next_check", "preserves_inputs", "reset_reason")
FEEDBACK_SLA_REQUIRED = ("ack_signal", "max_wait_sec")
FEEDBACK_SLA_OPTIONAL = (
    "measured_wait_sec",
    "progress_visible",
    "intentional_pause_reason",
    "wait_scope",
    "progress_signal",
    "status_signal",
    "source_evidence",
)
SELECTION_FEEL_REQUIRED = ("inline_help_present", "primary_emphasis", "default_path_ready")
SELECTION_FEEL_OPTIONAL = ("source_evidence",)
CATALOG_DICT_REQUIRED = (
    "source",
    "distribution",
    "update_trigger",
    "lookup_mode",
    "unknown_behavior",
)
CATALOG_DICT_OPTIONAL = ("version",)

FEATURE_REQUIRED = ("id", "name", "story_ids", "stage_id", "placement")
CHECK_REQUIRED = ("id", "status", "evidence")


def _nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _check_keys(
    obj: Any,
    path: str,
    required: tuple[str, ...],
    optional: tuple[str, ...],
    errors: list[str],
) -> bool:
    if not isinstance(obj, dict):
        errors.append(f"{path}: expected object")
        return False
    for key in required:
        if key not in obj:
            errors.append(f"{path}.{key}: missing required field")
    allowed = set(required) | set(optional)
    for key in obj:
        if key not in allowed:
            errors.append(f"{path}.{key}: unknown field")
    return True


def _validate_structure(manifest: Any) -> tuple[list[str], dict[str, Any] | None]:
    errors: list[str] = []
    if not _check_keys(manifest, "$", TOP_REQUIRED, TOP_OPTIONAL, errors):
        return errors, None

    if manifest.get("schema") not in SUPPORTED_SCHEMAS:
        errors.append(f"$.schema: expected one of {sorted(SUPPORTED_SCHEMAS)}, got {manifest.get('schema')!r}")

    for key in ("domain", "final_outcome"):
        if not _nonempty_str(manifest.get(key)):
            errors.append(f"$.{key}: must be a non-empty string")

    if "reusable_anchor" in manifest and manifest["reusable_anchor"] is not None:
        if not _nonempty_str(manifest["reusable_anchor"]):
            errors.append("$.reusable_anchor: must be a non-empty string or null")

    persona = manifest.get("persona")
    if _check_keys(persona, "$.persona", PERSONA_REQUIRED, (), errors):
        for key in PERSONA_REQUIRED:
            if not _nonempty_str(persona.get(key)):
                errors.append(f"$.persona.{key}: must be a non-empty string")

    stories = manifest.get("user_stories")
    if not isinstance(stories, list) or not stories:
        errors.append("$.user_stories: must be a non-empty list")
    else:
        seen_story: set[str] = set()
        for idx, story in enumerate(stories):
            base = f"$.user_stories[{idx}]"
            if not _check_keys(story, base, STORY_REQUIRED, (), errors):
                continue
            sid = story.get("id")
            if not _nonempty_str(sid):
                errors.append(f"{base}.id: must be a non-empty string")
            elif sid in seen_story:
                errors.append(f"{base}.id: duplicate story id '{sid}'")
            else:
                seen_story.add(sid)
            for key in ("situation", "goal", "payoff"):
                if not _nonempty_str(story.get(key)):
                    errors.append(f"{base}.{key}: must be a non-empty string")
            if story.get("priority") not in PRIORITIES:
                errors.append(f"{base}.priority: must be one of {sorted(PRIORITIES)}")

    stages = manifest.get("journey_stages")
    if not isinstance(stages, list) or not stages:
        errors.append("$.journey_stages: must be a non-empty list")
    else:
        seen_stage: set[str] = set()
        for idx, stage in enumerate(stages):
            base = f"$.journey_stages[{idx}]"
            if not _check_keys(stage, base, STAGE_REQUIRED, STAGE_OPTIONAL, errors):
                continue
            stid = stage.get("id")
            if not _nonempty_str(stid):
                errors.append(f"{base}.id: must be a non-empty string")
            elif stid in seen_stage:
                errors.append(f"{base}.id: duplicate stage id '{stid}'")
            else:
                seen_stage.add(stid)
            if stage.get("phase") not in PHASES:
                errors.append(f"{base}.phase: must be one of {sorted(PHASES)}")
            if not isinstance(stage.get("story_ids"), list) or not all(
                _nonempty_str(x) for x in stage["story_ids"]
            ):
                errors.append(f"{base}.story_ids: must be a list of non-empty strings")
            for key in (
                "user_intent",
                "user_question",
                "action_placed_here",
                "clarity_signal",
                "delegation_guarantee",
                "hassle_eliminated",
            ):
                if not _nonempty_str(stage.get(key)):
                    errors.append(f"{base}.{key}: must be a non-empty string")
            if stage.get("actor") not in ACTORS:
                errors.append(f"{base}.actor: must be one of {sorted(ACTORS)}")
            if not isinstance(stage.get("eliminable_hassle"), list) or not all(
                _nonempty_str(x) for x in stage["eliminable_hassle"]
            ):
                errors.append(f"{base}.eliminable_hassle: must be a list of non-empty strings")
            if "failure_recovery" in stage:
                rec = stage["failure_recovery"]
                if _check_keys(rec, f"{base}.failure_recovery", RECOVERY_REQUIRED, RECOVERY_OPTIONAL, errors):
                    for key in RECOVERY_REQUIRED:
                        if not _nonempty_str(rec.get(key)):
                            errors.append(f"{base}.failure_recovery.{key}: must be a non-empty string")
                    if "retry_action" in rec and not isinstance(rec["retry_action"], str):
                        errors.append(f"{base}.failure_recovery.retry_action: must be a string")
                    if "wait_condition" in rec and not isinstance(rec["wait_condition"], str):
                        errors.append(f"{base}.failure_recovery.wait_condition: must be a string")
                    if "next_check" in rec and not isinstance(rec["next_check"], str):
                        errors.append(f"{base}.failure_recovery.next_check: must be a string")
                    if "preserves_inputs" in rec and not isinstance(rec["preserves_inputs"], bool):
                        errors.append(f"{base}.failure_recovery.preserves_inputs: must be a boolean")
                    if "reset_reason" in rec and not isinstance(rec["reset_reason"], str):
                        errors.append(f"{base}.failure_recovery.reset_reason: must be a string")
            if "feedback_sla" in stage:
                fs = stage["feedback_sla"]
                if _check_keys(fs, f"{base}.feedback_sla", FEEDBACK_SLA_REQUIRED, FEEDBACK_SLA_OPTIONAL, errors):
                    if not _nonempty_str(fs.get("ack_signal")):
                        errors.append(f"{base}.feedback_sla.ack_signal: must be a non-empty string")
                    if not _is_finite_number(fs.get("max_wait_sec")) or fs["max_wait_sec"] <= 0:
                        errors.append(f"{base}.feedback_sla.max_wait_sec: must be a positive finite number")
                    if "measured_wait_sec" in fs and fs["measured_wait_sec"] is not None:
                        if not _is_finite_number(fs["measured_wait_sec"]) or fs["measured_wait_sec"] < 0:
                            errors.append(f"{base}.feedback_sla.measured_wait_sec: must be a non-negative finite number")
                    if "progress_visible" in fs and not isinstance(fs["progress_visible"], bool):
                        errors.append(f"{base}.feedback_sla.progress_visible: must be a boolean")
                    if "intentional_pause_reason" in fs and not isinstance(fs["intentional_pause_reason"], str):
                        errors.append(f"{base}.feedback_sla.intentional_pause_reason: must be a string")
                    if "wait_scope" in fs and fs["wait_scope"] not in WAIT_SCOPES:
                        errors.append(f"{base}.feedback_sla.wait_scope: must be one of {sorted(WAIT_SCOPES)}")
                    if "progress_signal" in fs and not isinstance(fs["progress_signal"], str):
                        errors.append(f"{base}.feedback_sla.progress_signal: must be a string")
                    if "status_signal" in fs and not isinstance(fs["status_signal"], str):
                        errors.append(f"{base}.feedback_sla.status_signal: must be a string")
                    if "source_evidence" in fs:
                        se = fs["source_evidence"]
                        if _check_keys(se, f"{base}.feedback_sla.source_evidence", SOURCE_EVIDENCE_REQUIRED, SOURCE_EVIDENCE_OPTIONAL, errors):
                            for key in SOURCE_EVIDENCE_REQUIRED:
                                if not _nonempty_str(se.get(key)):
                                    errors.append(f"{base}.feedback_sla.source_evidence.{key}: must be a non-empty string")
                            if "target_sha256" in se and (not isinstance(se["target_sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", se["target_sha256"])):
                                errors.append(f"{base}.feedback_sla.source_evidence.target_sha256: expected 64 lowercase hex characters")
            if "selection_feel" in stage:
                sf = stage["selection_feel"]
                if _check_keys(sf, f"{base}.selection_feel", SELECTION_FEEL_REQUIRED, SELECTION_FEEL_OPTIONAL, errors):
                    for key in SELECTION_FEEL_REQUIRED:
                        if not isinstance(sf.get(key), bool):
                            errors.append(f"{base}.selection_feel.{key}: must be a boolean")
                    if "source_evidence" in sf:
                        se = sf["source_evidence"]
                        if _check_keys(se, f"{base}.selection_feel.source_evidence", SOURCE_EVIDENCE_REQUIRED, SOURCE_EVIDENCE_OPTIONAL, errors):
                            for key in SOURCE_EVIDENCE_REQUIRED:
                                if not _nonempty_str(se.get(key)):
                                    errors.append(f"{base}.selection_feel.source_evidence.{key}: must be a non-empty string")
                            if "target_sha256" in se and (not isinstance(se["target_sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", se["target_sha256"])):
                                errors.append(f"{base}.selection_feel.source_evidence.target_sha256: expected 64 lowercase hex characters")
            if "boundary_reason" in stage and stage["boundary_reason"] not in BOUNDARY_REASONS:
                errors.append(f"{base}.boundary_reason: must be one of {sorted(BOUNDARY_REASONS)}")
            if "resume_stage" in stage and not _nonempty_str(stage["resume_stage"]):
                errors.append(f"{base}.resume_stage: must be a non-empty string")
            if "options_present" in stage and not isinstance(stage["options_present"], bool):
                errors.append(f"{base}.options_present: must be a boolean")
            if "option_dimensions" in stage and (
                not isinstance(stage["option_dimensions"], list)
                or not all(_nonempty_str(x) for x in stage["option_dimensions"])
            ):
                errors.append(f"{base}.option_dimensions: must be a list of non-empty strings")
            if "uses_catalog" in stage and not isinstance(stage["uses_catalog"], bool):
                errors.append(f"{base}.uses_catalog: must be a boolean")
            if "catalog_dictionary" in stage:
                cd = stage["catalog_dictionary"]
                if _check_keys(cd, f"{base}.catalog_dictionary", CATALOG_DICT_REQUIRED, CATALOG_DICT_OPTIONAL, errors):
                    for key in CATALOG_DICT_REQUIRED:
                        if not _nonempty_str(cd.get(key)):
                            errors.append(f"{base}.catalog_dictionary.{key}: must be a non-empty string")
                    if "version" in cd and not _nonempty_str(cd["version"]):
                        errors.append(f"{base}.catalog_dictionary.version: must be a non-empty string")
            if "proof_ref" in stage:
                pr = stage["proof_ref"]
                if _check_keys(pr, f"{base}.proof_ref", PROOF_REF_REQUIRED, PROOF_REF_OPTIONAL, errors):
                    if pr.get("kind") not in PROOF_KINDS:
                        errors.append(f"{base}.proof_ref.kind: must be one of {sorted(PROOF_KINDS)}")
                    if not _nonempty_str(pr.get("ref")):
                        errors.append(f"{base}.proof_ref.ref: must be a non-empty string")
                    if not isinstance(pr.get("proven"), bool):
                        errors.append(f"{base}.proof_ref.proven: must be a boolean")
                    if "argv" in pr and (not isinstance(pr["argv"], list) or not pr["argv"] or not all(_nonempty_str(x) for x in pr["argv"])):
                        errors.append(f"{base}.proof_ref.argv: must be a non-empty list of non-empty strings")
                    if "timeout_seconds" in pr and (isinstance(pr["timeout_seconds"], bool) or not isinstance(pr["timeout_seconds"], int) or not 1 <= pr["timeout_seconds"] <= 300):
                        errors.append(f"{base}.proof_ref.timeout_seconds: expected integer between 1 and 300")

    features = manifest.get("features")
    if not isinstance(features, list):
        errors.append("$.features: must be a list")
    else:
        seen_feat: set[str] = set()
        for idx, feat in enumerate(features):
            base = f"$.features[{idx}]"
            if not _check_keys(feat, base, FEATURE_REQUIRED, (), errors):
                continue
            fid = feat.get("id")
            if not _nonempty_str(fid):
                errors.append(f"{base}.id: must be a non-empty string")
            elif fid in seen_feat:
                errors.append(f"{base}.id: duplicate feature id '{fid}'")
            else:
                seen_feat.add(fid)
            if not _nonempty_str(feat.get("name")):
                errors.append(f"{base}.name: must be a non-empty string")
            if not isinstance(feat.get("story_ids"), list) or not all(
                _nonempty_str(x) for x in feat["story_ids"]
            ):
                errors.append(f"{base}.story_ids: must be a list of non-empty strings")
            if not _nonempty_str(feat.get("stage_id")):
                errors.append(f"{base}.stage_id: must be a non-empty string")
            if feat.get("placement") not in PLACEMENTS:
                errors.append(f"{base}.placement: must be one of {sorted(PLACEMENTS)}")

    checks = manifest.get("validation_checks")
    if not isinstance(checks, list) or not checks:
        errors.append("$.validation_checks: must be a non-empty list")
    else:
        seen_check: set[str] = set()
        for idx, chk in enumerate(checks):
            base = f"$.validation_checks[{idx}]"
            if not _check_keys(chk, base, CHECK_REQUIRED, (), errors):
                continue
            cid = chk.get("id")
            if not _nonempty_str(cid):
                errors.append(f"{base}.id: must be a non-empty string")
            elif cid in seen_check:
                errors.append(f"{base}.id: duplicate check id '{cid}'")
            else:
                seen_check.add(cid)
            if chk.get("status") not in CHECK_STATUSES:
                errors.append(f"{base}.status: must be one of {sorted(CHECK_STATUSES)}")
            if not isinstance(chk.get("evidence"), str):
                errors.append(f"{base}.evidence: must be a string")

    if errors:
        return errors, None
    return [], manifest


def _resolve_proof_path(ref: str, root: Path) -> Path | None:
    rel = Path(ref)
    if rel.is_absolute() or rel.anchor:
        return None
    resolved_root = root.resolve()
    resolved = (resolved_root / rel).resolve()
    try:
        resolved.relative_to(resolved_root)
    except ValueError:
        return None
    return resolved


def _verify_source_evidence(
    evidence: dict[str, Any],
    root: Path | None,
    label: str,
    *,
    manifest_path: Path | None = None,
    explicit_root: bool = False,
) -> str | None:
    """Return an error string if source_evidence does not exist in source, else None."""
    file_ref = evidence.get("file", "")
    contains = evidence.get("contains", "")
    if not _is_substantive_text(contains):
        return f"evidence_not_found_in_source: {label} source_evidence.contains is placeholder or too short"
    p = Path(file_ref)
    if p.is_absolute():
        resolved = p.resolve()
    elif root is not None:
        resolved = (root.resolve() / p).resolve()
    else:
        return f"evidence_not_found_in_source: {label} has no root to resolve '{file_ref}'"
    if explicit_root and root is not None:
        try:
            resolved.relative_to(root.resolve())
        except ValueError:
            return f"evidence_outside_root: {label} file '{file_ref}' is outside --root '{root}'"
    if manifest_path is not None and resolved == manifest_path.resolve():
        return f"self_referencing_evidence: {label} マニフェスト自身は証跡にできない。UIソースか実測ログ・テストを指定すること"
    if not resolved.is_file():
        return f"evidence_not_found_in_source: {label} file '{file_ref}' not found or is a directory"
    expected_sha = evidence.get("target_sha256")
    if expected_sha is not None:
        actual_sha = hashlib.sha256(resolved.read_bytes()).hexdigest()
        if actual_sha != expected_sha:
            return f"stale_evidence_hash: {label} '{file_ref}' sha256 {actual_sha} != expected {expected_sha}"
    try:
        text = resolved.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return f"evidence_not_found_in_source: {label} could not read '{file_ref}' as UTF-8: {exc}"
    if resolved.suffix.lower() == ".py":
        code_lines = [line for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
        if contains not in "\n".join(code_lines):
            return f"evidence_not_found_in_source: {label} '{contains}' not found in non-comment code of '{file_ref}'"
        return None
    if contains not in text:
        return f"evidence_not_found_in_source: {label} '{contains}' not found in '{file_ref}'"
    return None


def evaluate_manifest(
    manifest: dict[str, Any],
    *,
    root: Path | None = None,
    manifest_path: Path | None = None,
    explicit_root: bool = False,
    verify_proofs: bool = True,
    require_feel: bool = True,
) -> tuple[int, dict[str, Any]]:
    failures: list[str] = []
    warnings: list[str] = []
    schema_ver = manifest["schema"]
    is_v3 = schema_ver == SCHEMA
    feel_status = "verified_required" if is_v3 else "not_verified (legacy v2)"
    if not is_v3:
        msg = "feel checks not verified (legacy v2): upgrade schema to kafstyler-ux-journey/v3"
        failures.append(f"feel_checks_required: {msg}")

    stories: list[dict[str, Any]] = manifest["user_stories"]
    stages: list[dict[str, Any]] = manifest["journey_stages"]
    features: list[dict[str, Any]] = manifest["features"]
    checks: list[dict[str, Any]] = manifest["validation_checks"]

    story_by_id = {s["id"]: s for s in stories}
    stage_by_id = {s["id"]: s for s in stages}
    stage_index = {s["id"]: idx for idx, s in enumerate(stages)}

    phases_present = {s["phase"] for s in stages}
    missing_phases = sorted(REQUIRED_PHASES - phases_present)
    if missing_phases:
        failures.append(f"missing_required_phases: {missing_phases}")

    has_recovery_stage = "recovery" in phases_present

    # Stage checks
    story_stage_hits: dict[str, list[dict[str, Any]]] = {sid: [] for sid in story_by_id}
    human_touchpoints = 0
    remaining_boundaries: list[dict[str, str]] = []
    total_eliminable_hassle = 0
    proven_stages: list[str] = []
    declared_only_stages: list[str] = []

    for idx, stage in enumerate(stages):
        sid = stage["id"]
        phase = stage["phase"]
        actor = stage["actor"]

        for ref in stage["story_ids"]:
            if ref not in story_by_id:
                failures.append(f"unknown_story_ref: stage '{sid}' references unknown story '{ref}'")
            else:
                story_stage_hits[ref].append(stage)

        if stage["eliminable_hassle"]:
            total_eliminable_hassle += len(stage["eliminable_hassle"])
            failures.append(
                f"eliminable_hassle_remaining: stage '{sid}' still has {stage['eliminable_hassle']}"
            )

        if phase in RECOVERY_REQUIRED_PHASES and not has_recovery_stage and "failure_recovery" not in stage:
            failures.append(
                f"missing_failure_recovery: stage '{sid}' ({phase}) needs failure_recovery or a recovery stage"
            )

        if actor == "human_boundary":
            human_touchpoints += 1
            reason = stage.get("boundary_reason")
            resume_id = stage.get("resume_stage")
            if not reason:
                failures.append(f"missing_boundary_reason: human_boundary stage '{sid}' requires boundary_reason")
            if not resume_id:
                failures.append(f"missing_resume_stage: human_boundary stage '{sid}' requires resume_stage")
            elif resume_id not in stage_by_id:
                failures.append(f"invalid_resume_stage: stage '{sid}' resume_stage '{resume_id}' not found")
            elif stage_index[resume_id] <= idx:
                failures.append(f"non_downstream_resume_stage: stage '{sid}' resume_stage '{resume_id}' must be downstream")
            elif stage_by_id[resume_id]["actor"] not in ("system", "shared"):
                failures.append(f"invalid_resume_actor: stage '{sid}' resume_stage '{resume_id}' must be system or shared")
            remaining_boundaries.append({
                "id": sid,
                "reason": reason or "unspecified",
                "resume_stage": resume_id or "missing",
            })

        if stage.get("options_present") is True:
            dims = stage.get("option_dimensions") or []
            if not dims:
                failures.append(f"missing_option_dimensions: stage '{sid}' has options_present=true without option_dimensions")
            if stage.get("uses_catalog") is True:
                cd = stage.get("catalog_dictionary")
                if not cd:
                    failures.append(f"missing_catalog_dictionary: stage '{sid}' has uses_catalog=true without catalog_dictionary")
                else:
                    if cd["lookup_mode"] != "deterministic_zero_token":
                        failures.append(f"invalid_lookup_mode: stage '{sid}' expected deterministic_zero_token, got '{cd['lookup_mode']}'")
                    if cd["unknown_behavior"] != "explicit_stop":
                        failures.append(f"invalid_unknown_behavior: stage '{sid}' expected explicit_stop, got '{cd['unknown_behavior']}'")

        for field in ("clarity_signal", "action_placed_here"):
            if RAW_LEAK_RE.search(stage[field]):
                failures.append(f"raw_placeholder_or_id_leak: stage '{sid}'.{field} contains TODO/UUID-like token")
        if "failure_recovery" in stage and RAW_LEAK_RE.search(stage["failure_recovery"]["plain_message"]):
            failures.append(f"raw_placeholder_or_id_leak: stage '{sid}'.failure_recovery.plain_message contains TODO/UUID-like token")

        if is_v3:
            fs = stage.get("feedback_sla")
            if fs is None:
                failures.append(
                    f"missing_feedback_sla: stage '{sid}' lacks immediate feedback contract; add feedback_sla (ack_signal, max_wait_sec, measured_wait_sec) [ref: EDs5n39sRFc]"
                )
            else:
                if not _is_substantive_text(fs.get("ack_signal")):
                    failures.append(
                        f"placeholder_ack_signal: stage '{sid}' feedback_sla.ack_signal is empty or placeholder; describe concrete immediate feedback [ref: EDs5n39sRFc]"
                    )
                raw_pause_reason = fs.get("intentional_pause_reason")
                has_valid_pause = _is_substantive_text(raw_pause_reason)
                if raw_pause_reason is not None and raw_pause_reason.strip() and not has_valid_pause:
                    failures.append(
                        f"placeholder_pause_reason: stage '{sid}' intentional_pause_reason is placeholder/too short; state concrete safety reason [ref: yHZaki7FxjU]"
                    )
                measured = fs.get("measured_wait_sec")
                wait_scope = fs.get("wait_scope", "ui_ack")
                if "progress_signal" in fs and not _is_substantive_text(fs.get("progress_signal")):
                    failures.append(
                        f"placeholder_progress_signal: stage '{sid}' feedback_sla.progress_signal is empty or placeholder"
                    )
                if wait_scope == "report_status":
                    if not _is_substantive_text(fs.get("status_signal")):
                        failures.append(
                            f"missing_status_signal: stage '{sid}' feedback_sla (report_status) requires substantive status_signal describing as-of date and fetch state"
                        )
                    fs_ev = fs.get("source_evidence")
                    if fs_ev is None:
                        failures.append(
                            f"self_declared_feel: stage '{sid}' feedback_sla (report_status) requires source_evidence pointing to a state JSON or execution log"
                        )
                    else:
                        ev_err = _verify_source_evidence(
                            fs_ev, root, f"stage '{sid}' feedback_sla",
                            manifest_path=manifest_path, explicit_root=explicit_root,
                        )
                        if ev_err:
                            failures.append(ev_err)
                elif measured is None:
                    failures.append(
                        f"unmeasured_wait: stage '{sid}' 実測なし。仮の数値を入れず実測ログか UI 反応計測を追加すること [ref: yu7BDkENnNM]"
                    )
                elif wait_scope == "job_elapsed":
                    if fs.get("progress_visible") is not True:
                        failures.append(
                            f"hidden_long_wait: stage '{sid}' (job_elapsed) waits {measured}s without progress_visible=true; show honest loading state [ref: PbK_j-Ot4qc]"
                        )
                    fs_ev = fs.get("source_evidence")
                    if fs_ev is None:
                        failures.append(
                            f"self_declared_feel: stage '{sid}' feedback_sla (job_elapsed) requires source_evidence"
                        )
                    else:
                        ev_err = _verify_source_evidence(
                            fs_ev, root, f"stage '{sid}' feedback_sla",
                            manifest_path=manifest_path, explicit_root=explicit_root,
                        )
                        if ev_err:
                            failures.append(ev_err)
                else:
                    if measured > fs["max_wait_sec"] and not has_valid_pause:
                        failures.append(
                            f"wait_exceeds_sla: stage '{sid}' measured_wait_sec ({measured}s) > max_wait_sec ({fs['max_wait_sec']}s); speed up or set substantive intentional_pause_reason [ref: yHZaki7FxjU]"
                        )
                    if measured > 3 and fs.get("progress_visible") is not True and not has_valid_pause:
                        failures.append(
                            f"hidden_long_wait: stage '{sid}' waits {measured}s without progress_visible=true; show honest loading state [ref: PbK_j-Ot4qc]"
                        )
                    fs_ev = fs.get("source_evidence")
                    if fs_ev is None:
                        failures.append(
                            f"self_declared_feel: stage '{sid}' feedback_sla (ui_ack) は UIソースではなく実測ログ・ベンチ結果・計測テストファイルと識別文字列（例: ack_ms や測定行）を source_evidence に指定すること"
                        )
                    else:
                        ev_err = _verify_source_evidence(
                            fs_ev, root, f"stage '{sid}' feedback_sla",
                            manifest_path=manifest_path, explicit_root=explicit_root,
                        )
                        if ev_err:
                            failures.append(ev_err)
            if stage.get("options_present") is True:
                sf = stage.get("selection_feel")
                if sf is None:
                    failures.append(
                        f"missing_selection_feel: stage '{sid}' has options_present=true without selection_feel; add inline_help_present/primary_emphasis/default_path_ready [ref: i74FMmw4Kgk]"
                    )
                else:
                    if sf.get("inline_help_present") is not True:
                        failures.append(
                            f"missing_inline_help: stage '{sid}' lacks 1-line plain help for options; set inline_help_present=true [ref: hICO4_Fp718]"
                        )
                    else:
                        sf_ev = sf.get("source_evidence")
                        if sf_ev is None:
                            failures.append(
                                f"self_declared_feel: stage '{sid}' selection_feel.inline_help_present=true requires source_evidence"
                            )
                        else:
                            ev_err = _verify_source_evidence(
                                sf_ev, root, f"stage '{sid}' selection_feel",
                                manifest_path=manifest_path, explicit_root=explicit_root,
                            )
                            if ev_err:
                                failures.append(ev_err)
                    if sf.get("primary_emphasis") is not True:
                        failures.append(
                            f"missing_primary_emphasis: stage '{sid}' lacks visual emphasis on primary action; set primary_emphasis=true [ref: An29jZOqyGY]"
                        )
                    if sf.get("default_path_ready") is not True:
                        failures.append(
                            f"missing_default_path: stage '{sid}' requires reading before acting; enable default_path_ready=true [ref: 6NpEbaU0S3s]"
                        )
            if phase in ("execute", "boundary") and "failure_recovery" in stage:
                rec = stage["failure_recovery"]
                has_retry = _is_substantive_text(rec.get("retry_action"))
                has_wait = _is_substantive_text(rec.get("wait_condition"))
                has_next_check = _is_substantive_text(rec.get("next_check"))
                if "retry_action" in rec and not has_retry:
                    failures.append(
                        f"placeholder_retry_action: stage '{sid}' failure_recovery.retry_action is empty or placeholder"
                    )
                if "wait_condition" in rec and not has_wait:
                    failures.append(
                        f"placeholder_wait_condition: stage '{sid}' failure_recovery.wait_condition is empty or placeholder"
                    )
                if "next_check" in rec and not has_next_check:
                    failures.append(
                        f"placeholder_next_check: stage '{sid}' failure_recovery.next_check is empty or placeholder"
                    )
                if not has_retry and not (has_wait and has_next_check):
                    if has_wait and not has_next_check:
                        failures.append(
                            f"missing_next_check: stage '{sid}' failure_recovery uses wait_condition without substantive next_check"
                        )
                    else:
                        failures.append(
                            f"missing_retry_action: stage '{sid}' failure_recovery lacks substantive retry_action or wait_condition+next_check [ref: xmQeUoKpTqg]"
                        )
                if rec.get("preserves_inputs") is not True and not _is_substantive_text(rec.get("reset_reason")):
                    failures.append(
                        f"inputs_not_preserved: stage '{sid}' resets inputs on retry without substantive safety reset_reason; set preserves_inputs=true or explain reset_reason [ref: xmQeUoKpTqg]"
                    )

        proof_ref = stage.get("proof_ref")
        if proof_ref is None:
            declared_only_stages.append(sid)
            failures.append(f"missing_proof_ref: stage '{sid}' has no proof_ref")
        else:
            ref = proof_ref["ref"]
            kind = proof_ref["kind"]
            claimed_proven = proof_ref["proven"]
            if kind == "transfer_kit":
                if root is None:
                    failures.append(f"unbacked_proof_claim: stage '{sid}' has no root to resolve '{ref}'")
                    declared_only_stages.append(sid)
                else:
                    resolved = _resolve_proof_path(ref, root)
                    if resolved is None:
                        return 2, {"error": f"proof_ref escapes root or is absolute: stage '{sid}' ref '{ref}'"}
                    if not resolved.is_file():
                        failures.append(f"missing_proof_file: stage '{sid}' transfer_kit '{ref}' does not exist")
                        declared_only_stages.append(sid)
                    else:
                        tk_script = Path(__file__).resolve().parent / "transfer_kit.py"
                        proc = subprocess.run(
                            [sys.executable, "-B", str(tk_script), "validate", "--manifest", str(resolved)],
                            text=True,
                            capture_output=True,
                            check=False,
                        )
                        if proc.returncode != 0:
                            failures.append(f"proof_verification_failed: stage '{sid}' transfer_kit '{ref}' exited {proc.returncode}")
                            declared_only_stages.append(sid)
                        else:
                            proven_stages.append(sid)
            else:
                stripped_ref = ref.strip() if isinstance(ref, str) else ""
                if not _is_substantive_text(stripped_ref):
                    failures.append(
                        f"placeholder_proof_ref: stage '{sid}' proof_ref.ref '{ref}' is placeholder or too short"
                    )
                    declared_only_stages.append(sid)
                else:
                    raw_argv = proof_ref.get("argv")
                    if raw_argv is not None:
                        argv = [sys.executable if part == "{python}" else part for part in raw_argv]
                    else:
                        tokens = shlex.split(stripped_ref, posix=True)
                        argv = [sys.executable if part == "{python}" else part for part in tokens]
                    timeout_s = proof_ref.get("timeout_seconds", 60)
                    cwd = root.resolve() if root is not None else Path.cwd()
                    if not argv:
                        failures.append(f"placeholder_proof_ref: stage '{sid}' empty command_test argv")
                        declared_only_stages.append(sid)
                    else:
                        try:
                            proc = subprocess.run(
                                argv,
                                cwd=str(cwd),
                                shell=False,
                                capture_output=True,
                                text=True,
                                timeout=timeout_s,
                                check=False,
                            )
                        except (OSError, subprocess.TimeoutExpired) as exc:
                            failures.append(f"proof_verification_failed: stage '{sid}' command_test '{ref}' failed to run: {exc}")
                            declared_only_stages.append(sid)
                        else:
                            if proc.returncode != 0:
                                failures.append(f"proof_verification_failed: stage '{sid}' command_test '{ref}' exited {proc.returncode}")
                                declared_only_stages.append(sid)
                            elif not claimed_proven:
                                declared_only_stages.append(sid)
                                failures.append(f"unproven_stage: stage '{sid}' proof_ref.proven is false")
                            else:
                                proven_stages.append(sid)

    # Feature placement & subtraction audit
    story_feature_hits: dict[str, list[dict[str, Any]]] = {sid: [] for sid in story_by_id}
    stage_feature_hits: dict[str, list[dict[str, Any]]] = {sid: [] for sid in stage_by_id}
    for feat in features:
        fid = feat["id"]
        placement = feat["placement"]
        if feat["stage_id"] not in stage_by_id:
            failures.append(f"unknown_stage_ref: feature '{fid}' references unknown stage '{feat['stage_id']}'")
        else:
            stage_feature_hits[feat["stage_id"]].append(feat)
        if placement != "remove":
            if not feat["story_ids"]:
                failures.append(f"orphan_feature: feature '{fid}' ({placement}) has no mapped user story")
            for ref in feat["story_ids"]:
                if ref not in story_by_id:
                    failures.append(f"unknown_story_ref: feature '{fid}' references unknown story '{ref}'")
                else:
                    story_feature_hits[ref].append(feat)

    # Primary story coverage & buried primary feature check
    for story in stories:
        if story["priority"] != "primary":
            continue
        sid = story["id"]
        mapped_stages = story_stage_hits[sid]
        mapped_features = story_feature_hits[sid]
        if not mapped_stages:
            failures.append(f"uncovered_primary_story: '{sid}' has zero mapped journey_stages")
        if not mapped_features:
            failures.append(f"unserved_primary_story: '{sid}' has zero non-remove features")
        for st in mapped_stages:
            if st["phase"] in ("choose", "execute"):
                active_feats = [
                    f for f in stage_feature_hits[st["id"]]
                    if f["placement"] != "remove" and sid in f["story_ids"]
                ]
                if active_feats and all(f["placement"] == "deferred_advanced" for f in active_feats):
                    failures.append(
                        f"buried_primary_feature: primary story '{sid}' stage '{st['id']}' ({st['phase']}) only has deferred_advanced features"
                    )

    # Anti-imagination real-use verification gate
    check_by_id = {c["id"]: c for c in checks}
    unverified_checks: list[str] = []
    for req in REQUIRED_CHECKS:
        if req not in check_by_id:
            failures.append(f"missing_validation_check: required check '{req}' is missing")
    for chk in checks:
        cid = chk["id"]
        status = chk["status"]
        evidence = chk["evidence"].strip()
        if status == "failed":
            failures.append(f"validation_check_failed: '{cid}' status=failed ({evidence or 'no evidence'})")
        elif status == "verified" and not _is_substantive_text(evidence):
            failures.append(f"unbacked_verified_claim: '{cid}' marked verified without substantive concrete evidence")
        elif status == "unverified":
            unverified_checks.append(cid)
            failures.append(f"unverified_real_use_check: '{cid}' is not verified in real use")

    report = {
        "schema": schema_ver,
        "status": "PASS" if not failures else "FAIL",
        "feel_checks": feel_status,
        "domain": manifest["domain"],
        "persona": manifest["persona"]["who"],
        "reusable_anchor": manifest.get("reusable_anchor"),
        "final_outcome": manifest["final_outcome"],
        "stories_total": len(stories),
        "primary_stories": sum(1 for s in stories if s["priority"] == "primary"),
        "stages_total": len(stages),
        "features_total": len(features),
        "features_removed": sum(1 for f in features if f["placement"] == "remove"),
        "total_eliminable_hassle": total_eliminable_hassle,
        "human_touchpoints_informational": human_touchpoints,
        "remaining_boundaries": remaining_boundaries,
        "trust_level": {
            "stages_proven": len(proven_stages),
            "stages_total": len(stages),
            "declared_only": len(declared_only_stages),
            "declared_only_stages": declared_only_stages,
        },
        "trust_partition": {
            "proven": list(proven_stages),
            "tested": [c["id"] for c in checks if c["status"] == "verified"],
            "trusted": [
                {"boundary": b["id"], "reason": b["reason"]}
                for b in remaining_boundaries
            ],
            "not_applicable": [],
        },
        "unverified_checks": unverified_checks,
        "warnings": warnings,
        "failures": failures,
    }
    return (0 if not failures else 1), report


def scaffold_template() -> dict[str, Any]:
    return {
        "schema": SCHEMA,
        "domain": "example-domain",
        "persona": {
            "who": "Goal-focused user who wants the outcome without learning tool internals",
            "mental_model": "Pick what fits my situation, confirm only real boundaries, let the system finish safely",
            "context": "Recurring workflow where clarity, trust, and zero busywork matter most",
        },
        "reusable_anchor": "pre-registered reusable base or defaults",
        "final_outcome": "completed and verified outcome ready for use",
        "user_stories": [
            {
                "id": "s1",
                "situation": "I need to finish this task right now in this exact context",
                "goal": "Select the best option and reach the final outcome effortlessly",
                "payoff": "Everything I need is right where I look, clearly explained, and handled end-to-end",
                "priority": "primary",
            }
        ],
        "journey_stages": [
            {
                "id": "st_trigger",
                "phase": "trigger",
                "story_ids": ["s1"],
                "user_intent": "Start from what I already have",
                "user_question": "Where do I begin?",
                "action_placed_here": "One clear entry using my saved base",
                "clarity_signal": "Shows the active base and expected final outcome in plain words",
                "delegation_guarantee": "No setup wizard or re-entering known info",
                "actor": "system",
                "hassle_eliminated": "Skipped manual project setup and repeated configuration",
                "eliminable_hassle": [],
                "feedback_sla": {
                    "ack_signal": "Active base and expected final outcome appear immediately",
                    "max_wait_sec": 0.5,
                    "source_evidence": {
                        "file": "TODO_measurement_log.txt",
                        "contains": "TODO_ack_ms",
                    },
                },
            },
            {
                "id": "st_choose",
                "phase": "choose",
                "story_ids": ["s1"],
                "user_intent": "Pick an option I can trust",
                "user_question": "Which option fits, what does it cost, and what happens next?",
                "action_placed_here": "Tiered comparison showing state, cost, and consequence upfront",
                "clarity_signal": "Plain labels distinguish ready vs auto-adapt and free vs paid",
                "delegation_guarantee": "Lookup uses a deterministic zero-token catalog and stops explicitly on unknown items",
                "actor": "shared",
                "hassle_eliminated": "Eliminated manual compatibility search and guesswork",
                "eliminable_hassle": [],
                "feedback_sla": {
                    "ack_signal": "Filtered options update immediately on click",
                    "max_wait_sec": 0.5,
                    "source_evidence": {
                        "file": "TODO_measurement_log.txt",
                        "contains": "TODO_ack_ms",
                    },
                },
                "selection_feel": {
                    "inline_help_present": True,
                    "primary_emphasis": True,
                    "default_path_ready": True,
                    "source_evidence": {
                        "file": "TODO_source_file.py",
                        "contains": "TODO_inline_help_marker",
                    },
                },
                "options_present": True,
                "option_dimensions": ["compatibility_or_state", "cost", "consequence"],
                "uses_catalog": True,
                "catalog_dictionary": {
                    "source": "versioned compatibility dictionary",
                    "distribution": "read-only distributed artifact",
                    "update_trigger": "catalog release",
                    "lookup_mode": "deterministic_zero_token",
                    "unknown_behavior": "explicit_stop",
                },
                "failure_recovery": {
                    "plain_message": "This item is not yet supported for your base.",
                    "safe_next_step": "Choose another compatible option or keep your current base untouched.",
                },
            },
            {
                "id": "st_boundary",
                "phase": "boundary",
                "story_ids": ["s1"],
                "user_intent": "Approve only the genuine external boundary",
                "user_question": "Why is my action needed here?",
                "action_placed_here": "Clear confirmation for payment or legal consent with automatic resume",
                "clarity_signal": "Shows exact cost or commitment before leaving and confirms resume target",
                "delegation_guarantee": "Resumes directly at st_execute without restarting from scratch",
                "actor": "human_boundary",
                "boundary_reason": "payment",
                "resume_stage": "st_execute",
                "hassle_eliminated": "No manual re-upload or starting over after approval",
                "eliminable_hassle": [],
                "feedback_sla": {
                    "ack_signal": "Exact cost/commitment and resume target show immediately",
                    "max_wait_sec": 0.5,
                    "intentional_pause_reason": "Human confirmation required before external payment",
                },
                "failure_recovery": {
                    "plain_message": "Payment was canceled; no changes were applied.",
                    "safe_next_step": "Retry payment when ready or pick a free option.",
                    "retry_action": "Re-open payment confirmation with current selection",
                    "preserves_inputs": True,
                },
            },
            {
                "id": "st_execute",
                "phase": "execute",
                "story_ids": ["s1"],
                "user_intent": "Let the system handle the tedious work safely",
                "user_question": "Is it running safely without me babysitting?",
                "action_placed_here": "Automatic progress and preflight status",
                "clarity_signal": "Plain status for adapt, preflight, and rollback safety",
                "delegation_guarantee": "Deterministic preflight checks run before final action with safe rollback",
                "actor": "system",
                "hassle_eliminated": "Eliminated unzipping, manual wiring, and retry babysitting",
                "eliminable_hassle": [],
                "feedback_sla": {
                    "ack_signal": "Progress indicator appears immediately when execution starts",
                    "max_wait_sec": 2.0,
                    "progress_visible": True,
                },
                "failure_recovery": {
                    "plain_message": "Preflight found an issue and rolled back cleanly.",
                    "safe_next_step": "Inspect the single plain reason shown or switch to a ready option.",
                    "retry_action": "Re-run preflight with preserved selection",
                    "preserves_inputs": True,
                },
            },
            {
                "id": "st_outcome",
                "phase": "outcome",
                "story_ids": ["s1"],
                "user_intent": "Confirm the job is truly done",
                "user_question": "Can I use the result right now?",
                "action_placed_here": "Clear completion summary with verified status and next option",
                "clarity_signal": "Separates verified results from anything still unverified",
                "delegation_guarantee": "Delivers the final usable artifact, not a half-way draft",
                "actor": "system",
                "hassle_eliminated": "No manual final packaging or checklist hunting",
                "eliminable_hassle": [],
                "feedback_sla": {
                    "ack_signal": "Completion summary separates verified vs unverified results",
                    "max_wait_sec": 0.5,
                },
            },
        ],
        "features": [
            {
                "id": "f_catalog",
                "name": "Tiered compatibility & cost picker",
                "story_ids": ["s1"],
                "stage_id": "st_choose",
                "placement": "inline_primary",
            },
            {
                "id": "f_auto_exec",
                "name": "One-shot auto-adapt, preflight, and finish",
                "story_ids": ["s1"],
                "stage_id": "st_execute",
                "placement": "inline_primary",
            },
            {
                "id": "f_advanced",
                "name": "Advanced override parameters",
                "story_ids": ["s1"],
                "stage_id": "st_execute",
                "placement": "deferred_advanced",
            },
        ],
        "validation_checks": [
            {"id": "happy_path", "status": "unverified", "evidence": ""},
            {"id": "first_timer_clarity", "status": "unverified", "evidence": ""},
            {"id": "failure_recovery", "status": "unverified", "evidence": ""},
        ],
    }


def _print_report(report: dict[str, Any]) -> None:
    tp = report.get("trust_partition", {})
    tp_line = (
        f"TRUST PARTITION: proven={len(tp.get('proven', []))}, "
        f"tested={len(tp.get('tested', []))}, "
        f"trusted={len(tp.get('trusted', []))}, "
        f"not_applicable={len(tp.get('not_applicable', []))}"
    )
    if report["status"] == "PASS":
        trust = report["trust_level"]
        note = f" [NOTE: {report['feel_checks']}]" if report.get("feel_checks") != "verified_required" else ""
        print(f"OK: {report['domain']} ({trust['stages_proven']}/{trust['stages_total']} proven){note}")
        print(tp_line)
        return
    print(f"FAIL: {report['domain']} ({len(report['failures'])} issue(s))")
    print(tp_line)
    for failure in report["failures"]:
        print(f"  FAIL: {failure}")


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(
        description="Customer journey, user story, placement, delegation & zero-hassle UX checker (0-token, stdlib only)."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    scaffold_p = subparsers.add_parser("scaffold", help="Emit a minimal starter v3 manifest JSON")
    scaffold_p.add_argument("--output", help="Optional output file path (defaults to stdout)")

    validate_p = subparsers.add_parser("validate", help="Validate a UX journey v3 (or legacy v2) manifest JSON")
    validate_p.add_argument("manifest", help="Path to manifest JSON file")
    validate_p.add_argument("--root", help="Base directory for resolving proof_ref paths (defaults to manifest parent)")
    validate_p.add_argument("--verify-proofs", action="store_true", help="Compatibility alias; proof verification always runs")
    validate_p.add_argument("--require-feel", action="store_true", help="Compatibility alias; v3 feel checks are always required")
    validate_p.add_argument("--json", action="store_true", help="Output structured JSON report")

    args = parser.parse_args(argv)

    if args.command == "scaffold":
        payload = json.dumps(scaffold_template(), indent=2, ensure_ascii=False) + "\n"
        if args.output:
            Path(args.output).write_text(payload, encoding="utf-8")
        else:
            sys.stdout.write(payload)
        return 0

    manifest_path = Path(args.manifest)
    if not manifest_path.is_file():
        print(f"[ERROR] manifest file not found: {manifest_path}", file=sys.stderr)
        return 2
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"), parse_constant=_reject_non_finite)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        print(f"[ERROR] failed to parse JSON: {exc}", file=sys.stderr)
        return 2

    input_errors, valid_manifest = _validate_structure(raw)
    if input_errors or valid_manifest is None:
        for err in input_errors:
            print(f"[ERROR] {err}", file=sys.stderr)
        return 2

    explicit_root = bool(args.root)
    proof_root = Path(args.root) if explicit_root else manifest_path.parent
    code, report = evaluate_manifest(
        valid_manifest,
        root=proof_root,
        manifest_path=manifest_path,
        explicit_root=explicit_root,
        verify_proofs=True,
        require_feel=True,
    )
    if code == 2 and "error" in report:
        print(f"[ERROR] {report['error']}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        _print_report(report)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
