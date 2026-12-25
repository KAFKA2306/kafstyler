import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

MODULE = Path(__file__).with_name("hygiene.py")
spec = importlib.util.spec_from_file_location("hygiene", MODULE)
hygiene = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hygiene)


class HygieneTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)

    def test_stub_detection(self):
        self.assertTrue(hygiene.is_stub_binary(r"C:\Users\u\AppData\Local\Microsoft\WindowsApps\python.exe"))
        self.assertTrue(hygiene.is_stub_binary(r"C:\Windows\System32\python.exe"))
        self.assertFalse(hygiene.is_stub_binary(r"C:\Users\u\AppData\Roaming\uv\python\python.exe"))

    def test_broken_link_detection(self):
        repo = self.base / "repo"
        repo.mkdir()
        (repo / "COMMANDS.md").write_text("[ok](README.md) [bad](missing.md)\n", encoding="utf-8")
        (repo / "README.md").write_text("# hi\n", encoding="utf-8")
        broken = hygiene.find_broken_links(repo)
        self.assertEqual(broken, ["COMMANDS.md -> missing.md"])

    def test_quarantine_dry_run_and_move_manifest(self):
        src = self.base / "old.txt"
        src.write_text("hello world\n", encoding="utf-8")
        dest = self.base / "quarantine"
        rc_dry = hygiene.main(["quarantine", "--dest", str(dest), "--dry-run", str(src)])
        self.assertEqual(rc_dry, 0)
        self.assertTrue(src.is_file())
        self.assertFalse((dest / "manifest.json").exists())

        rc_real = hygiene.main(["quarantine", "--dest", str(dest), str(src)])
        self.assertEqual(rc_real, 0)
        self.assertFalse(src.exists())
        self.assertTrue((dest / "old.txt").is_file())
        manifest = json.loads((dest / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["count"], 1)
        entry = manifest["entries"][0]
        self.assertTrue(entry["verified"])
        self.assertEqual(entry["sha256_before"], entry["sha256_after"])
        self.assertGreater(entry["size_bytes"], 0)
        self.assertIsNotNone(entry["mtime"])

    def test_quarantine_missing_file_fails_loudly(self):
        rc = hygiene.main(["quarantine", "--dest", str(self.base / "q"), str(self.base / "nope.txt")])
        self.assertEqual(rc, 2)

    def test_vault_audit_reports_vault_and_loose_data(self):
        root = self.base / "obsidian"
        v1 = root / "my-vault"
        (v1 / "dbt").mkdir(parents=True)
        (v1 / "dbt" / "dbt_project.yml").write_text("name: demo\n", encoding="utf-8")
        (root / "loose.csv").write_text("a,b\n1,2\n", encoding="utf-8")
        rc = hygiene.main(["vault-audit", "--root", str(root)])
        self.assertEqual(rc, 0)

    def test_vault_audit_missing_root_fails_loudly(self):
        rc = hygiene.main(["vault-audit", "--root", str(self.base / "missing")])
        self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
