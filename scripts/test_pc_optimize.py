from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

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

    def test_take_sample_measures_overhead(self):
        cfg = pc.load_config()
        os_snapshot = {
            "memory_mb": {"total": 1000.0, "available": 500.0, "committed": None},
            "cpu_percent": 1.0,
            "process_count": 1,
            "processes": [raw_proc("steam", 1)],
            "self_ws_bytes": 10 * pc.MB,
        }
        ticks = iter([10.0, 10.25])
        with patch.object(pc.time, "perf_counter", side_effect=lambda: next(ticks)):
            sample = pc.take_sample(cfg, os_collector=lambda: os_snapshot)
        self.assertEqual(sample["collector_overhead"]["duration_ms"], 250.0)
        self.assertEqual(sample["mode"], "idle")

    def test_collect_os_snapshot_collects_optional_parts(self):
        data = {
            "memory_mb": {"total": 32768.0, "available": 20000.0, "committed": 12000.0},
            "cpu_percent": 4.0,
            "process_count": 1,
            "uptime_seconds": 99.0,
            "battery": None,
            "gpu": None,
            "self_ws_bytes": 123,
            "processes": [raw_proc("steam", 7)],
        }
        with patch.object(pc.os, "name", "nt"), \
                patch.object(pc, "run_powershell_json", return_value=data) as run_ps, \
                patch.object(pc, "collect_power_plan", return_value=("guid-1", "Plan")), \
                patch.object(pc, "collect_gpu", return_value={"utilization_percent": 1.0, "memory_used_mb": 2.0, "memory_total_mb": 3.0, "power_draw_w": None, "power_limit_w": None}):
            snap = pc.collect_os_snapshot(4321)
        self.assertEqual(run_ps.call_args.kwargs["env"]["KAFSTYLER_PC_OPT_SELF_PID"], "4321")
        self.assertEqual(snap["power_plan"], {"guid": "guid-1", "name": "Plan"})
        self.assertEqual(snap["gpu"]["memory_total_mb"], 3.0)
        self.assertEqual(snap["unavailable"], ["battery"])
        self.assertEqual(snap["cpu_count"], pc.os.cpu_count())

    def test_run_powershell_json_reads_utf8_with_bom(self):
        payload = json.dumps({"name": "高パフォーマンス"}, ensure_ascii=False).encode("utf-8-sig")
        completed = SimpleNamespace(returncode=0, stdout=payload, stderr=b"")
        with patch.object(pc.os, "name", "nt"), \
                patch.object(pc.shutil, "which", return_value="powershell.exe"), \
                patch.object(pc.subprocess, "run", return_value=completed) as run:
            result = pc.run_powershell_json("script")
        self.assertEqual(result, {"name": "高パフォーマンス"})
        args = run.call_args.args[0]
        self.assertEqual(args[0], "powershell.exe")
        self.assertIn("-NoProfile", args)
        self.assertEqual(args[-1], "script")
        self.assertIn("UTF8Encoding", pc.POWERSHELL_COLLECT_SCRIPT)

    def test_run_powershell_json_failure_raises(self):
        completed = SimpleNamespace(returncode=1, stdout=b"", stderr="失敗".encode("utf-8"))
        with patch.object(pc.os, "name", "nt"), \
                patch.object(pc.shutil, "which", return_value="powershell.exe"), \
                patch.object(pc.subprocess, "run", return_value=completed):
            with self.assertRaises(pc.CollectorError) as ctx:
                pc.run_powershell_json("script")
        self.assertIn("失敗", str(ctx.exception))

    def test_power_plan_parse_utf8_and_cp932(self):
        text = "Power Scheme GUID: 381b4222-f694-41f0-9685-ff5bb260df2e  (Balanced)"
        self.assertEqual(pc.parse_power_plan(text), ("381b4222-f694-41f0-9685-ff5bb260df2e", "Balanced"))
        jp = "電源プランの GUID: 381b4222-f694-41f0-9685-ff5bb260df2e  (バランス)"
        completed = SimpleNamespace(returncode=0, stdout=jp.encode("cp932"), stderr=b"")
        with patch.object(pc, "run_command", return_value=completed):
            guid, name = pc.collect_power_plan()
        self.assertEqual(guid, "381b4222-f694-41f0-9685-ff5bb260df2e")
        self.assertEqual(name, "バランス")
        self.assertEqual(pc.parse_power_plan("no guid here"), (None, None))

    def test_collect_gpu_parses_nvidia_smi(self):
        completed = SimpleNamespace(returncode=0, stdout=b"12, 1024, 12288, 45.5, 170.0\n", stderr=b"")
        with patch.object(pc.shutil, "which", return_value=None), \
                patch.object(pc.Path, "is_file", return_value=True), \
                patch.object(pc, "run_command", return_value=completed) as run:
            gpu = pc.collect_gpu(which=lambda _: r"C:\fake\nvidia-smi.exe")
        self.assertEqual(gpu, {"utilization_percent": 12.0, "memory_used_mb": 1024.0, "memory_total_mb": 12288.0, "power_draw_w": 45.5, "power_limit_w": 170.0})
        self.assertIn("nvidia-smi", run.call_args.args[0][0])

    def test_cli_sample_writes_telemetry_and_failure_exits_2(self):
        sample = snapshot(processes=[proc_entry("steam", 1)])
        with patch.object(pc, "take_sample", return_value=sample):
            code, out, err = self.run_cli("sample", "--state-dir", str(self.tmp / "s"))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["mode"], "idle")
        files = list((self.tmp / "s" / "telemetry").glob("*.jsonl"))
        self.assertEqual(len(files), 1)
        self.assertEqual(json.loads(files[0].read_text(encoding="utf-8").splitlines()[0])["hostname"], "TESTHOST")
        with patch.object(pc, "take_sample", side_effect=pc.CollectorError("取得失敗")):
            code, out, err = self.run_cli("sample", "--state-dir", str(self.tmp / "bad"))
        self.assertEqual(code, 2)
        self.assertIn("取得失敗", err)
        self.assertFalse((self.tmp / "bad" / "telemetry").exists())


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

    def test_cli_live_check_samples_twice_and_sleeps(self):
        cfg_path = self.write_json("cfg.json", {"sample_interval_seconds": 0.5})
        s1 = snapshot(ts="2026-12-19T12:00:00.000+09:00", processes=[proc_entry("steam", 100, cpu_seconds=1.0)])
        s2 = snapshot(ts="2026-12-19T12:00:00.500+09:00", processes=[proc_entry("steam", 100, cpu_seconds=1.001)])
        sleeps = []
        with patch.object(pc, "take_sample", side_effect=[s1, s2]) as take, \
                patch.object(pc.time, "sleep", side_effect=sleeps.append):
            code, out, err = self.run_cli("check", "--config", str(cfg_path))
        self.assertEqual(code, 0)
        self.assertEqual(take.call_count, 2)
        self.assertEqual(sleeps, [0.5])

    def test_check_from_missing_snapshot_exit_2(self):
        code, out, err = self.run_cli("check", "--from-snapshot", str(self.tmp / "missing.json"))
        self.assertEqual(code, 2)
        self.assertIn("エラー", err)

    def test_check_does_not_write_state(self):
        state = self.tmp / "state"
        cfg_path = self.write_json("cfg.json", {"sample_interval_seconds": 0.1})
        with patch.object(pc, "take_sample", side_effect=pc.CollectorError("must not sample without snapshot")):
            code, out, err = self.run_cli("check", "--config", str(cfg_path), "--from-snapshot", str(self.write_json("s.json", snapshot())))
        self.assertEqual(code, 1)
        self.assertFalse(state.exists())
        self.assertFalse(self.tmp.joinpath("telemetry").exists())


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

        sleeps = []
        sampler = iter([self.s1, self.s2, self.after_closed])
        result = pc.run_apply(
            self.cfg, state, root,
            sampler=lambda: next(sampler),
            close_fn=close_fn,
            force_fn=lambda pids: self.fail("force must not be called"),
            sleeper=sleeps.append,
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
        self.assertIn(2.0, sleeps)  # 2回サンプル間隔。grace=5はafter_closed取得前にも呼ばれる
        self.assertEqual(sleeps.count(5.0), 1)

    def test_backup_failure_changes_nothing(self):
        called = []
        state = self.tmp / "state"

        def close_fn(pids):
            called.append(pids)
            return []

        sampler = iter([self.s1, self.s2, self.after_closed])
        with patch.object(pc, "write_json_atomic", side_effect=OSError("disk full")):
            result = pc.run_apply(
                self.cfg, state, self.tmp / "backup",
                sampler=lambda: next(sampler),
                close_fn=close_fn,
                sleeper=lambda _: None,
                now_fn=lambda: self.now,
            )
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["exit_code"], 2)
        self.assertIn("disk full", result["error"])
        self.assertEqual(called, [])
        log_lines = (state / "log.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(json.loads(log_lines[0])["status"], "error")

    def test_apply_noop_exit_1_without_backup(self):
        idle1 = snapshot(ts="2026-12-19T12:00:00.000+09:00", processes=[proc_entry("explorer", 5)])
        idle2 = snapshot(ts="2026-12-19T12:00:02.000+09:00", processes=[proc_entry("explorer", 5)])
        sampler = iter([idle1, idle2])
        result = pc.run_apply(
            self.cfg, self.tmp / "state", self.tmp / "backup",
            sampler=lambda: next(sampler),
            close_fn=lambda pids: self.fail("must not close"),
            sleeper=lambda _: None,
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
            sleeper=lambda _: None,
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
            sleeper=lambda _: None,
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
            sleeper=lambda _: None,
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
            sleeper=lambda _: None,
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

        result = pc.run_apply(
            self.cfg, self.tmp / "state", self.tmp / "backup",
            sampler=sampler,
            close_fn=lambda pids: [{"pid": 100, "requested": False, "error": None}],
            sleeper=lambda _: None,
            now_fn=lambda: self.now,
        )
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["exit_code"], 2)
        self.assertTrue(any("実行後サンプル" in e for e in result["errors"]))
        manifest = json.loads(Path(result["manifest"]).read_text(encoding="utf-8"))
        self.assertIsNone(manifest["after"])
        self.assertEqual(manifest["result"]["exit_code"], 2)

    def test_graceful_request_error_is_exit_2(self):
        sampler = iter([self.s1, self.s2, self.after_open])
        result = pc.run_apply(
            self.cfg, self.tmp / "state", self.tmp / "backup",
            sampler=lambda: next(sampler),
            close_fn=lambda pids: (_ for _ in ()).throw(pc.CollectorError("PS failed")),
            sleeper=lambda _: None,
            now_fn=lambda: self.now,
        )
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["exit_code"], 2)
        self.assertTrue(any("通常終了要求" in e for e in result["errors"]))

    def test_manifest_update_failure_is_exit_2(self):
        sampler = iter([self.s1, self.s2, self.after_closed])
        real_write = pc.write_json_atomic
        calls = []

        def flaky(path, data):
            calls.append(path)
            if len(calls) >= 2:
                raise OSError("cannot update manifest")
            return real_write(path, data)

        with patch.object(pc, "write_json_atomic", side_effect=flaky):
            result = pc.run_apply(
                self.cfg, self.tmp / "state", self.tmp / "backup",
                sampler=lambda: next(sampler),
                close_fn=lambda pids: [{"pid": 100, "requested": False, "error": None}],
                sleeper=lambda _: None,
                now_fn=lambda: self.now,
            )
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["exit_code"], 2)
        self.assertTrue(any("manifest更新" in e for e in result["errors"]))

    def test_sampling_failure_before_backup_exit_2(self):
        def sampler():
            raise pc.CollectorError("no powershell")

        result = pc.run_apply(
            self.cfg, self.tmp / "state", self.tmp / "backup",
            sampler=sampler,
            close_fn=lambda pids: self.fail("must not close"),
            sleeper=lambda _: None,
            now_fn=lambda: self.now,
        )
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["exit_code"], 2)
        self.assertIn("no powershell", result["error"])
        self.assertFalse((self.tmp / "backup").exists())

    def test_powershell_process_helpers_and_non_windows_rejection(self):
        with patch.object(pc.os, "name", "nt"), patch.object(pc, "run_powershell_json", return_value=[{"pid": 5, "requested": False, "error": None}]) as runner:
            result = pc.request_graceful_close([5])
        self.assertEqual(result[0]["pid"], 5)
        self.assertIn("CloseMainWindow", runner.call_args.args[0])
        self.assertIn("@(5)", runner.call_args.args[0])
        with patch.object(pc.os, "name", "posix"):
            with self.assertRaises(pc.CollectorError):
                pc.request_graceful_close([5])
            with self.assertRaises(pc.CollectorError):
                pc.force_terminate([5])

    def test_apply_cli_prints_json_and_returns_exit_code(self):
        result = {"status": "noop", "exit_code": 1}
        with patch.object(pc, "run_apply", return_value=result) as run:
            code, out, err = self.run_cli("apply", "--state-dir", str(self.tmp / "s"), "--backup-root", str(self.tmp / "b"))
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out), result)
        self.assertTrue(run.call_args.kwargs["allow_force"] is False)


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
        result = pc.run_apply(cfg, self.tmp / "state", self.tmp / "backups", sampler=lambda: next(sampler),
                              close_fn=lambda pids: [{"pid": 100, "requested": False, "error": None}],
                              sleeper=lambda _: None)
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
        for day, lines in files.items():
            (telemetry / f"{day}.jsonl").write_text("\n".join(lines) + "\n{broken json\n", encoding="utf-8")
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

    def test_summarize_cli_exit_0_and_empty_state(self):
        state = self.tmp / "state" / "telemetry"
        state.mkdir(parents=True)
        now = datetime.now().astimezone()
        sample = snapshot(mode="idle", ts=now.isoformat(timespec="milliseconds"), processes=[proc_entry("steam", 1, ws_mb=50.0)])
        (state / f"{now.strftime('%Y%m%d')}.jsonl").write_text(json.dumps(sample) + "\nnot json\n", encoding="utf-8")
        code, out, err = self.run_cli("summarize", "--state-dir", str(self.tmp / "state"), "--days", "2")
        self.assertEqual(code, 0)
        report = json.loads(out)
        self.assertEqual(report["samples"], 1)
        self.assertEqual(report["corrupt_lines"], 1)
        self.assertIn("PCテレメトリ", report["text"])
        code, out, err = self.run_cli("summarize", "--state-dir", str(self.tmp / "missing"), "--days", "7")
        self.assertEqual(code, 0)
        empty = json.loads(out)
        self.assertEqual(empty["samples"], 0)
        self.assertEqual(empty["leak_candidates"], [])

    def test_summarize_ignores_old_files_outside_days(self):
        now = datetime.now().astimezone()
        old_ts = now - timedelta(days=30)
        telemetry = self.tmp / "state" / "telemetry"
        telemetry.mkdir(parents=True)
        old_sample = snapshot(ts=old_ts.isoformat(timespec="milliseconds"), processes=[proc_entry("steam", 1)])
        (telemetry / f"{old_ts.strftime('%Y%m%d')}.jsonl").write_text(json.dumps(old_sample) + "\n", encoding="utf-8")
        report = pc.summarize_telemetry(self.tmp / "state", 3, pc.load_config(), now=now)
        self.assertEqual(report["samples"], 0)


if __name__ == "__main__":
    unittest.main()
