import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
from zipfile import ZipFile

MODULE = Path(__file__).with_name("export-skills.py")
spec = importlib.util.spec_from_file_location("export_skills", MODULE)
exporter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(exporter)


class ExportSkillsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "repo"
        self.root.mkdir()
        for doc in exporter.COMMON:
            (self.root / doc).write_text(f"# {doc}\n", encoding="utf-8")
        skill_dir = self.root / "skills" / "demo"
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text("# Demo\n\nSee [AGENTS](../../AGENTS.md).\n", encoding="utf-8")

    def test_default_excludes_common_docs_and_rewrites_link(self):
        out = self.base / "out-min"
        rc = exporter.main(["--output", str(out)], root=self.root)
        self.assertEqual(rc, 0)
        skill_md = (out / "agents" / "skills" / "demo" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("https://github.com/KAFKA2306/kafstyler/blob/main/AGENTS.md", skill_md)
        self.assertFalse((out / "agents" / "skills" / "demo" / "references" / "kafstyler" / "AGENTS.md").exists())
        with ZipFile(out / "gemini" / "demo.zip") as zf:
            self.assertNotIn("references/kafstyler/AGENTS.md", zf.namelist())

    def test_include_common_docs_bundles_all_common_docs(self):
        out = self.base / "out-offline"
        rc = exporter.main(["--output", str(out), "--include-common-docs"], root=self.root)
        self.assertEqual(rc, 0)
        self.assertTrue((out / "agents" / "skills" / "demo" / "references" / "kafstyler" / "AGENTS.md").exists())
        with ZipFile(out / "gemini" / "demo.zip") as zf:
            self.assertIn("references/kafstyler/AGENTS.md", zf.namelist())

    def test_dirty_checkout_blocked_unless_allow_dirty(self):
        subprocess.run(["git", "-C", str(self.root), "init", "-b", "main"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(self.root), "config", "user.email", "t@example.org"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(self.root), "config", "user.name", "T"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(self.root), "add", "."], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(self.root), "commit", "-m", "init"], check=True, capture_output=True)
        (self.root / "dirty.txt").write_text("x", encoding="utf-8")
        out_blocked = self.base / "out-blocked"
        self.assertEqual(exporter.main(["--output", str(out_blocked)], root=self.root), 2)
        self.assertFalse(out_blocked.exists())
        out_allowed = self.base / "out-allowed"
        self.assertEqual(exporter.main(["--output", str(out_allowed), "--allow-dirty"], root=self.root), 0)
        self.assertTrue(out_allowed.exists())

    def test_export_blocked_when_cdd_check_fails(self):
        preflight_src = Path(__file__).resolve().parents[2] / "autocatalyze" / "scripts" / "orca-preflight.py"
        dest_dir = self.root / "skills" / "autocatalyze" / "scripts"
        dest_dir.mkdir(parents=True, exist_ok=True)
        (dest_dir / "orca-preflight.py").write_bytes(preflight_src.read_bytes())
        (self.root / "bad.py").write_text("try:\n    pass\nexcept:\n    pass\n", encoding="utf-8")
        out_blocked = self.base / "out-cdd-blocked"
        self.assertEqual(exporter.main(["--output", str(out_blocked)], root=self.root), 2)
        self.assertFalse(out_blocked.exists())


if __name__ == "__main__":
    unittest.main()
