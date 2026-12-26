#!/usr/bin/env python3
"""転用キットの契約検証と雛形生成（標準ライブラリのみ、決定的）。

転用キットは、現場で得た再現可能な知見を「実行できる証拠」として移す単位:
  - transfer-kit.json: 来歴、機械ゲート、人間確認ゲート、既存手順の変更/廃止
  - machine gate: 正例・負例・エラー入力のフィクスチャに対する終了コードと出力の期待
  - human gate: 機械では確定できない確認手順・結果表・停止条件のブリーフ

終了コード: 0 = 合格、1 = 契約またはゲート失敗、2 = 使い方・対象パスのエラー。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any

SCHEMA = "kafstyler-transfer-kit/v1"
MANIFEST_NAME = "transfer-kit.json"
PLACEHOLDERS = {"kit", "fixture", "python"}
PLACEHOLDER_RE = re.compile(r"\{([^{}]*)\}")
UNFINISHED_RE = re.compile(r"\b(?:TODO|TBD|FIXME|PLACEHOLDER)\b", re.IGNORECASE)
UNREASONED_TRUST_RE = re.compile(r"\b(?:TODO|TBD|FIXME|PLACEHOLDER|ASSUME|ADMIT)\b", re.IGNORECASE)
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$")
LIST_ITEM_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+\S")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
TABLE_SEPARATOR_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$")

HUMAN_SECTIONS = ("prerequisites", "procedure", "unprovable", "result_record", "stop_conditions")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_text(value: Any, minimum: int = 8) -> bool:
    if not isinstance(value, str):
        return False
    text = value.strip()
    return len(text) >= minimum and not UNFINISHED_RE.search(text)


def _check_keys(obj: Any, path: str, required: tuple[str, ...], optional: tuple[str, ...], errors: list[str]) -> bool:
    if not isinstance(obj, dict):
        errors.append(f"{path}: expected object")
        return False
    for key in required:
        if key not in obj:
            errors.append(f"{path}.{key}: missing required field")
    for key in obj:
        if key not in required and key not in optional:
            errors.append(f"{path}.{key}: unknown field")
    return True


def _error_text(value: Any, path: str, errors: list[str], minimum: int = 8) -> None:
    if not _is_text(value, minimum):
        errors.append(f"{path}: must be non-placeholder text of at least {minimum} characters")


def _check_string_list(value: Any, path: str, errors: list[str], *, nonempty: bool) -> None:
    if not isinstance(value, list):
        errors.append(f"{path}: expected list of strings")
        return
    if nonempty and not value:
        errors.append(f"{path}: must contain at least one item")
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item.strip() or UNFINISHED_RE.search(item):
            errors.append(f"{path}[{index}]: must be non-placeholder text")


def _relative_file(root: Path, value: Any, path: str, errors: list[str], *, kind: str = "file") -> Path | None:
    if not isinstance(value, str) or not value.strip() or UNFINISHED_RE.search(value):
        errors.append(f"{path}: must be a relative path inside the kit")
        return None
    relative = Path(value)
    if relative.is_absolute() or relative.anchor:
        errors.append(f"{path}: path must be relative to the kit root: {value}")
        return None
    resolved = (root / relative).resolve()
    try:
        resolved.relative_to(root.resolve())
    except ValueError:
        errors.append(f"{path}: path escapes the kit root: {value}")
        return None
    if kind == "file" and not resolved.is_file():
        errors.append(f"{path}: referenced file does not exist: {value}")
        return None
    if kind == "any" and not resolved.exists():
        errors.append(f"{path}: referenced path does not exist: {value}")
        return None
    return resolved


def _check_placeholders(value: str, path: str, errors: list[str]) -> None:
    for match in PLACEHOLDER_RE.finditer(value):
        name = match.group(1)
        if name not in PLACEHOLDERS:
            errors.append(f"{path}: unknown placeholder '{{{name}}}' (allowed: kit, fixture, python)")


def _validate_provenance(manifest: dict[str, Any], root: Path, errors: list[str]) -> None:
    provenance = manifest.get("provenance")
    if not _check_keys(provenance, "provenance", ("source_case", "evidence"), ("target_hashes",), errors):
        return
    _error_text(provenance.get("source_case"), "provenance.source_case", errors, 20)
    if "target_hashes" in provenance:
        _validate_target_hashes(provenance.get("target_hashes"), "provenance.target_hashes", root, errors)
    evidence = provenance.get("evidence")
    if not isinstance(evidence, list) or not evidence:
        errors.append("provenance.evidence: must be a non-empty list")
        return
    seen: set[str] = set()
    for index, entry in enumerate(evidence):
        base = f"provenance.evidence[{index}]"
        if not _check_keys(entry, base, ("id", "path", "sha256", "summary"), (), errors):
            continue
        identifier = entry.get("id")
        if not isinstance(identifier, str) or not SLUG_RE.match(identifier):
            errors.append(f"{base}.id: must match {SLUG_RE.pattern}")
        elif identifier in seen:
            errors.append(f"{base}.id: duplicate evidence id: {identifier}")
        else:
            seen.add(identifier)
        resolved = _relative_file(root, entry.get("path"), f"{base}.path", errors)
        digest = entry.get("sha256")
        if not isinstance(digest, str) or not SHA256_RE.match(digest):
            errors.append(f"{base}.sha256: expected 64 lowercase hex characters")
        elif resolved is not None and _sha256_file(resolved) != digest:
            errors.append(f"{base}.sha256: does not match evidence file {entry.get('path')}")
        _error_text(entry.get("summary"), f"{base}.summary", errors, 12)


def _validate_target_hashes(target_hashes: Any, path: str, root: Path, errors: list[str]) -> None:
    if not isinstance(target_hashes, list) or not target_hashes:
        errors.append(f"{path}: must be a non-empty list")
        return
    for index, entry in enumerate(target_hashes):
        base = f"{path}[{index}]"
        if not _check_keys(entry, base, ("path", "sha256"), (), errors):
            continue
        resolved = _relative_file(root, entry.get("path"), f"{base}.path", errors)
        digest = entry.get("sha256")
        if not isinstance(digest, str) or not SHA256_RE.match(digest):
            errors.append(f"{base}.sha256: expected 64 lowercase hex characters")
        elif resolved is not None and _sha256_file(resolved) != digest:
            errors.append(f"{base}.sha256: stale artifact hash does not match {entry.get('path')}")


def _validate_reason_entries(entries: Any, path: str, errors: list[str], *, required_keys: tuple[str, ...]) -> None:
    if not isinstance(entries, list):
        errors.append(f"{path}: expected list")
        return
    for index, entry in enumerate(entries):
        base = f"{path}[{index}]"
        if not _check_keys(entry, base, required_keys, (), errors):
            continue
        for key in required_keys:
            val = entry.get(key)
            if not isinstance(val, str) or len(val.strip()) < 8 or UNREASONED_TRUST_RE.search(val):
                errors.append(f"{base}.{key}: must be concrete non-placeholder text without TODO/TBD/FIXME/assume/admit")


def _validate_machine_gate(manifest: dict[str, Any], root: Path, errors: list[str]) -> None:
    gate = manifest.get("machine_gate")
    keys = ("entry", "command", "timeout_seconds", "exit_codes", "cases")
    if not _check_keys(gate, "machine_gate", keys, ("falsify_probes",), errors):
        return
    entry = _relative_file(root, gate.get("entry"), "machine_gate.entry", errors)
    command = gate.get("command")
    if not isinstance(command, list) or not command or not all(isinstance(part, str) and part.strip() for part in command):
        errors.append("machine_gate.command: must be a non-empty list of non-empty strings")
    else:
        for index, part in enumerate(command):
            _check_placeholders(part, f"machine_gate.command[{index}]", errors)
        expected_entry = "{kit}/" + str(gate.get("entry", "")).replace("\\", "/")
        if expected_entry not in [part.replace("\\", "/") for part in command]:
            errors.append(f"machine_gate.command: must contain '{expected_entry}'")
    timeout = gate.get("timeout_seconds")
    if isinstance(timeout, bool) or not isinstance(timeout, int) or not 1 <= timeout <= 3600:
        errors.append("machine_gate.timeout_seconds: expected integer between 1 and 3600")
    codes = gate.get("exit_codes")
    if _check_keys(codes, "machine_gate.exit_codes", ("pass", "fail", "error"), (), errors):
        values = {}
        for name in ("pass", "fail", "error"):
            code = codes.get(name)
            if isinstance(code, bool) or not isinstance(code, int) or not 0 <= code <= 255:
                errors.append(f"machine_gate.exit_codes.{name}: expected integer 0..255")
            else:
                values[name] = code
        if len(set(values.values())) != len(values):
            errors.append("machine_gate.exit_codes: pass, fail, and error must be distinct")
        if values.get("pass") != 0:
            errors.append("machine_gate.exit_codes.pass: must be 0")
        for name in ("fail", "error"):
            if name in values and values[name] == 0:
                errors.append(f"machine_gate.exit_codes.{name}: must be non-zero")
    cases = gate.get("cases")
    if not isinstance(cases, list):
        errors.append("machine_gate.cases: expected list")
        return
    seen_ids: set[str] = set()
    seen_trial_ids: set[str] = set()
    kinds = {"positive": 0, "negative": 0, "error": 0}
    rule_kinds: dict[str, set[str]] = {}
    pass_code = codes.get("pass") if isinstance(codes, dict) else 0
    fail_code = codes.get("fail") if isinstance(codes, dict) else 1
    error_code = codes.get("error") if isinstance(codes, dict) else 2
    expected_by_kind = {
        "positive": ("pass", pass_code),
        "negative": ("fail", fail_code),
        "error": ("error", error_code),
    }
    for index, case in enumerate(cases):
        base = f"machine_gate.cases[{index}]"
        required = ("id", "kind", "fixture", "expect_exit", "expect_contains")
        if not _check_keys(case, base, required, ("args", "expect_not_contains", "rule_id", "trial_id"), errors):
            continue
        identifier = case.get("id")
        if not isinstance(identifier, str) or not SLUG_RE.match(identifier):
            errors.append(f"{base}.id: must match {SLUG_RE.pattern}")
        elif identifier in seen_ids:
            errors.append(f"{base}.id: duplicate case id: {identifier}")
        else:
            seen_ids.add(identifier)
        kind = case.get("kind")
        if kind not in kinds:
            errors.append(f"{base}.kind: expected 'positive', 'negative', or 'error'")
        else:
            kinds[kind] += 1
        rule_id = case.get("rule_id")
        if rule_id is not None:
            if not isinstance(rule_id, str) or not SLUG_RE.match(rule_id):
                errors.append(f"{base}.rule_id: must match {SLUG_RE.pattern}")
            elif kind in kinds:
                rule_kinds.setdefault(rule_id, set()).add(kind)
        trial_id = case.get("trial_id")
        if trial_id is not None:
            if not isinstance(trial_id, str) or not SLUG_RE.match(trial_id):
                errors.append(f"{base}.trial_id: must match {SLUG_RE.pattern}")
            elif trial_id in seen_trial_ids:
                errors.append(f"{base}.trial_id: duplicate trial id: {trial_id}")
            else:
                seen_trial_ids.add(trial_id)
        _relative_file(root, case.get("fixture"), f"{base}.fixture", errors, kind="any")
        args = case.get("args", [])
        if not isinstance(args, list) or not all(isinstance(arg, str) for arg in args):
            errors.append(f"{base}.args: expected list of strings")
        else:
            for arg_index, arg in enumerate(args):
                _check_placeholders(arg, f"{base}.args[{arg_index}]", errors)
        expected_exit = case.get("expect_exit")
        if isinstance(expected_exit, bool) or not isinstance(expected_exit, int):
            errors.append(f"{base}.expect_exit: expected integer")
        elif kind in expected_by_kind:
            code_name, expected_code = expected_by_kind[kind]
            if isinstance(expected_code, int) and not isinstance(expected_code, bool) and expected_exit != expected_code:
                errors.append(f"{base}.expect_exit: {kind} case must expect {code_name} exit {expected_code}, got {expected_exit}")
        _check_string_list(case.get("expect_contains"), f"{base}.expect_contains", errors, nonempty=True)
        if "expect_not_contains" in case:
            _check_string_list(case.get("expect_not_contains"), f"{base}.expect_not_contains", errors, nonempty=False)
    if kinds["positive"] == 0:
        errors.append("machine_gate.cases: must include at least one positive case")
    if kinds["negative"] == 0:
        errors.append("machine_gate.cases: must include at least one negative case")
    if rule_kinds:
        for rule_id, present_kinds in sorted(rule_kinds.items()):
            if ("negative" in present_kinds or "error" in present_kinds) and "positive" not in present_kinds:
                errors.append(f"machine_gate.cases: rule_id '{rule_id}' has negative/error case(s) without a paired positive case")
    if "falsify_probes" in gate:
        probes = gate.get("falsify_probes")
        if not isinstance(probes, list) or not probes:
            errors.append("machine_gate.falsify_probes: must be a non-empty list")
        else:
            for idx, probe in enumerate(probes):
                pbase = f"machine_gate.falsify_probes[{idx}]"
                if not _check_keys(probe, pbase, ("id", "command", "fixture"), ("args",), errors):
                    continue
                if not isinstance(probe.get("id"), str) or not SLUG_RE.match(probe["id"]):
                    errors.append(f"{pbase}.id: must match {SLUG_RE.pattern}")
                cmd = probe.get("command")
                if not isinstance(cmd, list) or not cmd or not all(isinstance(p, str) and p.strip() for p in cmd):
                    errors.append(f"{pbase}.command: must be a non-empty list of strings")
                else:
                    for pi, part in enumerate(cmd):
                        _check_placeholders(part, f"{pbase}.command[{pi}]", errors)
                _relative_file(root, probe.get("fixture"), f"{pbase}.fixture", errors, kind="any")
                pargs = probe.get("args", [])
                if not isinstance(pargs, list) or not all(isinstance(a, str) for a in pargs):
                    errors.append(f"{pbase}.args: expected list of strings")


def _markdown_sections(text: str) -> list[tuple[int, str, int]]:
    headings: list[tuple[int, str, int]] = []
    for index, line in enumerate(text.splitlines()):
        match = HEADING_RE.match(line)
        if match:
            headings.append((len(match.group(1)), match.group(2).strip(), index))
    return headings


def _section_body(lines: list[str], headings: list[tuple[int, str, int]], target: tuple[int, str, int]) -> str:
    level, _, start = target
    end = len(lines)
    for other_level, _, other_start in headings:
        if other_start > start and other_level <= level:
            end = other_start
            break
    return "\n".join(lines[start + 1:end])


def _has_markdown_table(body: str) -> bool:
    rows = [line for line in body.splitlines() if line.strip()]
    for index in range(1, len(rows) - 1):
        if "|" in rows[index - 1] and TABLE_SEPARATOR_RE.match(rows[index]) and "|" in rows[index + 1]:
            return True
    return False


def _validate_human_gate(manifest: dict[str, Any], root: Path, errors: list[str]) -> None:
    gate = manifest.get("human_gate")
    if not _check_keys(gate, "human_gate", ("brief", "sections"), ("reason", "boundary"), errors):
        return
    if "reason" in gate:
        val = gate.get("reason")
        if not isinstance(val, str) or len(val.strip()) < 8 or UNREASONED_TRUST_RE.search(val):
            errors.append("human_gate.reason: must be concrete non-placeholder text without TODO/TBD/FIXME/assume/admit")
    if "boundary" in gate:
        val = gate.get("boundary")
        if not isinstance(val, str) or len(val.strip()) < 3 or UNREASONED_TRUST_RE.search(val):
            errors.append("human_gate.boundary: must be concrete non-placeholder text without TODO/TBD/FIXME/assume/admit")
    brief_path = _relative_file(root, gate.get("brief"), "human_gate.brief", errors)
    sections = gate.get("sections")
    mappings: dict[str, str] = {}
    if _check_keys(sections, "human_gate.sections", HUMAN_SECTIONS, (), errors):
        for key in HUMAN_SECTIONS:
            value = sections.get(key)
            if not isinstance(value, str) or not value.strip() or UNFINISHED_RE.search(value):
                errors.append(f"human_gate.sections.{key}: must name a real heading in the brief")
            else:
                mappings[key] = value.strip()
    if brief_path is None or not mappings:
        return
    try:
        text = brief_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        errors.append(f"human_gate.brief: cannot read {gate.get('brief')} as UTF-8: {error}")
        return
    if UNFINISHED_RE.search(text):
        errors.append(f"human_gate.brief: contains unfinished placeholder marker in {gate.get('brief')}")
    if not text.strip():
        errors.append("human_gate.brief: brief is empty")
        return
    lines = text.splitlines()
    headings = _markdown_sections(text)
    minimum_items = {"prerequisites": 2, "procedure": 3, "unprovable": 2, "stop_conditions": 1}
    for key, title in mappings.items():
        matches = [heading for heading in headings if heading[1] == title]
        if not matches:
            errors.append(f"human_gate.sections.{key}: heading '{title}' not found in {gate.get('brief')}")
            continue
        body = _section_body(lines, headings, matches[0])
        if not body.strip():
            errors.append(f"human_gate.sections.{key}: section '{title}' is empty")
            continue
        if key == "result_record":
            if not _has_markdown_table(body):
                errors.append(f"human_gate.sections.{key}: section '{title}' must contain a Markdown result table")
            continue
        item_count = sum(1 for line in body.splitlines() if LIST_ITEM_RE.match(line))
        if item_count < minimum_items[key]:
            errors.append(
                f"human_gate.sections.{key}: section '{title}' needs at least {minimum_items[key]} list/step items, found {item_count}"
            )


def _validate_workflow_changes(manifest: dict[str, Any], errors: list[str]) -> None:
    changes = manifest.get("workflow_changes")
    if not isinstance(changes, list) or not changes:
        errors.append("workflow_changes: must be a non-empty list of change/retire decisions")
        return
    for index, entry in enumerate(changes):
        base = f"workflow_changes[{index}]"
        if not _check_keys(entry, base, ("action", "step", "reason"), ("change",), errors):
            continue
        action = entry.get("action")
        if action not in ("change", "retire"):
            errors.append(f"{base}.action: expected 'change' or 'retire'")
        _error_text(entry.get("step"), f"{base}.step", errors)
        _error_text(entry.get("reason"), f"{base}.reason", errors)
        if action == "change":
            _error_text(entry.get("change"), f"{base}.change", errors)
        elif action == "retire" and "change" in entry:
            errors.append(f"{base}.change: must be omitted when action is 'retire'")


def validate_contract(manifest: Any, root: Path) -> list[str]:
    errors: list[str] = []
    if not isinstance(manifest, dict):
        return ["manifest: root must be a JSON object"]
    required = ("schema", "kit", "domain", "title", "purpose", "provenance", "machine_gate", "human_gate", "workflow_changes")
    if not _check_keys(manifest, "manifest", required, ("trusted", "not_applicable"), errors):
        return errors
    if manifest.get("schema") != SCHEMA:
        errors.append(f"schema: expected '{SCHEMA}'")
    for key, minimum in (("kit", 3), ("domain", 3)):
        value = manifest.get(key)
        if not isinstance(value, str) or not SLUG_RE.match(value):
            errors.append(f"{key}: must match {SLUG_RE.pattern}")
    _error_text(manifest.get("title"), "title", errors)
    _error_text(manifest.get("purpose"), "purpose", errors, 20)
    _validate_provenance(manifest, root, errors)
    _validate_machine_gate(manifest, root, errors)
    _validate_human_gate(manifest, root, errors)
    _validate_workflow_changes(manifest, errors)
    if "trusted" in manifest:
        _validate_reason_entries(manifest.get("trusted"), "trusted", errors, required_keys=("boundary", "reason"))
    if "not_applicable" in manifest:
        _validate_reason_entries(manifest.get("not_applicable"), "not_applicable", errors, required_keys=("scope", "reason"))
    return errors


def _substitute(text: str, mapping: dict[str, str]) -> str:
    return PLACEHOLDER_RE.sub(lambda match: mapping[match.group(1)], text)


def execute_cases(manifest: dict[str, Any], root: Path) -> tuple[list[dict[str, Any]], list[str]]:
    gate = manifest["machine_gate"]
    timeout = gate["timeout_seconds"]
    results: list[dict[str, Any]] = []
    failures: list[str] = []
    env = os.environ.copy()
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")
    for case in gate["cases"]:
        fixture = (root / case["fixture"]).resolve()
        mapping = {"kit": str(root.resolve()), "fixture": str(fixture), "python": sys.executable}
        command = [_substitute(part, mapping) for part in gate["command"]]
        command.extend(_substitute(arg, mapping) for arg in case.get("args", []))
        expected = case["expect_exit"]
        result: dict[str, Any] = {
            "id": case["id"], "kind": case["kind"], "passed": False,
            "expected_exit": expected, "actual_exit": None,
            "missing": [], "forbidden": [],
        }
        try:
            proc = subprocess.run(
                command, cwd=root.resolve(), env=env, capture_output=True,
                timeout=timeout, shell=False, check=False,
            )
        except subprocess.TimeoutExpired:
            result["error"] = f"timed out after {timeout} seconds"
        except OSError as error:
            result["error"] = f"could not execute gate: {error}"
        else:
            output = proc.stdout.decode("utf-8", errors="replace") + proc.stderr.decode("utf-8", errors="replace")
            result["actual_exit"] = proc.returncode
            result["missing"] = [needle for needle in case["expect_contains"] if needle not in output]
            result["forbidden"] = [needle for needle in case.get("expect_not_contains", []) if needle in output]
            result["passed"] = (
                proc.returncode == expected and not result["missing"] and not result["forbidden"]
            )
        results.append(result)
        if not result["passed"]:
            if "error" in result:
                detail = result["error"]
            else:
                reasons = []
                if result["actual_exit"] != expected:
                    reasons.append(f"exit {result['actual_exit']} != expected {expected}")
                if result["missing"]:
                    reasons.append(f"missing output: {result['missing']}")
                if result["forbidden"]:
                    reasons.append(f"forbidden output present: {result['forbidden']}")
                detail = "; ".join(reasons)
            failures.append(f"case {case['id']}: {detail}")
    return results, failures


def _execute_falsify_probes(manifest: dict[str, Any], root: Path) -> tuple[list[dict[str, Any]], list[str]]:
    gate = manifest["machine_gate"]
    probes = gate.get("falsify_probes", [])
    if not probes:
        return [], []
    timeout = gate["timeout_seconds"]
    results: list[dict[str, Any]] = []
    failures: list[str] = []
    env = os.environ.copy()
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")
    for probe in probes:
        fixture = (root / probe["fixture"]).resolve()
        mapping = {"kit": str(root.resolve()), "fixture": str(fixture), "python": sys.executable}
        command = [_substitute(part, mapping) for part in probe["command"]]
        command.extend(_substitute(arg, mapping) for arg in probe.get("args", []))
        result: dict[str, Any] = {"id": probe["id"], "passed": False, "actual_exit": None}
        try:
            proc = subprocess.run(
                command, cwd=root.resolve(), env=env, capture_output=True,
                timeout=timeout, shell=False, check=False,
            )
        except subprocess.TimeoutExpired:
            result["error"] = f"timed out after {timeout} seconds"
        except OSError as error:
            result["error"] = f"could not execute falsify probe: {error}"
        else:
            result["actual_exit"] = proc.returncode
            result["passed"] = proc.returncode != 0
        results.append(result)
        if not result["passed"]:
            detail = result.get("error", f"expected non-zero exit against broken baseline, got {result['actual_exit']}")
            failures.append(f"falsify_probe {probe['id']}: {detail}")
    return results, failures


def _build_trust_partition(manifest: dict[str, Any], results: list[dict[str, Any]], probe_results: list[dict[str, Any]]) -> dict[str, Any]:
    cases_by_id = {c["id"]: c for c in manifest["machine_gate"]["cases"]}
    rule_kinds: dict[str, set[str]] = {}
    for case in manifest["machine_gate"]["cases"]:
        rid = case.get("rule_id")
        if rid:
            rule_kinds.setdefault(rid, set()).add(case["kind"])
    paired_rules = {rid for rid, ks in rule_kinds.items() if "positive" in ks and ("negative" in ks or "error" in ks)}
    proven: list[str] = []
    tested: list[str] = []
    for res in results:
        if not res.get("passed"):
            continue
        case = cases_by_id.get(res["id"], {})
        rid = case.get("rule_id")
        if rid and rid in paired_rules:
            proven.append(res["id"])
        else:
            tested.append(res["id"])
    for pr in probe_results:
        if pr.get("passed"):
            proven.append(f"falsify:{pr['id']}")
    trusted: list[dict[str, str]] = []
    hg = manifest.get("human_gate", {})
    if isinstance(hg, dict) and hg.get("brief"):
        trusted.append({
            "boundary": hg.get("boundary", "human_gate"),
            "reason": hg.get("reason", f"manual human verification brief: {hg['brief']}"),
        })
    for entry in manifest.get("trusted", []):
        trusted.append({"boundary": entry["boundary"], "reason": entry["reason"]})
    not_applicable = [
        {"scope": entry["scope"], "reason": entry["reason"]}
        for entry in manifest.get("not_applicable", [])
    ]
    return {
        "proven": proven,
        "tested": tested,
        "trusted": trusted,
        "not_applicable": not_applicable,
    }


def validate_kit(manifest_path: Path, root: Path, *, execute: bool = True) -> dict[str, Any]:
    report: dict[str, Any] = {
        "status": "fail", "manifest": str(manifest_path), "root": str(root),
        "errors": [], "cases": [], "falsify_probes": [],
        "contract_valid": False, "executed": False,
        "trust_partition": {"proven": [], "tested": [], "trusted": [], "not_applicable": []},
    }
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except OSError as error:
        report["errors"].append(f"manifest: cannot read {manifest_path}: {error}")
        return report
    except json.JSONDecodeError as error:
        report["errors"].append(f"manifest: invalid JSON: {error}")
        return report
    except UnicodeError as error:
        report["errors"].append(f"manifest: not valid UTF-8: {error}")
        return report
    errors = validate_contract(manifest, root)
    report["errors"] = errors
    report["contract_valid"] = not errors
    if errors:
        return report
    gate = manifest["machine_gate"]
    error_cases = sum(1 for case in gate["cases"] if case["kind"] == "error")
    summary = {
        "positive": sum(1 for case in gate["cases"] if case["kind"] == "positive"),
        "negative": sum(1 for case in gate["cases"] if case["kind"] == "negative"),
    }
    if error_cases:
        summary["error"] = error_cases
    summary["evidence"] = len(manifest["provenance"]["evidence"])
    summary["workflow_changes"] = len(manifest["workflow_changes"])
    report["summary"] = summary
    if execute:
        results, failures = execute_cases(manifest, root)
        probe_results, probe_failures = _execute_falsify_probes(manifest, root)
        report["cases"] = results
        report["falsify_probes"] = probe_results
        report["errors"].extend(failures)
        report["errors"].extend(probe_failures)
        report["executed"] = True
        report["trust_partition"] = _build_trust_partition(manifest, results, probe_results)
    else:
        report["trust_partition"] = _build_trust_partition(manifest, [], [])
    report["status"] = "pass" if not report["errors"] else "fail"
    return report


SCAFFOLD_GATE = '''#!/usr/bin/env python3
"""TODO: deterministic machine gate. Exit 0 pass, 1 blocking failure, 2 usage/error."""
raise SystemExit(2)
'''

SCAFFOLD_BRIEF = '''# TODO: human verification brief

対象: TODO: kit, real target, and version or build under test

## 前提

- TODO: machine gate passed with its pass exit code on the exact output being verified.
- TODO: real device, account, build, and environment required before checking.

## 確認手順

### 1. TODO: scenario

1. TODO: exact operation a human performs.
2. TODO: exact observation and what counts as pass.
3. TODO: what evidence to capture.

## この確認でしか確定できない失敗

- TODO: failure only observable in real use.
- TODO: failure that preview or machine checks cannot prove.

## 結果表

| # | 項目 | 期待結果 | 実測 | 合否 | 証跡 |
|---|------|----------|------|------|------|
| 1 | TODO | TODO | | | |

## 停止条件と報告

- TODO: stop condition when the real-use gate fails.
- TODO: evidence and identifiers returned with the result.
'''


def _scaffold_manifest(kit: str, domain: str, title: str, gate_hash: str) -> dict[str, Any]:
    return {
        "schema": SCHEMA,
        "kit": kit,
        "domain": domain,
        "title": title,
        "purpose": "TODO: transferable failure pattern this kit prevents and proves",
        "provenance": {
            "source_case": "TODO: field case, observed failure, and proven machine/human result",
            "evidence": [
                {"id": "gate-stub", "path": "check.py", "sha256": gate_hash,
                 "summary": "TODO: what this evidence proves"},
            ],
        },
        "machine_gate": {
            "entry": "check.py",
            "command": ["{python}", "{kit}/check.py", "{fixture}"],
            "timeout_seconds": 60,
            "exit_codes": {"pass": 0, "fail": 1, "error": 2},
            "cases": [
                {"id": "positive-basic", "rule_id": "core-rule", "kind": "positive", "fixture": "fixtures/positive",
                 "args": [], "expect_exit": 0, "expect_contains": ["TODO: expected pass output"],
                 "expect_not_contains": []},
                {"id": "negative-basic", "rule_id": "core-rule", "kind": "negative", "fixture": "fixtures/negative",
                 "args": [], "expect_exit": 1, "expect_contains": ["TODO: expected failure output"]},
                {"id": "error-basic", "rule_id": "core-rule", "kind": "error", "fixture": "fixtures/error",
                 "args": [], "expect_exit": 2, "expect_contains": ["TODO: expected error output"]},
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
            {"action": "change", "step": "TODO: existing step",
             "change": "TODO: new gate or stop condition", "reason": "TODO: evidence"},
            {"action": "retire", "step": "TODO: existing step",
             "reason": "TODO: why it no longer proves the final outcome"},
        ],
    }


def scaffold(target: Path, kit: str, domain: str, title: str) -> list[Path]:
    for name, value in (("kit", kit), ("domain", domain)):
        if not SLUG_RE.match(value):
            raise ValueError(f"{name} must match {SLUG_RE.pattern}")
    if not _is_text(title):
        raise ValueError("title must be non-placeholder text of at least 8 characters")
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise ValueError(f"target exists and is not an empty directory: {target}")
    target.mkdir(parents=True, exist_ok=True)
    for name in ("fixtures/positive", "fixtures/negative", "fixtures/error"):
        (target / name).mkdir(parents=True, exist_ok=True)
    gate = target / "check.py"
    gate.write_text(SCAFFOLD_GATE, encoding="utf-8", newline="\n")
    brief = target / "human-check.md"
    brief.write_text(SCAFFOLD_BRIEF, encoding="utf-8", newline="\n")
    manifest = _scaffold_manifest(kit, domain, title, _sha256_file(gate))
    manifest_path = target / MANIFEST_NAME
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return [manifest_path, gate, brief, target / "fixtures"]


def _print_report(report: dict[str, Any], *, execute: bool, as_json: bool) -> int:
    if as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["status"] == "pass" else 1
    if not report["contract_valid"]:
        for error in report["errors"]:
            print(f"FAIL {error}")
        print(f"RESULT: FAIL contract ({len(report['errors'])} issue(s))")
        return 1
    summary = report["summary"]
    counts = f"{summary['positive']} positive, {summary['negative']} negative"
    if "error" in summary:
        counts += f", {summary['error']} error"
    print(
        f"PASS contract: {report['manifest']} "
        f"({counts} cases; "
        f"{summary['evidence']} evidence, {summary['workflow_changes']} workflow changes)"
    )
    if execute:
        for case in report["cases"]:
            state = "PASS" if case["passed"] else "FAIL"
            print(f"{state} case {case['id']} ({case['kind']}, exit={case['actual_exit']})")
        for probe in report.get("falsify_probes", []):
            state = "PASS" if probe["passed"] else "FAIL"
            print(f"{state} falsify_probe {probe['id']} (exit={probe['actual_exit']})")
        for error in report["errors"]:
            print(f"FAIL {error}")
    tp = report.get("trust_partition", {})
    print(
        f"TRUST PARTITION: proven={len(tp.get('proven', []))}, "
        f"tested={len(tp.get('tested', []))}, "
        f"trusted={len(tp.get('trusted', []))}, "
        f"not_applicable={len(tp.get('not_applicable', []))}"
    )
    if report["status"] == "pass":
        if execute:
            print(f"RESULT: PASS contract + {len(report['cases'])}/{len(report['cases'])} gate cases")
            return 0
        print("RESULT: FAIL contract-only mode is disabled; execute machine gate cases")
        return 1
    print(f"RESULT: FAIL gate ({len(report['errors'])} failing case(s))")
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)

    validate_parser = commands.add_parser("validate", help="Validate a transfer-kit manifest and run its machine gate")
    validate_parser.add_argument("kit_dir", nargs="?", type=Path)
    validate_parser.add_argument("--manifest", type=Path, help="Manifest path; defaults to KIT_DIR/transfer-kit.json")
    validate_parser.add_argument("--root", type=Path, help="Kit root for resolving paths; defaults to manifest/kit dir")
    validate_parser.add_argument("--execute", action="store_true", help="Compatibility alias; machine gate always executes")
    validate_parser.add_argument("--json", action="store_true", help="Print a structured JSON report")

    scaffold_parser = commands.add_parser("scaffold", help="Create an incomplete transfer-kit starter")
    scaffold_parser.add_argument("target", type=Path)
    scaffold_parser.add_argument("--kit", required=True)
    scaffold_parser.add_argument("--domain", required=True)
    scaffold_parser.add_argument("--title", required=True)
    args = parser.parse_args(argv)

    if args.command == "scaffold":
        try:
            created = scaffold(args.target, args.kit, args.domain, args.title)
        except (OSError, ValueError) as error:
            print(f"scaffold: {error}", file=sys.stderr)
            return 2
        print("Created transfer-kit starter (expected to fail validate until TODO fields are replaced):")
        for path in created:
            print(f"  {path}")
        return 0

    if args.manifest is not None:
        manifest_path = args.manifest
        root = args.root or manifest_path.parent
        if not manifest_path.is_file():
            print(f"validate: manifest does not exist: {manifest_path}", file=sys.stderr)
            return 2
        if not root.is_dir():
            print(f"validate: root directory does not exist: {root}", file=sys.stderr)
            return 2
    else:
        if args.kit_dir is None:
            print("validate: provide KIT_DIR or --manifest PATH", file=sys.stderr)
            return 2
        if not args.kit_dir.is_dir():
            print(f"validate: kit directory does not exist: {args.kit_dir}", file=sys.stderr)
            return 2
        root = args.root or args.kit_dir
        if not root.is_dir():
            print(f"validate: root directory does not exist: {root}", file=sys.stderr)
            return 2
        manifest_path = args.kit_dir / MANIFEST_NAME

    report = validate_kit(manifest_path, root, execute=True)
    return _print_report(report, execute=True, as_json=args.json)


if __name__ == "__main__":
    raise SystemExit(main())
