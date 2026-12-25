from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pc_optimize as pc


def raw_proc(name, pid, ws_mb=100.0, *, pws_mb=None, cpu_seconds=10.0, has_window=False,
             ppid=1, handles=10, threads=2, start_time="2026-12-19T00:00:00+00:00"):
    return {
        "name": name,
        "pid": pid,
        "ppid": ppid,
        "ws_bytes": ws_mb * pc.MB,
        "private_ws_bytes": (ws_mb if pws_mb is None else pws_mb) * pc.MB,
        "cpu_seconds": cpu_seconds,
        "handles": handles,
        "threads": threads,
        "has_window": has_window,
        "start_time": start_time,
    }


def proc_entry(name, pid, ws_mb=100.0, *, pws_mb=None, cpu_seconds=10.0, has_window=False,
               ppid=1, handles=10, threads=2, start_time="2026-12-19T00:00:00+00:00"):
    entry = {
        "name": name,
        "pid": pid,
        "ppid": ppid,
        "ws_mb": ws_mb,
        "private_ws_mb": ws_mb if pws_mb is None else pws_mb,
        "cpu_seconds": cpu_seconds,
        "handles": handles,
        "threads": threads,
        "has_window": has_window,
        "start_time": start_time,
    }
    return entry


def snapshot(*, mode="idle", ts="2026-12-19T12:00:00.000+09:00", used_mb=6000.0, total_mb=32000.0,
             available_mb=26000.0, cpu_percent=5.0, processes=None, cpu_count=1,
             committed_mb=10000.0, power_plan_guid="00000000-0000-0000-0000-000000000001",
             power_plan_name="Balanced", battery=None, gpu=None, collector_overhead=None):
    return {
        "ts": ts,
        "hostname": "TESTHOST",
        "uptime_seconds": 1234.0,
        "mode": mode,
        "system": {
            "total_mb": total_mb,
            "available_mb": available_mb,
            "used_mb": used_mb,
            "committed_mb": committed_mb,
            "cpu_percent": cpu_percent,
            "process_count": len(processes or []),
            "cpu_count": cpu_count,
            "power_plan_guid": power_plan_guid,
            "power_plan_name": power_plan_name,
        },
        "battery": battery,
        "gpu": gpu,
        "processes": list(processes or []),
        "collector_overhead": collector_overhead if collector_overhead is not None else {"duration_ms": 120.0, "self_ws_mb": 20.0},
        "unavailable": [],
    }


class TempDirCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def write_json(self, name, data):
        path = self.tmp / name
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = pc.main(list(argv))
        return code, out.getvalue(), err.getvalue()


class ConfigTests(unittest.TestCase):
    def test_defaults_have_allowlist_and_budgets(self):
        cfg = pc.load_config()
        names = [pc.normalize_name(e["name"]) for e in pc.get_allowlist(cfg)]
        self.assertEqual(names, ["steam", "steamwebhelper", "creatorcompanion", "upc", "uplaywebcore"])
        self.assertEqual(cfg["cpu_idle_threshold_pct"], 2.0)
        self.assertEqual(cfg["sample_interval_seconds"], 2.0)
        self.assertEqual(cfg["budgets"]["idle_ram_target_mb"], 8192)
        self.assertEqual(cfg["budgets"]["vr_extra_free_target_mb"], 4096)
        self.assertEqual(cfg["budgets"]["leak_mb_per_24h"], 200)
        for key in ("busy_processes", "vr_processes", "work_processes"):
            self.assertTrue(cfg[key])
        for key in ("busy_processes", "vr_processes"):
            self.assertIn("vrmonitor", cfg[key])
            self.assertNotIn("PICO Connect", cfg[key])
            self.assertNotIn("pico_connect", cfg[key])
        self.assertIn("Unity", cfg["work_processes"])
        for key in ("busy_processes", "vr_processes", "work_processes"):
            for resident in ("PICO Connect", "pico_connect", "VRCPet", "Orca", "orca-ide", "opencode", "codex", "claude", "tailscale-ipn", "tailscaled", "Everything"):
                self.assertNotIn(resident, cfg[key])
        steam = pc.get_allowlist(cfg)[0]
        guard = [pc.normalize_name(x) for x in steam["busy_guard"]]
        self.assertIn("vrmonitor", guard)
        for excluded in ("pico connect", "pico_connect", "vrcpet", "unity", "unityshadercompiler"):
            self.assertNotIn(excluded, guard)

    def test_normalize_name_strips_exe_and_casefolds(self):
        self.assertEqual(pc.normalize_name("VRCHat.exe"), "vrchat")
        self.assertEqual(pc.normalize_name("  PICO Connect.EXE "), "pico connect")

    def test_default_dirs_per_platform(self):
        env = {"LOCALAPPDATA": r"C:\Users\u\AppData\Local", "USERPROFILE": r"C:\Users\u"}
        self.assertEqual(str(pc.default_state_dir("nt", env)), str(Path(r"C:\Users\u\AppData\Local") / "Kafstyler" / "pc-opt"))
        self.assertEqual(str(pc.default_backup_root("nt", env)), str(Path(r"C:\Users\u") / "PCOpt-Backup"))
        self.assertEqual(pc.default_state_dir("posix", {}), Path.home() / ".cache" / "kafstyler" / "pc-opt")

    def test_config_file_override_merges_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cfg.json"
            path.write_text(json.dumps({
                "allowlist": [{"name": "MyApp", "busy_guard": ["Unity"]}],
                "cpu_idle_threshold_pct": 5.0,
                "budgets": {"idle_ram_target_mb": 4096},
            }), encoding="utf-8")
            cfg = pc.load_config(path)
        self.assertEqual([e["name"] for e in pc.get_allowlist(cfg)], ["MyApp"])
        self.assertEqual(cfg["cpu_idle_threshold_pct"], 5.0)
        self.assertEqual(cfg["budgets"]["idle_ram_target_mb"], 4096)
        self.assertEqual(cfg["budgets"]["vr_extra_free_target_mb"], 4096)
        self.assertIn("vrmonitor", cfg["busy_processes"])
        self.assertNotIn("Orca", cfg["busy_processes"])

    def test_invalid_config_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.json"
            path.write_text(json.dumps({"allowlist": "steam"}), encoding="utf-8")
            with self.assertRaises(ValueError):
                pc.load_config(path)
            path.write_text(json.dumps([1, 2]), encoding="utf-8")
            with self.assertRaises(ValueError):
                pc.load_config(path)


class SampleTests(TempDirCase):
    def test_mode_deterministic_priority(self):
        cfg = pc.load_config()
        self.assertEqual(pc.determine_mode(["explorer", "steam"], cfg), "idle")
        self.assertEqual(pc.determine_mode(["explorer", "codex"], cfg), "idle")
        self.assertEqual(pc.determine_mode(["explorer", "Unity"], cfg), "work")
        self.assertEqual(pc.determine_mode(["Unity", "VRCHat.exe"], cfg), "vr")
        custom = pc.deep_merge(cfg, {"vr_processes": ["MyHeadset"], "work_processes": ["MyEditor"]})
        self.assertEqual(pc.determine_mode(["myheadset", "myeditor"], custom), "vr")
        self.assertEqual(pc.determine_mode(["myeditor"], custom), "work")

    def test_desktop_resident_processes_do_not_trigger_vr_or_work_mode(self):
        cfg = pc.load_config()
        residents = [
            "PICO Connect", "PICO Connect.exe", "pico_connect",
            "VRCPet", "VRCPet.exe",
            "Orca", "Orca.exe", "orca-ide",
            "opencode", "codex", "claude",
            "tailscale-ipn", "tailscaled", "Everything", "explorer",
        ]
        self.assertEqual(pc.determine_mode(residents, cfg), "idle")
        self.assertEqual(pc.determine_mode(residents + ["vrmonitor.exe"], cfg), "vr")
        self.assertEqual(pc.determine_mode(residents + ["Unity.exe"], cfg), "work")

    def test_select_processes_top20_plus_candidates_dedup(self):
        cfg = pc.load_config()
        raw = [raw_proc(f"app{i}", i, ws_mb=1000 - i) for i in range(1, 30)]
        raw.append(raw_proc("steam", 101, ws_mb=5))
        raw.append(raw_proc("vrmonitor", 102, ws_mb=1))
        raw.append(raw_proc("Unity", 103, ws_mb=1))
        raw.append(raw_proc("Orca", 104, ws_mb=1))
        raw.append(raw_proc("tailscaled", 105, ws_mb=1))
        selected = pc.select_processes(raw, cfg)
        pids = [p["pid"] for p in selected]
        self.assertEqual(len(pids), len(set(pids)))
        self.assertEqual(len([p for p in selected if p["name"].startswith("app")]), 20)
        names = {pc.normalize_name(p["name"]) for p in selected}
        for expected in ("steam", "vrmonitor", "unity"):
            self.assertIn(expected, names)
        for resident in ("orca", "tailscaled"):
            self.assertNotIn(resident, names)
        # 上位20に既に含まれる候補は重複しない
        raw2 = [raw_proc("steam", 1, ws_mb=999)] + [raw_proc(f"z{i}", i + 2, ws_mb=1) for i in range(30)]
        selected2 = pc.select_processes(raw2, cfg)
        self.assertEqual(len([p for p in selected2 if p["pid"] == 1]), 1)

    def test_assemble_sample_fields_and_privacy(self):
        cfg = pc.load_config()
        raw = [
            raw_proc("steam", 10, ws_mb=300.5, cpu_seconds=12.3456, has_window=False),
            raw_proc("VRCHat", 11, ws_mb=5000),
            raw_proc("explorer", 12, ws_mb=50, has_window=True),
        ]
        os_snapshot = {
            "memory_mb": {"total": 32000.0, "available": 20000.0, "committed": 15000.5},
            "cpu_percent": 12.34,
            "process_count": 200,
            "uptime_seconds": 3600.5,
            "cpu_count": 16,
            "power_plan": {"guid": "abc", "name": "高性能"},
            "battery": None,
            "gpu": {"utilization_percent": 5.0, "memory_used_mb": 1000.0, "memory_total_mb": 12288.0, "power_draw_w": 40.0, "power_limit_w": 170.0},
            "processes": raw,
            "self_ws_bytes": 25 * pc.MB,
            "unavailable": ["battery"],
        }
        now = datetime(2026, 12, 19, 9, 30, 15, 123000)
        sample = pc.assemble_sample(cfg, os_snapshot, now=now, duration_ms=321.4, hostname="HOST")
        self.assertEqual(sample["ts"], "2026-12-19T09:30:15.123")
        self.assertEqual(sample["hostname"], "HOST")
        self.assertEqual(sample["uptime_seconds"], 3600.5)
        self.assertEqual(sample["mode"], "vr")
        system = sample["system"]
        self.assertEqual(system["total_mb"], 32000.0)
        self.assertEqual(system["available_mb"], 20000.0)
        self.assertEqual(system["used_mb"], 12000.0)
        self.assertEqual(system["committed_mb"], 15000.5)
        self.assertEqual(system["cpu_percent"], 12.34)
        self.assertEqual(system["process_count"], 200)
        self.assertEqual(system["power_plan_guid"], "abc")
        self.assertEqual(system["power_plan_name"], "高性能")
        self.assertEqual(sample["battery"], None)
        self.assertEqual(sample["gpu"]["power_draw_w"], 40.0)
        self.assertEqual(sample["collector_overhead"]["duration_ms"], 321.4)
        self.assertEqual(sample["collector_overhead"]["self_ws_mb"], 25.0)
        steam = [p for p in sample["processes"] if p["name"] == "steam"][0]
        self.assertEqual(steam["ws_mb"], 300.5)
        self.assertEqual(steam["cpu_seconds"], 12.346)
        self.assertEqual(steam["has_window"], False)
        for p in sample["processes"]:
            self.assertNotIn("command_line", p)
            self.assertNotIn("window_title", p)
            self.assertNotIn("title", p)
        encoded = json.dumps(sample, ensure_ascii=False)
        self.assertNotIn("cmdline", encoded)
        self.assertNotIn("CommandLine", encoded)

    def test_append_telemetry_utf8_jsonl_by_local_date(self):
        sample = {"ts": "2026-12-19T09:00:00+09:00", "mode": "idle", "note": "日本語"}
        now = datetime(2026, 12, 19, 9, 0, 0)
        path = pc.append_telemetry(self.tmp / "state", sample, now=now)
        self.assertEqual(path, self.tmp / "state" / "telemetry" / "20261219.jsonl")
        pc.append_telemetry(self.tmp / "state", {**sample, "mode": "work"}, now=now)
        lines = path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(json.loads(lines[0])["note"], "日本語")
        self.assertEqual(json.loads(lines[1])["mode"], "work")









class CheckTests(TempDirCase):
    def default_processes(self):
        return [proc_entry("steam", 100, ws_mb=400, cpu_seconds=10.0)]

    def pair(self, procs1, procs2, *, t1="2026-12-19T12:00:00.000+09:00", t2="2026-12-19T12:00:02.000+09:00", **kwargs):
        s1 = snapshot(ts=t1, processes=procs1, **kwargs)
        s2 = snapshot(ts=t2, processes=procs2, **kwargs)
        return s1, s2

    def test_eligible_process_exit_0(self):
        procs1 = self.default_processes()
        procs2 = [proc_entry("steam", 100, ws_mb=400, cpu_seconds=10.01)]
        report = pc.evaluate_check(pc.load_config(), *self.pair(procs1, procs2))
        self.assertFalse(report["noop"])
        self.assertEqual(report["decision"], "eligible")
        self.assertEqual(len(report["eligible"]), 1)
        item = report["eligible"][0]
        self.assertEqual(item["name"], "steam")
        self.assertEqual(item["pids"], [100])
        self.assertEqual(item["ws_total_mb"], 400.0)
        self.assertIn("reason", item)
        self.assertEqual(report["skipped"], [])
        self.assertEqual(report["budgets"]["idle_ram_target_mb"], 8192)
        self.assertEqual(report["memory"]["used_mb"], 6000.0)

    def test_noop_exit_1_via_cli_snapshot_array(self):
        procs1 = [raw_proc("explorer", 1)]
        procs2 = [raw_proc("explorer", 1)]
        s1, s2 = self.pair(procs1, procs2)
        path = self.write_json("snaps.json", [s1, s2])
        code, out, err = self.run_cli("check", "--from-snapshot", str(path))
        self.assertEqual(code, 1)
        report = json.loads(out)
        self.assertTrue(report["noop"])
        self.assertEqual(report["eligible"], [])

    def test_cli_eligible_exit_0_with_two_snapshot_files(self):
        a = self.write_json("a.json", snapshot(ts="2026-12-19T12:00:00.000+09:00", processes=[proc_entry("steam", 100, cpu_seconds=1.0)]))
        b = self.write_json("b.json", snapshot(ts="2026-12-19T12:00:02.000+09:00", processes=[proc_entry("steam", 100, cpu_seconds=1.01)]))
        code, out, err = self.run_cli("check", "--from-snapshot", str(a), "--from-snapshot", str(b))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["eligible"][0]["name"], "steam")

    def test_window_open_skipped(self):
        procs1 = [proc_entry("steam", 100, cpu_seconds=10.0, has_window=True)]
        procs2 = [proc_entry("steam", 100, cpu_seconds=10.01, has_window=True)]
        report = pc.evaluate_check(pc.load_config(), *self.pair(procs1, procs2))
        self.assertTrue(report["noop"])
        self.assertEqual(report["skipped"][0]["name"], "steam")
        self.assertTrue(any(r.startswith("window_open") for r in report["skipped"][0]["reasons"]))

    def test_high_cpu_skipped(self):
        procs1 = [proc_entry("steam", 100, cpu_seconds=10.0)]
        procs2 = [proc_entry("steam", 100, cpu_seconds=10.5)]
        report = pc.evaluate_check(pc.load_config(), *self.pair(procs1, procs2))
        self.assertTrue(report["noop"])
        reasons = report["skipped"][0]["reasons"]
        self.assertTrue(any(r.startswith("cpu_high") for r in reasons))
        self.assertAlmostEqual(report["skipped"][0]["cpu_percent"]["100"], 25.0, places=2)

    def test_cpu_threshold_per_core_normalized(self):
        procs1 = [proc_entry("steam", 100, cpu_seconds=10.0)]
        procs2 = [proc_entry("steam", 100, cpu_seconds=10.3)]
        s1, s2 = self.pair(procs1, procs2, cpu_count=16)
        report = pc.evaluate_check(pc.load_config(), s1, s2)
        # 0.3s / 2s / 16 cores = 0.9375% < 2%
        self.assertFalse(report["noop"])
        self.assertAlmostEqual(report["eligible"][0]["max_cpu_percent"], 0.9375, places=3)

    def test_group_all_processes_must_be_safe(self):
        procs1 = [proc_entry("steam", 100, cpu_seconds=10.0), proc_entry("steam", 101, cpu_seconds=10.0)]
        procs2 = [proc_entry("steam", 100, cpu_seconds=10.01), proc_entry("steam", 101, cpu_seconds=12.0)]
        report = pc.evaluate_check(pc.load_config(), *self.pair(procs1, procs2))
        self.assertTrue(report["noop"])
        self.assertEqual(report["skipped"][0]["pids"], [100, 101])
        self.assertTrue(any(r.startswith("cpu_high:101") for r in report["skipped"][0]["reasons"]))

    def test_single_snapshot_cpu_unknown_is_safe_skip(self):
        report = pc.evaluate_check(pc.load_config(), snapshot(processes=[proc_entry("steam", 100)]), None)
        self.assertTrue(report["noop"])
        self.assertTrue(any(r.startswith("cpu_unknown") for r in report["skipped"][0]["reasons"]))

    def test_single_snapshot_explicit_recent_cpu_supported(self):
        proc = proc_entry("steam", 100)
        proc["recent_cpu_percent"] = 0.5
        report = pc.evaluate_check(pc.load_config(), snapshot(processes=[proc]), None)
        self.assertFalse(report["noop"])

    def test_busy_guard_and_busy_processes_skip(self):
        procs1 = [proc_entry("steam", 100, cpu_seconds=10.0), proc_entry("vrmonitor", 200, cpu_seconds=1.0)]
        procs2 = [proc_entry("steam", 100, cpu_seconds=10.01), proc_entry("vrmonitor", 200, cpu_seconds=1.01)]
        report = pc.evaluate_check(pc.load_config(), *self.pair(procs1, procs2))
        self.assertTrue(report["noop"])
        reasons = report["skipped"][0]["reasons"]
        self.assertTrue(any(r.startswith("busy_guard") for r in reasons))
        self.assertTrue(any(r.startswith("busy_process") for r in reasons))
        custom = pc.deep_merge(pc.load_config(), {
            "allowlist": [{"name": "steam", "busy_guard": []}],
            "busy_processes": ["Orca"],
        })
        orca_procs1 = [proc_entry("steam", 100, cpu_seconds=10.0), proc_entry("Orca", 300, cpu_seconds=1.0)]
        orca_procs2 = [proc_entry("steam", 100, cpu_seconds=10.01), proc_entry("Orca", 300, cpu_seconds=1.01)]
        report2 = pc.evaluate_check(custom, *self.pair(orca_procs1, orca_procs2))
        self.assertTrue(report2["noop"])
        self.assertTrue(any(any("Orca" in r for r in item["reasons"]) for item in report2["skipped"]))
        self.assertEqual(report2["eligible"], [])

    def test_desktop_residents_do_not_block_steam_allowlist(self):
        residents = [
            proc_entry("PICO Connect", 201, cpu_seconds=10.0),
            proc_entry("PICO Connect", 202, cpu_seconds=10.0),
            proc_entry("VRCPet", 203, cpu_seconds=10.0),
            proc_entry("Orca", 204, cpu_seconds=10.0),
            proc_entry("Orca", 205, cpu_seconds=10.0),
            proc_entry("opencode", 206, cpu_seconds=10.0),
            proc_entry("codex", 207, cpu_seconds=10.0),
            proc_entry("tailscale-ipn", 208, cpu_seconds=10.0),
            proc_entry("tailscaled", 209, cpu_seconds=10.0),
            proc_entry("Everything", 210, cpu_seconds=10.0),
            proc_entry("explorer", 211, cpu_seconds=10.0),
        ]
        procs1 = [proc_entry("steam", 100, cpu_seconds=10.0)] + residents
        procs2 = [proc_entry("steam", 100, cpu_seconds=10.01)] + residents
        report = pc.evaluate_check(pc.load_config(), *self.pair(procs1, procs2))
        self.assertFalse(report["noop"])
        self.assertEqual(report["decision"], "eligible")
        self.assertEqual([item["name"] for item in report["eligible"]], ["steam"])
        self.assertEqual(report["skipped"], [])

    def test_real_vr_runtime_blocks_steam_allowlist(self):
        procs1 = [proc_entry("steam", 100, cpu_seconds=10.0), proc_entry("vrmonitor", 200, cpu_seconds=10.0)]
        procs2 = [proc_entry("steam", 100, cpu_seconds=10.01), proc_entry("vrmonitor", 200, cpu_seconds=10.0)]
        report = pc.evaluate_check(pc.load_config(), *self.pair(procs1, procs2))
        self.assertTrue(report["noop"])
        self.assertEqual(report["eligible"], [])
        self.assertEqual(report["skipped"][0]["name"], "steam")
        reasons = report["skipped"][0]["reasons"]
        self.assertTrue(any(r.startswith("busy_process") for r in reasons))
        self.assertTrue(any(r.startswith("busy_guard") for r in reasons))

    def test_custom_allowlist_threshold_and_busy_override(self):
        cfg = pc.deep_merge(pc.load_config(), {
            "allowlist": [{"name": "MyApp", "busy_guard": []}],
            "busy_processes": [],
            "cpu_idle_threshold_pct": 10.0,
        })
        procs1 = [proc_entry("myapp", 50, cpu_seconds=10.0)]
        procs2 = [proc_entry("myapp", 50, cpu_seconds=10.1)]  # 5% < 10%
        report = pc.evaluate_check(cfg, *self.pair(procs1, procs2))
        self.assertFalse(report["noop"])
        self.assertEqual(report["eligible"][0]["name"], "MyApp")
        cfg2 = pc.deep_merge(cfg, {"cpu_idle_threshold_pct": 4.0})
        report2 = pc.evaluate_check(cfg2, *self.pair(procs1, procs2))
        self.assertTrue(report2["noop"])

    def test_budget_exceeded_reported_without_changing_noop(self):
        cfg = pc.load_config()
        procs1 = [proc_entry("explorer", 1, cpu_seconds=1.0)]
        s_idle = snapshot(mode="idle", used_mb=9000.0, total_mb=32000.0, available_mb=23000.0, cpu_percent=25.0, processes=[proc_entry("explorer", 1)])
        report = pc.evaluate_check(cfg, s_idle, None)
        self.assertTrue(report["noop"])
        exceeded = {e["budget"] for e in report["budgets"]["exceeded"]}
        self.assertEqual(exceeded, {"idle_ram_target_mb", "idle_cpu_pct_target"})
        s_vr = snapshot(mode="vr", used_mb=29000.0, total_mb=32000.0, available_mb=3000.0, cpu_percent=50.0, processes=[])
        report_vr = pc.evaluate_check(cfg, s_vr, None)
        self.assertEqual([e["budget"] for e in report_vr["budgets"]["exceeded"]], ["vr_extra_free_target_mb"])
        self.assertTrue(report_vr["noop"])
        s_vr_ok = snapshot(mode="vr", available_mb=5000.0, processes=[])
        self.assertEqual(pc.evaluate_check(cfg, s_vr_ok, None)["budgets"]["exceeded"], [])
        # eligibleありでもbudget超過はnoop判定を変えない
        procs = [proc_entry("steam", 100, cpu_seconds=10.0)]
        s1, s2 = self.pair(procs, [proc_entry("steam", 100, cpu_seconds=10.01)], used_mb=9000.0, total_mb=32000.0, available_mb=23000.0)
        report2 = pc.evaluate_check(cfg, s1, s2)
        self.assertFalse(report2["noop"])
        self.assertEqual(report2["eligible"][0]["name"], "steam")
        self.assertIn("idle_ram_target_mb", [e["budget"] for e in report2["budgets"]["exceeded"]])

    def test_cli_config_override_and_invalid_config_exit_2(self):
        cfg_path = self.write_json("cfg.json", {"allowlist": ["Custom"], "busy_processes": [], "cpu_idle_threshold_pct": 2.0})
        s1, s2 = self.pair([proc_entry("custom", 9, cpu_seconds=1.0)], [proc_entry("custom", 9, cpu_seconds=1.01)])
        snap = self.write_json("snap.json", [s1, s2])
        code, out, err = self.run_cli("check", "--config", str(cfg_path), "--from-snapshot", str(snap))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["eligible"][0]["name"], "Custom")
        bad = self.write_json("bad.json", {"allowlist": 5})
        code, out, err = self.run_cli("check", "--config", str(bad), "--from-snapshot", str(snap))
        self.assertEqual(code, 2)
        self.assertIn("エラー", err)


    def test_check_from_missing_snapshot_exit_2(self):
        code, out, err = self.run_cli("check", "--from-snapshot", str(self.tmp / "missing.json"))
        self.assertEqual(code, 2)
        self.assertIn("エラー", err)



class ApplyTests(TempDirCase):
    def setUp(self):
        super().setUp()
        self.cfg = pc.load_config()
        self.now = datetime(2026, 12, 19, 12, 0, 0).astimezone()
        self.s1 = snapshot(ts="2026-12-19T12:00:00.000+09:00", processes=[proc_entry("steam", 100, ws_mb=400, cpu_seconds=10.0)])
        self.s2 = snapshot(ts="2026-12-19T12:00:02.000+09:00", processes=[proc_entry("steam", 100, ws_mb=400, cpu_seconds=10.01)])
        self.after_closed = snapshot(ts="2026-12-19T12:00:07.000+09:00", used_mb=5600.0, processes=[proc_entry("explorer", 5)])
        self.after_open = snapshot(ts="2026-12-19T12:00:07.000+09:00", processes=[proc_entry("steam", 100, ws_mb=400, cpu_seconds=10.02)])

    def test_apply_success_backup_before_close_and_manifest_log(self):
        events = []
        root = self.tmp / "backup"
        state = self.tmp / "state"

        def close_fn(pids):
            manifests = list(root.glob("*-pcopt/manifest.json"))
            events.append(("close", pids, len(manifests)))
            if manifests:
                data = json.loads(manifests[0].read_text(encoding="utf-8"))
                events.append(("manifest_actions", data["planned_actions"], data["targets"][0]["name"]))
            return [{"pid": 100, "requested": False, "error": None}]

        sampler = iter([self.s1, self.s2, self.after_closed])
        result = pc.run_apply(
            self.cfg, state, root,
            sample_interval=0, grace_seconds=0,
            sampler=lambda: next(sampler),
            close_fn=close_fn,
            force_fn=lambda pids: self.fail("force must not be called"),
            now_fn=lambda: self.now,
        )
        self.assertEqual(result["status"], "applied")
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(result["closed_pids"], [100])
        self.assertEqual(result["remaining_pids"], [])
        self.assertEqual(events[0][0], "close")
        self.assertEqual(events[0][1], [100])
        self.assertEqual(events[0][2], 1)  # closeより前にmanifestが存在
        self.assertEqual(events[1][1], [{"action": "close_main_window", "name": "steam", "pid": 100}])
        backup_dir = Path(result["backup_dir"])
        self.assertTrue((backup_dir / "manifest.json").is_file())
        manifest = json.loads((backup_dir / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["version"], 1)
        self.assertEqual(manifest["settings_changes"], [])
        self.assertEqual(manifest["hostname"], "TESTHOST")
        self.assertEqual(manifest["mode"], "idle")
        self.assertEqual(manifest["before"]["memory"]["used_mb"], 6000.0)
        self.assertEqual(manifest["before"]["settings"]["power_plan_name"], "Balanced")
        self.assertIn("processes", manifest["before"])
        self.assertEqual(manifest["targets"][0]["processes"][0]["pid"], 100)
        self.assertEqual(manifest["config"]["allowlist"][0]["name"], "steam")
        self.assertEqual(manifest["after"]["closed_pids"], [100])
        self.assertEqual(manifest["after"]["memory"]["used_mb"], 5600.0)
        self.assertEqual(manifest["result"]["status"], "applied")
        log_lines = (state / "log.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(log_lines), 1)
        log = json.loads(log_lines[0])
        self.assertEqual(log["status"], "applied")
        self.assertEqual(log["backup_dir"], str(backup_dir))


    def test_apply_noop_exit_1_without_backup(self):
        idle1 = snapshot(ts="2026-12-19T12:00:00.000+09:00", processes=[proc_entry("explorer", 5)])
        idle2 = snapshot(ts="2026-12-19T12:00:02.000+09:00", processes=[proc_entry("explorer", 5)])
        sampler = iter([idle1, idle2])
        result = pc.run_apply(
            self.cfg, self.tmp / "state", self.tmp / "backup",
            sampler=lambda: next(sampler),
            close_fn=lambda pids: self.fail("must not close"),
            sample_interval=0, grace_seconds=0,
            now_fn=lambda: self.now,
        )
        self.assertEqual(result["status"], "noop")
        self.assertEqual(result["exit_code"], 1)
        self.assertFalse((self.tmp / "backup").exists())
        self.assertFalse((self.tmp / "state").exists())

    def test_remaining_without_force_is_no_effect_exit_1(self):
        force_calls = []
        sampler = iter([self.s1, self.s2, self.after_open])
        result = pc.run_apply(
            self.cfg, self.tmp / "state", self.tmp / "backup",
            sampler=lambda: next(sampler),
            close_fn=lambda pids: [{"pid": 100, "requested": False, "error": None}],
            force_fn=lambda pids: force_calls.append(pids) or [],
            sample_interval=0, grace_seconds=0,
            now_fn=lambda: self.now,
        )
        self.assertEqual(result["status"], "no_effect")
        self.assertEqual(result["exit_code"], 1)
        self.assertEqual(result["remaining_pids"], [100])
        self.assertEqual(force_calls, [])
        manifest = json.loads(Path(result["manifest"]).read_text(encoding="utf-8"))
        self.assertEqual(manifest["result"]["status"], "no_effect")
        self.assertEqual(manifest["after"]["remaining_pids"], [100])

    def test_allow_force_requires_both_flag_and_config(self):
        cfg_force = pc.deep_merge(self.cfg, {"allow_force": True})
        # フラグのみ（config=false）では強制終了しない
        sampler = iter([self.s1, self.s2, self.after_open])
        result = pc.run_apply(
            self.cfg, self.tmp / "state", self.tmp / "backup",
            allow_force=True,
            sampler=lambda: next(sampler),
            close_fn=lambda pids: [{"pid": 100, "requested": False, "error": None}],
            force_fn=lambda pids: self.fail("must not force"),
            sample_interval=0, grace_seconds=0,
            now_fn=lambda: self.now,
        )
        self.assertEqual(result["exit_code"], 1)
        # 設定のみ（フラグなし）でも強制終了しない
        sampler = iter([self.s1, self.s2, self.after_open])
        result = pc.run_apply(
            cfg_force, self.tmp / "state", self.tmp / "backup2",
            allow_force=False,
            sampler=lambda: next(sampler),
            close_fn=lambda pids: [{"pid": 100, "requested": False, "error": None}],
            force_fn=lambda pids: self.fail("must not force"),
            sample_interval=0, grace_seconds=0,
            now_fn=lambda: self.now,
        )
        self.assertEqual(result["exit_code"], 1)
        # 両方明示時のみ強制終了
        force_calls = []
        after_forced = snapshot(ts="2026-12-19T12:00:12.000+09:00", used_mb=5500.0, processes=[])

        def force_fn(pids):
            force_calls.append(pids)
            return [{"pid": 100, "terminated": True, "error": None}]

        sampler = iter([self.s1, self.s2, self.after_open, after_forced])
        result = pc.run_apply(
            cfg_force, self.tmp / "state", self.tmp / "backup3",
            allow_force=True,
            sampler=lambda: next(sampler),
            close_fn=lambda pids: [{"pid": 100, "requested": False, "error": None}],
            force_fn=force_fn,
            sample_interval=0, grace_seconds=0,
            now_fn=lambda: self.now,
        )
        self.assertEqual(result["status"], "applied")
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(force_calls, [[100]])
        self.assertEqual(result["closed_pids"], [100])

    def test_after_sample_failure_is_error_not_success(self):
        def sampler():
            values = getattr(sampler, "n", 0)
            sampler.n = values + 1
            if values == 0:
                return self.s1
            if values == 1:
                return self.s2
            raise pc.CollectorError("sample failed")

        with self.assertRaises(pc.CollectorError):
            pc.run_apply(
                self.cfg, self.tmp / "state", self.tmp / "backup",
                sample_interval=0,
                grace_seconds=0,
                sampler=sampler,
                close_fn=lambda pids: [{"pid": 100, "requested": False, "error": None}],
                now_fn=lambda: self.now,
            )

    def test_graceful_request_error_is_exit_2(self):
        sampler = iter([self.s1, self.s2, self.after_open])
        with self.assertRaises(pc.CollectorError):
            pc.run_apply(
                self.cfg, self.tmp / "state", self.tmp / "backup",
                sample_interval=0,
                grace_seconds=0,
                sampler=lambda: next(sampler),
                close_fn=lambda pids: (_ for _ in ()).throw(pc.CollectorError("PS failed")),
                now_fn=lambda: self.now,
            )


    def test_sampling_failure_before_backup_exit_2(self):
        def sampler():
            raise pc.CollectorError("no powershell")

        with self.assertRaises(pc.CollectorError):
            pc.run_apply(
                self.cfg, self.tmp / "state", self.tmp / "backup",
                sample_interval=0,
                grace_seconds=0,
                sampler=sampler,
                close_fn=lambda pids: self.fail("must not close"),
                now_fn=lambda: self.now,
            )
        self.assertFalse((self.tmp / "backup").exists())




class RollbackTests(TempDirCase):
    def make_manifest(self, **overrides):
        manifest = {
            "version": 1,
            "created_at": "2026-12-19T12:00:00+09:00",
            "hostname": "TESTHOST",
            "mode": "idle",
            "settings_changes": [],
            "targets": [
                {"name": "steam", "pids": [100], "processes": [proc_entry("steam", 100)]},
                {"name": "upc", "pids": [101, 102], "processes": []},
            ],
            "planned_actions": [{"action": "close_main_window", "name": "steam", "pid": 100}],
            "result": {"status": "applied", "closed_pids": [100, 102]},
        }
        manifest.update(overrides)
        directory = self.tmp / "backup-1-pcopt"
        directory.mkdir(exist_ok=True)
        (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        return directory

    def test_rollback_valid_manifest_returns_restart_candidates(self):
        directory = self.make_manifest()
        code, out, err = self.run_cli("rollback", "--backup-dir", str(directory))
        self.assertEqual(code, 0)
        report = json.loads(out)
        self.assertTrue(report["valid"])
        self.assertFalse(report["settings_changed"])
        self.assertFalse(report["settings_restore"]["required"])
        candidates = {c["name"]: c for c in report["manual_restart_candidates"]}
        self.assertEqual(candidates["steam"]["closed_pids"], [100])
        self.assertTrue(candidates["steam"]["manual_restart_needed"])
        self.assertEqual(candidates["upc"]["closed_pids"], [102])

    def test_rollback_missing_or_broken_manifest_exit_2(self):
        code, out, err = self.run_cli("rollback", "--backup-dir", str(self.tmp / "nope"))
        self.assertEqual(code, 2)
        broken = self.tmp / "broken"
        broken.mkdir()
        (broken / "manifest.json").write_text("{not json", encoding="utf-8")
        code, out, err = self.run_cli("rollback", "--backup-dir", str(broken))
        self.assertEqual(code, 2)
        self.assertIn("エラー", err)

    def test_rollback_rejects_bad_version_or_settings_changes(self):
        for override in ({"version": 2}, {"targets": "bad"}, {"settings_changes": ["registry:foo"]}, {"planned_actions": None}):
            directory = self.tmp / ("case-" + str(abs(hash(str(override)))))
            directory.mkdir(parents=True, exist_ok=True)
            manifest = {"version": 1, "created_at": "2026-12-19T12:00:00+09:00", "targets": [], "planned_actions": [], "settings_changes": []}
            manifest.update(override)
            (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaises(ValueError):
                pc.rollback_manifest(directory)

    def test_rollback_after_real_apply_manifest(self):
        cfg = pc.load_config()
        s1 = snapshot(ts="2026-12-19T12:00:00.000+09:00", processes=[proc_entry("steam", 100, cpu_seconds=1.0)])
        s2 = snapshot(ts="2026-12-19T12:00:02.000+09:00", processes=[proc_entry("steam", 100, cpu_seconds=1.01)])
        after = snapshot(ts="2026-12-19T12:00:07.000+09:00", processes=[])
        sampler = iter([s1, s2, after])
        result = pc.run_apply(cfg, self.tmp / "state", self.tmp / "backups", sample_interval=0, grace_seconds=0,
                              sampler=lambda: next(sampler),
                              close_fn=lambda pids: [{"pid": 100, "requested": False, "error": None}])
        report = pc.rollback_manifest(result["backup_dir"])
        self.assertTrue(report["valid"])
        self.assertEqual(report["manual_restart_candidates"][0]["name"], "steam")


class SummarizeTests(TempDirCase):
    def test_median_percentile_and_slope_helpers(self):
        self.assertIsNone(pc.median([]))
        self.assertEqual(pc.median([1, 2, 3, 4]), 2.5)
        self.assertEqual(pc.median([3, 1, 2]), 2)
        self.assertEqual(pc.percentile([10, 20, 30, 40], 95), 40)
        self.assertEqual(pc.percentile(list(range(1, 21)), 95), 19)
        t0 = datetime(2026, 12, 19, 0, 0, 0)
        slope = pc.linear_slope_per_hour([(t0, 100.0), (t0 + timedelta(hours=2), 140.0), (t0 + timedelta(hours=4), 180.0)])
        self.assertAlmostEqual(slope, 20.0)
        self.assertIsNone(pc.linear_slope_per_hour([(t0, 1.0)]))
        self.assertIsNone(pc.linear_slope_per_hour([(t0, 1.0), (t0, 2.0)]))

    def test_summarize_stats_leak_corrupt_and_budgets(self):
        now = datetime.now().astimezone().replace(microsecond=0)
        files = {}

        def add(sample):
            day = sample["ts"][:10].replace("-", "")
            files.setdefault(day, []).append(json.dumps(sample, ensure_ascii=False))

        for index, (ws_leaky, ws_steady) in enumerate([(100.0, 10.0), (150.0, 20.0), (200.0, 30.0), (250.0, 40.0)]):
            ts = (now - timedelta(hours=12) + timedelta(hours=4 * index)).isoformat(timespec="milliseconds")
            add(snapshot(
                mode="idle", ts=ts, used_mb=9000.0, total_mb=32000.0, available_mb=23000.0,
                cpu_percent=15.0, committed_mb=None, power_plan_guid=None, power_plan_name=None,
                processes=[proc_entry("leaky", 200, ws_mb=ws_leaky), proc_entry("steady", 201, ws_mb=ws_steady)],
            ))
        add(snapshot(mode="vr", ts=(now - timedelta(hours=1)).isoformat(timespec="milliseconds"),
                     used_mb=29000.0, total_mb=32000.0, available_mb=3000.0, cpu_percent=50.0,
                     processes=[proc_entry("vrchat", 300, ws_mb=4000.0)]))
        add(snapshot(mode="work", ts=(now - timedelta(minutes=30)).isoformat(timespec="milliseconds"),
                     used_mb=10000.0, total_mb=32000.0, available_mb=22000.0, cpu_percent=80.0,
                     processes=[proc_entry("Unity", 301, ws_mb=3000.0)]))
        telemetry = self.tmp / "state" / "telemetry"
        telemetry.mkdir(parents=True)
        for idx, (day, lines) in enumerate(files.items()):
            suffix = "\n{broken json\n" if idx == 0 else "\n"
            (telemetry / f"{day}.jsonl").write_text("\n".join(lines) + suffix, encoding="utf-8")
        report = pc.summarize_telemetry(self.tmp / "state", 7, pc.load_config(), now=now)
        self.assertEqual(report["samples"], 6)
        self.assertEqual(report["corrupt_lines"], 1)
        self.assertEqual(report["samples_by_mode"], {"idle": 4, "vr": 1, "work": 1})
        self.assertEqual(report["leak_candidates"], ["leaky"])
        leaky = report["processes"]["leaky"]
        self.assertEqual(leaky["ws_mb"]["median"], 175.0)
        self.assertEqual(leaky["ws_mb"]["p95"], 250.0)
        self.assertEqual(leaky["ws_mb"]["max"], 250.0)
        self.assertAlmostEqual(leaky["slope_mb_per_hour"], 12.5, places=2)
        self.assertAlmostEqual(leaky["growth_mb_per_24h"], 300.0, places=1)
        self.assertTrue(leaky["leak_candidate"])
        steady = report["processes"]["steady"]
        self.assertEqual(steady["ws_mb"]["median"], 25.0)
        self.assertEqual(steady["ws_mb"]["p95"], 40.0)
        self.assertEqual(steady["ws_mb"]["max"], 40.0)
        self.assertFalse(steady["leak_candidate"])
        idle = report["mode_stats"]["idle"]
        self.assertEqual(idle["sample_count"], 4)
        self.assertEqual(idle["ram_used_mb_median"], 9000.0)
        self.assertEqual(idle["ram_used_mb_max"], 9000.0)
        self.assertEqual(idle["cpu_percent_median"], 15.0)
        self.assertEqual(report["mode_stats"]["vr"]["ram_available_mb_median"], 3000.0)
        self.assertEqual(report["mode_stats"]["work"]["cpu_percent_max"], 80.0)
        self.assertEqual(report["unavailable"]["battery_null"], 6)
        self.assertEqual(report["unavailable"]["gpu_null"], 6)
        self.assertEqual(report["unavailable"]["committed_mb_null"], 4)
        self.assertEqual(report["unavailable"]["power_plan_null"], 4)
        daily = report["daily_budget_exceeded"]
        self.assertEqual(sum(day["idle_ram_target_mb"] for day in daily.values()), 4)
        self.assertEqual(sum(day["idle_cpu_pct_target"] for day in daily.values()), 4)
        self.assertEqual(sum(day["vr_extra_free_target_mb"] for day in daily.values()), 1)
        self.assertIn("text", report)
        self.assertIn("leaky", report["text"])

    def test_summarize_cli_status_matches_exit_code(self):
        state = self.tmp / "state" / "telemetry"
        state.mkdir(parents=True)
        now = datetime.now().astimezone()
        sample = snapshot(mode="idle", ts=now.isoformat(timespec="milliseconds"), processes=[proc_entry("steam", 1, ws_mb=50.0)])
        log = state / f"{now.strftime('%Y%m%d')}.jsonl"
        log.write_text(json.dumps(sample) + "\n", encoding="utf-8")
        code, out, err = self.run_cli("summarize", "--state-dir", str(self.tmp / "state"), "--days", "2")
        self.assertEqual((code, json.loads(out)["status"]), (0, "ok"))
        log.write_text(json.dumps(sample) + "\nnot json\n", encoding="utf-8")
        code, out, err = self.run_cli("summarize", "--state-dir", str(self.tmp / "state"), "--days", "2")
        self.assertEqual(code, 2)
        report = json.loads(out)
        self.assertEqual(report["status"], "error")
        self.assertEqual(report["samples"], 1)
        self.assertEqual(report["corrupt_lines"], 1)
        self.assertIn("PCテレメトリ", report["text"])
        code, out, err = self.run_cli("summarize", "--state-dir", str(self.tmp / "missing"), "--days", "7")
        self.assertEqual(code, 1)
        empty = json.loads(out)
        self.assertEqual(empty["status"], "warn")
        self.assertEqual(empty["samples"], 0)
        self.assertEqual(empty["leak_candidates"], [])

    def test_unmeasured_values_are_warn_not_ok(self):
        now = datetime.now().astimezone()
        sample = snapshot(mode="idle", ts=now.isoformat(timespec="milliseconds"),
                          used_mb=None, cpu_percent=None, processes=[proc_entry("steam", 1, ws_mb=None, pws_mb=1.0)])
        check = pc.evaluate_check(pc.load_config(), sample)
        self.assertEqual(check["budgets"]["exceeded"], [])
        self.assertEqual(
            [(item["budget"], item["status"]) for item in check["budgets"]["unmeasured"]],
            [("idle_ram_target_mb", "warn"), ("idle_cpu_pct_target", "warn")],
        )
        vr = pc.evaluate_check(pc.load_config(), snapshot(mode="vr", available_mb=None))
        self.assertEqual([item["budget"] for item in vr["budgets"]["unmeasured"]], ["vr_extra_free_target_mb"])
        telemetry = self.tmp / "state" / "telemetry"
        telemetry.mkdir(parents=True)
        (telemetry / f"{now.strftime('%Y%m%d')}.jsonl").write_text(json.dumps(sample) + "\n", encoding="utf-8")
        code, out, err = self.run_cli("summarize", "--state-dir", str(self.tmp / "state"), "--days", "2")
        report = json.loads(out)
        self.assertEqual((code, report["status"]), (1, "warn"))
        self.assertEqual(report["unmeasured_budgets"],
                         {"leak_mb_per_24h": 1, "idle_ram_target_mb": 1, "idle_cpu_pct_target": 1})

    def test_summarize_budget_exceeded_exit_1_and_bad_config_exit_2(self):
        now = datetime.now().astimezone()
        telemetry = self.tmp / "state" / "telemetry"
        telemetry.mkdir(parents=True)
        sample = snapshot(ts=now.isoformat(timespec="milliseconds"), used_mb=9000.0)
        (telemetry / f"{now.strftime('%Y%m%d')}.jsonl").write_text(json.dumps(sample) + "\n", encoding="utf-8")
        code, out, err = self.run_cli("summarize", "--state-dir", str(self.tmp / "state"), "--days", "2")
        self.assertEqual((code, json.loads(out)["status"]), (1, "warn"))
        bad = self.write_json("bad.json", {"allowlist": "steam"})
        code, out, err = self.run_cli("summarize", "--config", str(bad), "--state-dir", str(self.tmp / "state"))
        self.assertEqual((code, json.loads(out)["status"]), (2, "error"))

    def test_summarize_ignores_old_files_outside_days(self):
        now = datetime.now().astimezone()
        old_ts = now - timedelta(days=30)
        telemetry = self.tmp / "state" / "telemetry"
        telemetry.mkdir(parents=True)
        old_sample = snapshot(ts=old_ts.isoformat(timespec="milliseconds"), processes=[proc_entry("steam", 1)])
        (telemetry / f"{old_ts.strftime('%Y%m%d')}.jsonl").write_text(json.dumps(old_sample) + "\n", encoding="utf-8")
        report = pc.summarize_telemetry(self.tmp / "state", 3, pc.load_config(), now=now)
        self.assertEqual(report["samples"], 0)


class UncaughtExceptionExitTests(TempDirCase):
    """入口の excepthook は子プロセスでだけ効くため、実際に起動して確かめる。"""

    def run_script(self, *argv):
        isolated = {key: str(self.tmp) for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP")}
        return subprocess.run(
            [sys.executable, "-B", pc.__file__, *argv],
            capture_output=True, encoding="utf-8", env={**os.environ, **isolated}, timeout=60, check=False,
        )

    def assert_crash_exit_2(self, proc, exc_name):
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertIn("Traceback", proc.stderr)
        self.assertIn(exc_name, proc.stderr)
        self.assertEqual(proc.stdout, "")

    def test_check_uncaught_type_error_is_not_noop_exit_1(self):
        snap = self.write_json("snap.json", {"processes": 5})
        proc = self.run_script("check", "--from-snapshot", str(snap))
        self.assert_crash_exit_2(proc, "TypeError")

    def test_summarize_uncaught_attribute_error_is_not_warn_exit_1(self):
        telemetry = self.tmp / "state" / "telemetry"
        telemetry.mkdir(parents=True)
        now = datetime.now().astimezone()
        sample = {"ts": now.isoformat(timespec="milliseconds"), "mode": "idle", "system": "broken"}
        (telemetry / f"{now.strftime('%Y%m%d')}.jsonl").write_text(json.dumps(sample) + "\n", encoding="utf-8")
        proc = self.run_script("summarize", "--state-dir", str(self.tmp / "state"), "--days", "2")
        self.assert_crash_exit_2(proc, "AttributeError")


if __name__ == "__main__":
    unittest.main()
