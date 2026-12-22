"""Generate portable Agent Skills and Gemini Apps imports from the canonical checkout."""
import argparse
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote, urlsplit
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[3]
UPSTREAM = "https://github.com/KAFKA2306/kafstyler/blob/"
LINK = re.compile(r"\]\(([^)\s]+)\)")
COMMON = ("AGENTS.md", "MISSION.md", "BIBLES.md", "COMMANDS.md")


def rewrite(text, source, destinations, revision):
    needs_gemini = False

    def replace(match):
        nonlocal needs_gemini
        url = match[1]
        parts = urlsplit(url)
        if parts.scheme or parts.netloc or not parts.path or parts.path.startswith("/"):
            return match[0]
        target = posixpath.normpath(posixpath.join(posixpath.dirname(source), parts.path))
        if target in destinations:
            needs_gemini |= not target.lower().endswith(".md")
            path = posixpath.relpath(destinations[target], posixpath.dirname(destinations[source]) or ".")
        else:
            path = f"{UPSTREAM}{revision}/{quote(target, safe='/')}"
        return "](" + path + ("?" + parts.query if parts.query else "") + ("#" + parts.fragment if parts.fragment else "") + ")"

    return LINK.sub(replace, text), needs_gemini


def is_dirty_checkout(root: Path) -> bool:
    """Return True if root is inside a Git checkout with staged, unstaged, or untracked changes."""
    if not (root / ".git").exists():
        return False
    result = subprocess.run(
        ["git", "-C", str(root), "status", "--porcelain"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(f"git status failed ({result.returncode}): {detail}")
    return bool(result.stdout.strip())


def bundle(skill, skill_files, destination, gemini, revision, *, include_common_docs=False, root=ROOT):
    own = "skills/" + skill + "/"
    primary = own + "SKILL.md"
    files = ({path: "references/kafstyler/" + path for path in COMMON} if include_common_docs else {})
    for path in skill_files:
        name = path.split("/")[1]
        files[path] = "references/kafstyler/skills/" + name + ".md"
    files[primary] = "SKILL.md"
    for path in sorted((root / own).rglob("*")):
        if not path.is_file() or path.is_symlink() or any(part.startswith(".") or part == "__pycache__" for part in path.relative_to(root / own).parts):
            continue
        relative = path.relative_to(root / own).as_posix()
        if relative != "scripts/export-skills.py":
            files[own + relative] = relative

    documents = {source: target for source, target in files.items() if Path(source).suffix.lower() == ".md"}
    gemini.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(gemini, "w", compression=ZIP_DEFLATED) as archive:
        for source, target in sorted(files.items(), key=lambda item: item[1]):
            src, dst = root / source, destination / target
            dst.parent.mkdir(parents=True, exist_ok=True)
            if source not in documents:
                shutil.copy2(src, dst)
                continue
            original = src.read_text(encoding="utf-8")
            agent_text, needs_gemini = rewrite(original, source, files, revision)
            gemini_text = rewrite(original, source, documents, revision)[0] if needs_gemini else agent_text
            if source == primary:
                common_note = (
                    "共通規約と他Skillの本文は references/kafstyler/ に同梱する。"
                    if include_common_docs
                    else "他Skillの本文は references/kafstyler/skills/ に同梱し、共通規約は正本リンクを参照する。"
                )
                note = (
                    "\n\n## 配布版の実行契約\n\n"
                    "この配布版はKafstylerの正本から生成したスナップショット。"
                    + common_note
                    + "他Skillは登録済みのSkillを優先し、未登録なら同梱本文を参照する。\n\n"
                )
                agent_text += note + (
                    "miseのタスクやリポジトリ相対の実行入口はKafstylerの既存checkoutから実行する。"
                    "インストール先は正本ではない。権限・接続・起動は利用先の契約に従う。\n"
                )
                gemini_text += note + (
                    "Gemini Apps版は文書のみ。CLI・mise・外部API用スクリプトは同梱せず、"
                    "利用可能かつ認可済みのツールだけ実行する。実行できない処理は実行済みとせず、"
                    "独立した成果を作り、必要な実機操作を既存の担当に引き継ぐ。\n"
                )
            dst.write_text(agent_text, encoding="utf-8")
            archive.writestr(target, gemini_text)


def main(argv=None, root=ROOT):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path, help="New output directory outside the checkout")
    parser.add_argument("--revision", help="Full source commit SHA for same-version links in published packages")
    parser.add_argument("--include-common-docs", "--offline", action="store_true", dest="include_common_docs",
                        help="Embed AGENTS.md, MISSION.md, BIBLES.md, and COMMANDS.md into every exported skill")
    parser.add_argument("--allow-dirty", action="store_true", help="Allow exporting from a dirty Git checkout")
    args = parser.parse_args(argv)
    if args.revision is not None and not re.fullmatch(r"[a-f0-9]{40}", args.revision):
        parser.error("--revision must be a full lowercase Git commit SHA")
    if not args.allow_dirty and is_dirty_checkout(root):
        print("export-skills: checkout is dirty; commit changes or pass --allow-dirty", file=sys.stderr)
        return 2
    ux_manifest = root / "references" / "kafstyler-ux-journey.json"
    ux_script = root / "scripts" / "ux_journey_check.py"
    if ux_manifest.is_file() and ux_script.is_file():
        ux_res = subprocess.run(
            [sys.executable, "-B", str(ux_script), "validate", str(ux_manifest), "--root", str(root)],
            cwd=str(root), shell=False, check=False,
        )
        if ux_res.returncode != 0:
            print(f"export-skills: self-audit ux-journey failed ({ux_res.returncode})", file=sys.stderr)
            return 2
    preflight_script = root / "skills" / "autocatalyze" / "scripts" / "orca-preflight.py"
    if preflight_script.is_file():
        cdd_res = subprocess.run(
            [sys.executable, "-B", str(preflight_script), "cdd-check", "--repo", str(root), "--core"],
            cwd=str(root), shell=False, check=False,
        )
        if cdd_res.returncode != 0:
            print(f"export-skills: cdd-check failed ({cdd_res.returncode})", file=sys.stderr)
            return 2
    revision = args.revision or "main"
    output = args.output.expanduser().resolve()
    if output == root or root in output.parents:
        parser.error("Choose an output directory outside the canonical checkout")
    if output.exists() or output.is_symlink():
        parser.error("Output already exists; choose a new directory (no overwrite)")
    output.parent.mkdir(parents=True, exist_ok=True)
    skill_files = sorted(p.relative_to(root).as_posix() for p in (root / "skills").glob("*/SKILL.md"))
    if not skill_files:
        raise RuntimeError("No canonical skills found")
    with tempfile.TemporaryDirectory(prefix=".kafstyler-export-", dir=output.parent) as temporary:
        stage = Path(temporary) / "export"
        for path in skill_files:
            name = path.split("/")[1]
            bundle(name, skill_files, stage / "agents" / "skills" / name, stage / "gemini" / (name + ".zip"), revision,
                   include_common_docs=args.include_common_docs, root=root)
        if output.exists() or output.is_symlink():
            raise FileExistsError(output)
        stage.rename(output)
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
