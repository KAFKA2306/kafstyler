"""Render deterministic, reviewable Kafstyler SOUL candidates (no model calls)."""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BOTS = Path.home() / ".orca" / "bots"
START = "<!-- BEGIN KAFSTYLER CANONICAL POLICY: {section_id} -->"
END = "<!-- END KAFSTYLER CANONICAL POLICY: {section_id} -->"
NEGATIVE_RE = re.compile(r"許さない|作らない|聞き直さない|しない|せず|ません|避ける|禁止")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().upper()


def load_policy(path: Path) -> dict:
    policy = json.loads(path.read_text(encoding="utf-8"))
    if policy.get("schema_version") != 1 or not policy.get("section_id"):
        raise ValueError("policy schema_version or section_id is missing")
    sections = policy.get("policy")
    if not isinstance(sections, list) or len(sections) != 5 or any(not x.get("id") or not x.get("text") for x in sections):
        raise ValueError("policy must define exactly five mapped sections")
    if [item["id"] for item in sections] != [
        "writing_structure", "human_report_order", "confirmed_output",
        "positive_boundary_rewrites", "skill_each_turn",
    ]:
        raise ValueError("policy contains an unmapped section")
    return policy


def render(original: str, policy: dict) -> tuple[str, list[tuple[str, str, int, str]]]:
    edits = []
    text = original
    for rule in policy["rewrites"]:
        count = text.count(rule["from"])
        if count:
            text = text.replace(rule["from"], rule["to"])
            edits.append((rule["from"], rule["to"], count, rule["boundary"]))
    start = START.format(section_id=policy["section_id"])
    end = END.format(section_id=policy["section_id"])
    block = start + "\n" + "\n".join(f"- [{item['id']}] {item['text']}" for item in policy["policy"]) + "\n" + end
    marker_re = re.compile(re.escape(start) + r".*?" + re.escape(end), re.DOTALL)
    if start in text or end in text:
        if not marker_re.search(text):
            raise ValueError("canonical policy markers are incomplete or malformed")
        text = marker_re.sub(lambda _: block, text, count=1)
    else:
        text = text.rstrip() + "\n\n" + block + "\n"
    return text, edits


def detect_unrewritten_negatives(text: str) -> list[dict]:
    """Report residual prohibition markers from the source text, by 1-based line."""
    residuals = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        matches = list(dict.fromkeys(match.group(0) for match in NEGATIVE_RE.finditer(line)))
        if matches:
            residuals.append({"line": line_number, "matched_phrases": matches})
    return residuals


def main(argv: list[str] | None = None, *, bots_root: Path | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bot", required=True, help="bot directory name or 'all'")
    parser.add_argument("--input-soul", type=Path, help="single-bot source SOUL.md; defaults to ~/.orca/bots/<bot>/SOUL.md")
    parser.add_argument("--output-dir", required=True, type=Path, help="explicit candidate output root")
    parser.add_argument("--policy", type=Path, default=ROOT / "config" / "soul_policy.json")
    parser.add_argument("--apply", action="store_true", help="allow writing output directly under ~/.orca/bots")
    parser.add_argument("--dry-run", action="store_true", help="print diff and audit only; writes no candidate")
    parser.add_argument("--strict-negatives", action="store_true", help="return exit 2 when residual negative forms remain")
    args = parser.parse_args(argv)
    bots_root = (bots_root or DEFAULT_BOTS).resolve()
    output = args.output_dir.expanduser().resolve()
    if (output == bots_root or bots_root in output.parents) and (not args.apply or args.dry_run):
        parser.error("writing under ~/.orca/bots requires --apply and cannot use --dry-run")
    policy = load_policy(args.policy)
    if args.bot == "all":
        if args.input_soul:
            parser.error("--input-soul applies only to one bot")
        bots = sorted(path.name for path in bots_root.iterdir() if path.is_dir())
    else:
        bots = [args.bot]
    if not bots:
        parser.error("no bot directories found")
    if args.bot != "all" and not (bots_root / args.bot).is_dir():
        parser.error(f"unknown bot: {args.bot}")
    reports = []
    for bot in bots:
        source = args.input_soul.expanduser().resolve() if args.input_soul else bots_root / bot / "SOUL.md"
        if not source.is_file():
            raise FileNotFoundError(f"missing SOUL input for bot {bot!r}: {source}")
        raw = source.read_bytes()
        original = raw.decode("utf-8")
        rendered, edits = render(original, policy)
        unrewritten = detect_unrewritten_negatives(rendered.split(START.format(section_id=policy["section_id"]))[0])
        out = output / bot / "SOUL.md"
        before = digest(raw)
        after = digest(rendered.encode("utf-8"))
        diff = "".join(difflib.unified_diff(original.splitlines(True), rendered.splitlines(True),
                                              fromfile=str(source), tofile=str(out)))
        print(f"BOT {bot}\nINPUT_SHA256 {before}\nOUTPUT_SHA256 {after}\nREWRITE_COUNT {sum(x[2] for x in edits)}")
        print("REWRITE_AUDIT from | to | count | boundary")
        for edit in edits:
            print(" | ".join(map(str, edit)))
        print("AUDIT_JSON " + json.dumps({
            "bot": bot,
            "input_sha256": before,
            "output_sha256": after,
            "rewrite_count": sum(x[2] for x in edits),
            "rewrites": [{"from": x[0], "to": x[1], "count": x[2], "boundary": x[3]} for x in edits],
            "unrewritten_negatives": unrewritten,
        }, ensure_ascii=True, sort_keys=True))
        print("UNIFIED_DIFF\n" + (diff or "(no changes)\n"))
        reports.append((out, rendered, unrewritten))
    if not args.dry_run:
        for out, rendered, _ in reports:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(rendered, encoding="utf-8", newline="\n")
    if args.strict_negatives and any(unrewritten for _, _, unrewritten in reports):
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
