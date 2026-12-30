#!/usr/bin/env python3
"""Unit tests for scripts/path_health_lint.py."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import path_health_lint  # noqa: E402


class PathHealthLintTests(unittest.TestCase):
    def test_configured_and_required_mise_shims_are_not_zombies(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shims = root / "shims"
            shims.mkdir()
            for name in ("node.exe", "npm.exe", "python.exe", "pip.exe", "npx.exe"):
                (shims / name).write_text("shim", encoding="utf-8")
            config = root / "mise.toml"
            config.write_text('[tools]\nnode = "lts"\npython = "3.12"\n', encoding="utf-8")

            report = path_health_lint.check_path_health(
                machine_entries=[],
                user_entries=[],
                system32_python=root / "none",
                windowsapps_dir=root / "wapps",
                mise_shims_dir=shims,
                mise_config_path=config,
                required_tools={"npm", "npx"},
                gui_cli_shadow_pairs=[],
            )

        self.assertEqual(report["anomalies"]["zombie_mise_shims"], [])

    def test_unconfigured_mise_shim_is_stale(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shims = root / "shims"
            shims.mkdir()
            (shims / "node.exe").write_text("shim", encoding="utf-8")
            config = root / "mise.toml"
            config.write_text('[tools]\npython = "3.12"\n', encoding="utf-8")

            report = path_health_lint.check_path_health(
                machine_entries=[],
                user_entries=[],
                system32_python=root / "none",
                windowsapps_dir=root / "wapps",
                mise_shims_dir=shims,
                mise_config_path=config,
                gui_cli_shadow_pairs=[],
            )

        self.assertEqual(report["anomalies"]["zombie_mise_shims"], [str(shims / "node.exe")])

    def test_global_mise_config_and_non_shim_path_tools_are_required(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shims = root / "shims"
            external_bin = root / "external-bin"
            shims.mkdir()
            external_bin.mkdir()
            for name in ("node.exe", "npm.exe", "npx.exe", "pip.exe"):
                (shims / name).write_text("shim", encoding="utf-8")
            (external_bin / "npm.cmd").write_text("command", encoding="utf-8")
            (external_bin / "npx.cmd").write_text("command", encoding="utf-8")
            global_config = root / "config.toml"
            global_config.write_text('[tools]\nnode = "lts"\n', encoding="utf-8")

            env_key = "MISE_CONFIG_FILE"
            old_config = os.environ.get(env_key)
            os.environ[env_key] = str(global_config)
            try:
                report = path_health_lint.check_path_health(
                    machine_entries=[str(external_bin)],
                    user_entries=[],
                    system32_python=root / "none",
                    windowsapps_dir=root / "wapps",
                    mise_shims_dir=shims,
                    gui_cli_shadow_pairs=[],
                )
            finally:
                if old_config is None:
                    os.environ.pop(env_key, None)
                else:
                    os.environ[env_key] = old_config

        self.assertEqual(report["anomalies"]["zombie_mise_shims"], [str(shims / "pip.exe")])

    def test_clean_path_reports_ok(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            m_dir = root / "machine-bin"
            u_dir = root / "user-bin"
            m_dir.mkdir()
            u_dir.mkdir()
            report = path_health_lint.check_path_health(
                machine_entries=[str(m_dir)],
                user_entries=[str(u_dir)],
                system32_python=root / "no-python",
                windowsapps_dir=root / "wapps",
                mise_shims_dir=root / "shims",
                gui_cli_shadow_pairs=[],
            )
        self.assertTrue(report["ok"])
        self.assertEqual(report["action"], "skip")
        self.assertEqual(report["blocking_count"], 0)
        self.assertEqual(report["machine_count"], 1)
        self.assertEqual(report["user_count"], 1)

    def test_detects_all_blocking_anomalies(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            valid_dir = root / "bin"
            valid_dir.mkdir()
            a_file = root / "tool.exe"
            a_file.write_text("", encoding="utf-8")
            venv_dir = root / "proj" / ".venv" / "Scripts"
            venv_dir.mkdir(parents=True)
            (valid_dir / "uv.exe.legacy-1").write_text("", encoding="utf-8")

            stray = root / "System32_python"
            stray.write_text("x", encoding="utf-8")

            wapps = root / "wapps"
            wapps.mkdir()
            (wapps / "python.exe").write_text("", encoding="utf-8")

            shims = root / "shims"
            shims.mkdir()
            (shims / "node.exe").write_text("", encoding="utf-8")
            mise_config = root / "mise.toml"
            mise_config.write_text("[tools]\n", encoding="utf-8")

            gui = root / "Programs" / "Orca"
            cli = root / "Programs" / "orca" / "resources" / "bin"
            gui.mkdir(parents=True)
            cli.mkdir(parents=True)

            report = path_health_lint.check_path_health(
                machine_entries=[str(valid_dir), str(valid_dir), str(a_file), str(root / "bad.")],
                user_entries=[
                    str(valid_dir),
                    str(root / "missing"),
                    str(venv_dir),
                    str(gui),
                    str(cli),
                ],
                system32_python=stray,
                windowsapps_dir=wapps,
                mise_shims_dir=shims,
                mise_config_path=mise_config,
                required_tools={"python"},
                gui_cli_shadow_pairs=[(str(gui), str(cli))],
            )

        self.assertFalse(report["ok"])
        self.assertEqual(report["action"], "triage")
        anomalies = report["anomalies"]
        self.assertEqual(len(anomalies["stray_system32_python"]), 1)
        self.assertEqual(len(anomalies["duplicate_machine"]), 1)
        self.assertEqual(len(anomalies["duplicate_cross_scope"]), 1)
        self.assertEqual(len(anomalies["file_entries"]), 1)
        self.assertEqual(len(anomalies["truncated_entries"]), 1)
        self.assertEqual(len(anomalies["missing_entries"]), 1)
        self.assertEqual(len(anomalies["venv_in_global_path"]), 1)
        self.assertEqual(len(anomalies["gui_shadowing_cli"]), 1)
        self.assertEqual(len(anomalies["windowsapps_python_alias"]), 1)
        self.assertEqual(len(anomalies["zombie_mise_shims"]), 1)
        self.assertEqual(len(anomalies["legacy_backup_binaries"]), 1)

    def test_separates_cross_provider_collisions_from_same_dir_wrappers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            d1 = root / "d1"
            d2 = root / "d2"
            d1.mkdir()
            d2.mkdir()
            (d1 / "node.exe").write_text("", encoding="utf-8")
            (d2 / "node.cmd").write_text("", encoding="utf-8")
            (d1 / "git.exe").write_text("", encoding="utf-8")
            (d1 / "git.cmd").write_text("", encoding="utf-8")

            report = path_health_lint.check_path_health(
                machine_entries=[str(d1), str(d2)],
                user_entries=[],
                system32_python=root / "none",
                windowsapps_dir=root / "wapps",
                mise_shims_dir=root / "shims",
                gui_cli_shadow_pairs=[],
                pathext=[".exe", ".cmd"],
                critical_clis=("node", "git"),
            )

        self.assertTrue(report["ok"])
        self.assertEqual(report["cross_provider_collision_count"], 1)
        self.assertEqual(report["same_dir_wrapper_count"], 1)

    def test_cli_exit_codes_and_report_file(self) -> None:
        clean_report = {"ok": True, "blocking_count": 0}
        dirty_report = {"ok": False, "blocking_count": 2}

        with tempfile.TemporaryDirectory() as tmp:
            report_path = Path(tmp) / "out" / "report.json"
            original_check = path_health_lint.check_path_health
            path_health_lint.check_path_health = lambda: clean_report
            try:
                buf = StringIO()
                with redirect_stdout(buf):
                    rc = path_health_lint.main(["--report-file", str(report_path)])
                self.assertEqual(rc, 0)
                self.assertTrue(report_path.is_file())
                self.assertEqual(json.loads(report_path.read_text(encoding="utf-8")), clean_report)

                buf_n = StringIO()
                with redirect_stdout(buf_n):
                    rc_nightly = path_health_lint.main(["--nightly", "--dry-run"])
                self.assertEqual(rc_nightly, 1)
            finally:
                path_health_lint.check_path_health = original_check

            path_health_lint.check_path_health = lambda: dirty_report
            try:
                buf_d = StringIO()
                with redirect_stdout(buf_d):
                    rc_d = path_health_lint.main(["--dry-run"])
                self.assertEqual(rc_d, 1)

                buf_dn = StringIO()
                with redirect_stdout(buf_dn):
                    rc_dn = path_health_lint.main(["--nightly", "--dry-run"])
                self.assertEqual(rc_dn, 0)
            finally:
                path_health_lint.check_path_health = original_check

    def test_self_test_passes(self) -> None:
        buf = StringIO()
        with redirect_stdout(buf):
            rc = path_health_lint.main(["--self-test"])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(buf.getvalue()), {"self_test": "ok"})


if __name__ == "__main__":
    unittest.main()
