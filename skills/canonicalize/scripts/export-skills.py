"""Generate portable Agent Skills and Gemini Apps imports from the canonical checkout."""
import argparse
import posixpath
import re
import shutil
import tempfile
from pathlib import Path
from urllib.parse import quote, urlsplit
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[3]
UPSTREAM = "https://github.com/KAFKA2306/kafstyler/blob/main/"
LINK = re.compile(r"\]\(([^)\s]+)\)")
COMMON = ("AGENTS.md", "MISSION.md", "BIBLES.md", "COMMANDS.md")


def rewrite(text, source, destinations):
    def replace(match):
        url = match[1]
        parts = urlsplit(url)
        if parts.scheme or parts.netloc or not parts.path or parts.path.startswith("/"):
            return match[0]
        target = posixpath.normpath(posixpath.join(posixpath.dirname(source), parts.path))
        if target in destinations:
            path = posixpath.relpath(destinations[target], posixpath.dirname(destinations[source]) or ".")
        else:
            path = UPSTREAM + quote(target, safe="/")
        return "](" + path + ("?" + parts.query if parts.query else "") + ("#" + parts.fragment if parts.fragment else "") + ")"

    return LINK.sub(replace, text)


def bundle(skill, skill_files, shared, destination, gemini):
    own = "skills/" + skill + "/"
    primary = own + "SKILL.md"
    files = {path: "references/kafstyler/" + path for path in shared}
    for path in skill_files:
        name = path.split("/")[1]
        files[path] = "references/kafstyler/skills/" + name + ".md"
    files[primary] = "SKILL.md"
    for path in sorted((ROOT / own).rglob("*")):
        if not path.is_file() or path.is_symlink() or any(part.startswith(".") or part == "__pycache__" for part in path.relative_to(ROOT / own).parts):
            continue
        relative = path.relative_to(ROOT / own).as_posix()
        if relative == "scripts/export-skills.py" or (gemini and path.suffix.lower() != ".md"):
            continue
        files[own + relative] = relative

    for source, target in sorted(files.items()):
        src, dst = ROOT / source, destination / target
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.suffix.lower() != ".md":
            shutil.copy2(src, dst)
            continue
        text = rewrite(src.read_text(encoding="utf-8"), source, files)
        if source == primary:
            note = (
                "\n\n## 配布版の実行契約\n\n"
                "この配布版はKafstylerの正本から生成したスナップショット。"
                "共通規約と他Skillの本文は references/kafstyler/ に同梱する。"
                "他Skillは登録済みのSkillを優先し、未登録なら同梱本文を参照する。\n\n"
            )
            if gemini:
                note += (
                    "Gemini Apps版は文書のみ。CLI・mise・外部API用スクリプトは同梱せず、"
                    "利用可能かつ認可済みのツールだけ実行する。実行できない処理は実行済みとせず、"
                    "独立した成果を作り、必要な実機操作を既存の担当に引き継ぐ。\n"
                )
            else:
                note += (
                    "miseのタスクやリポジトリ相対の実行入口はKafstylerの既存checkoutから実行する。"
                    "インストール先は正本ではない。権限・接続・起動は利用先の契約に従う。\n"
                )
            text += note
        dst.write_text(text, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path, help="New output directory outside the checkout")
    args = parser.parse_args()
    output = args.output.expanduser().resolve()
    if output == ROOT or ROOT in output.parents:
        parser.error("Choose an output directory outside the canonical checkout")
    if output.exists() or output.is_symlink():
        parser.error("Output already exists; choose a new directory (no overwrite)")
    output.parent.mkdir(parents=True, exist_ok=True)
    skill_files = sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "skills").glob("*/SKILL.md"))
    if not skill_files:
        raise RuntimeError("No canonical skills found")
    shared = list(COMMON)
    for directory in ("bibles", "commands", "integrations"):
        shared.extend(p.relative_to(ROOT).as_posix() for p in sorted((ROOT / directory).rglob("*.md")))
    with tempfile.TemporaryDirectory(prefix=".kafstyler-export-", dir=output.parent) as temporary:
        stage = Path(temporary) / "export"
        for path in skill_files:
            name = path.split("/")[1]
            bundle(name, skill_files, shared, stage / "agents" / "skills" / name, False)
            gemini = stage / "gemini" / name
            bundle(name, skill_files, shared, gemini, True)
            with ZipFile(gemini.with_suffix(".zip"), "w", compression=ZIP_DEFLATED) as archive:
                for file in sorted(gemini.rglob("*")):
                    if file.is_file():
                        archive.write(file, file.relative_to(gemini).as_posix())
            shutil.rmtree(gemini)
        if output.exists() or output.is_symlink():
            raise FileExistsError(output)
        stage.rename(output)
    print(output)


if __name__ == "__main__":
    main()
