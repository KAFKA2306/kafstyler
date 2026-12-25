import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

MODULE = Path(__file__).with_name("hygiene.py")
spec = importlib.util.spec_from_file_location("hygiene", MODULE)
hygiene = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hygiene)


def _init_git_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "-C", str(repo), "init", "-b", "main"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True, capture_output=True)
    (repo / "README.md").write_text("hello\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], check=True, capture_output=True)


def _set_origin_main(repo: Path) -> None:
    subprocess.run(["git", "-C", str(repo), "update-ref", "refs/remotes/origin/main", "HEAD"], check=True, capture_output=True)


class HygieneTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)

    def test_preflight_flags_windows_stub_python_on_path(self):
        repo = self.base / "stub-repo"
        _init_git_repo(repo)
        stub_dir = self.base / "WindowsApps"
        stub_dir.mkdir()
        stub = stub_dir / ("python.exe" if os.name == "nt" else "python")
        stub.write_bytes(b"MZ")
        stub.chmod(0o755)
        original_path = os.environ["PATH"]
        self.addCleanup(os.environ.__setitem__, "PATH", original_path)
        os.environ["PATH"] = str(stub_dir) + os.pathsep + original_path

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = hygiene.main(["preflight", "--repo", str(repo)])
        report = json.loads(buf.getvalue())
        self.assertEqual(rc, 1)
        self.assertTrue(report["runtime"]["python_is_stub"])
        self.assertTrue(any("Windows stub" in i for i in report["issues"]))

    def test_resolve_orca_cli_explicit_gui_and_missing(self):
        gui_dir = self.base / "orca"
        gui_dir.mkdir()
        gui_exe = gui_dir / "Orca.exe"
        gui_exe.write_bytes(b"fake")
        resolved, issues = hygiene.resolve_orca_cli({"ORCA_CLI_COMMAND": str(gui_exe), "PATH": "", "LOCALAPPDATA": ""})
        self.assertIsNone(resolved)
        self.assertTrue(any("GUI" in i for i in issues))

        bin_dir = self.base / "orca" / "resources" / "bin"
        bin_dir.mkdir(parents=True)
        cli_exe = bin_dir / "orca.exe"
        cli_exe.write_bytes(b"fake")
        resolved, issues = hygiene.resolve_orca_cli({"ORCA_CLI_COMMAND": str(cli_exe), "PATH": "", "LOCALAPPDATA": ""})
        self.assertEqual(resolved, str(cli_exe))
        self.assertEqual(issues, [])

        resolved, issues = hygiene.resolve_orca_cli({"ORCA_CLI_COMMAND": "", "PATH": "", "LOCALAPPDATA": ""})
        self.assertIsNone(resolved)
        self.assertTrue(any("not found" in i for i in issues))

    def test_skill_copy_detection(self):
        repo = self.base / "skills_repo"
        (repo / ".agents" / "skills" / "copied-skill").mkdir(parents=True)
        copies = hygiene.find_skill_copies(repo)
        self.assertEqual(len(copies), 1)
        self.assertTrue(copies[0].endswith("copied-skill"))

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

    def test_quarantine_git_bundle_and_ledger(self):
        repo = self.base / "sample-repo"
        _init_git_repo(repo)
        _set_origin_main(repo)
        (repo / "README.md").write_text("hello dirty\n", encoding="utf-8")
        dest = self.base / "q-git"
        ledger = dest / "LEDGER.md"
        rc = hygiene.main(["quarantine", "--dest", str(dest), "--git-bundle", "--ledger", str(ledger), str(repo)])
        self.assertEqual(rc, 0)
        self.assertFalse(repo.exists())
        self.assertTrue((dest / "sample-repo.bundle").is_file())
        self.assertTrue((dest / "sample-repo.patch").is_file())
        manifest = json.loads((dest / "manifest.json").read_text(encoding="utf-8"))
        entry = manifest["entries"][0]
        self.assertTrue(entry["verified"])
        self.assertIn("bundle_sha256", entry)
        ledger_text = ledger.read_text(encoding="utf-8")
        self.assertIn("| 対象 | サイズ | 退避先 | SHA-256 | 根拠 |", ledger_text)
        self.assertIn("sample-repo", ledger_text)

    def test_quarantine_refuses_repo_not_in_origin_main(self):
        ahead = self.base / "ahead-repo"
        _init_git_repo(ahead)
        _set_origin_main(ahead)
        subprocess.run(["git", "-C", str(ahead), "commit", "--allow-empty", "-m", "local only"], check=True, capture_output=True)
        no_origin = self.base / "no-origin-repo"
        _init_git_repo(no_origin)
        first = self.base / "first.txt"
        first.write_text("keep\n", encoding="utf-8")
        dest = self.base / "q-refuse"
        for repo in (ahead, no_origin):
            for flags in (["--git-bundle"], []):
                rc = hygiene.main(["quarantine", "--dest", str(dest), *flags, str(first), str(repo)])
                self.assertEqual(rc, 2)
                self.assertTrue(repo.is_dir())
                self.assertTrue(first.is_file())
                self.assertFalse(dest.exists())

    def test_quarantine_missing_file_fails_loudly(self):
        rc = hygiene.main(["quarantine", "--dest", str(self.base / "q"), str(self.base / "nope.txt")])
        self.assertEqual(rc, 2)

    def test_vault_audit_reports_vault_duckdb_top_and_min_mb(self):
        root = self.base / "obsidian"
        v1 = root / "my-vault"
        (v1 / "dbt").mkdir(parents=True)
        (v1 / "dbt" / "dbt_project.yml").write_text("name: demo\n", encoding="utf-8")
        (v1 / "data.duckdb").write_bytes(b"0" * 1024)
        (root / "loose.csv").write_text("a,b\n1,2\n", encoding="utf-8")
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = hygiene.main(["vault-audit", "--root", str(root), "--top", "1"])
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertEqual(len(data["vaults"]), 1)
        self.assertEqual(len(data["duckdb_files"]), 1)
        self.assertEqual(data["loose_data_files"], ["loose.csv"])

        buf_min = io.StringIO()
        with redirect_stdout(buf_min):
            rc_min = hygiene.main(["vault-audit", "--root", str(root), "--min-mb", "10.0"])
        self.assertEqual(rc_min, 0)
        self.assertEqual(json.loads(buf_min.getvalue())["vaults"], [])

    def test_vault_audit_missing_root_fails_loudly(self):
        rc = hygiene.main(["vault-audit", "--root", str(self.base / "missing")])
        self.assertEqual(rc, 2)

    def test_dbt_build_refused_in_main_checkout_and_allowed_in_linked_worktree(self):
        main = self.base / "main-checkout"
        _init_git_repo(main)
        (main / "dbt").mkdir()
        (main / "dbt" / "dbt_project.yml").write_text("name: demo\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(main), "add", "dbt"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(main), "commit", "-m", "dbt"], check=True, capture_output=True)
        linked = self.base / "linked-worktree"
        subprocess.run(["git", "-C", str(main), "worktree", "add", "--detach", str(linked)], check=True, capture_output=True)

        self.assertIsNone(hygiene.dbt_build_refusal(linked / "dbt"))
        err = io.StringIO()
        with redirect_stderr(err):
            rc = hygiene.main([
                "dbt-build", "--project-dir", str(main / "dbt"), "--profiles-dir", str(main / "dbt"),
                "--target-db", str(main / "dbt" / "target" / "demo.duckdb"),
            ])
        self.assertEqual(rc, 2)
        self.assertIn("main checkout", err.getvalue())
        self.assertIn("git worktree add", err.getvalue())
        self.assertFalse((main / "dbt" / "target").exists())

    def test_preflight_owner_targets_and_dirty_upstream(self):
        repo = self.base / "owned-repo"
        upstream = self.base / "upstream-repo"
        _init_git_repo(repo)
        _init_git_repo(upstream)
        owner_file = self.base / "owners.json"
        owner_file.write_text(json.dumps([str(self.base / "other-repo")]), encoding="utf-8")

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc_skip = hygiene.main(["preflight", "--repo", str(repo), "--owner-targets", str(owner_file)])
        self.assertEqual(rc_skip, 0)
        self.assertTrue(json.loads(buf.getvalue())["skipped"])

        (upstream / "README.md").write_text("dirty\n", encoding="utf-8")
        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            rc_dirty = hygiene.main(["preflight", "--repo", str(repo), "--fail-on-dirty-upstream", str(upstream)])
        self.assertEqual(rc_dirty, 1)
        self.assertTrue(any("dirty upstream" in i for i in json.loads(buf2.getvalue())["issues"]))


if __name__ == "__main__":
    unittest.main()
