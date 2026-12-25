#!/usr/bin/env python3
"""PCメモリ・電力最適化の0トークン計測/チェックCLI（Windows向け、追加依存なし）。

sample: 読み取り専用で1サンプルをJSONLへ追記する。
check: 読み取り専用で安全に終了できる候補だけを判定する（既定モード）。
apply: 明示時のみバックアップを先に作り、許可リスト対象へ通常終了を要求する。
rollback: manifestを検証し、手動再起動候補を返す（v1は設定変更なし）。
summarize: telemetry JSONLを0トークンで集計する。
    終了コードはstatusと一致（0=ok 予算内、1=warn 超過か欠測、2=error 破損行・読取不能などの失敗）。
"""
from __future__ import annotations

import argparse
import copy
import json
import locale
import math
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import time
from datetime import datetime, timedelta
from typing import Any

MB = 1024.0 * 1024.0
GUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")

VR_RUNTIME_PROCESSES = [
    "vrmonitor", "vrserver", "vrcompositor", "vrdashboard",
    "vrchat", "VRCHat", "steamvr", "virtual desktop",
]
VR_GUARD = list(VR_RUNTIME_PROCESSES)

DEFAULT_CONFIG: dict[str, Any] = {
    "allowlist": [
        {"name": "steam", "busy_guard": list(VR_GUARD)},
        {"name": "steamwebhelper", "busy_guard": list(VR_GUARD)},
        {"name": "CreatorCompanion", "busy_guard": list(VR_GUARD)},
        {"name": "upc", "busy_guard": list(VR_GUARD)},
        {"name": "UplayWebCore", "busy_guard": list(VR_GUARD)},
    ],
    "busy_processes": list(VR_RUNTIME_PROCESSES),
    "vr_processes": list(VR_RUNTIME_PROCESSES),
    "work_processes": [
        "Unity", "UnityHub", "blender", "devenv", "msbuild", "cargo", "rustc",
    ],
    "cpu_idle_threshold_pct": 2.0,
    "sample_interval_seconds": 2.0,
    "exit_grace_seconds": 5.0,
    "allow_force": False,
    "budgets": {
        "idle_ram_target_mb": 8192,
        "vr_extra_free_target_mb": 4096,
        "idle_cpu_pct_target": 10.0,
        "leak_mb_per_24h": 200,
    },
}


class CollectorError(RuntimeError):
    """OS情報の取得や適用に失敗したときの簡潔なエラー。"""


# ---------------------------------------------------------------------------
# 設定・名前・パス
# ---------------------------------------------------------------------------

def normalize_name(name: Any) -> str:
    value = str(name or "").strip().casefold()
    if value.endswith(".exe"):
        value = value[:-4]
    return value


def deep_merge(base: Any, override: Any) -> Any:
    if not isinstance(override, dict):
        return copy.deepcopy(override)
    result = copy.deepcopy(base) if isinstance(base, dict) else {}
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def validate_config(config: Any) -> dict[str, Any]:
    if not isinstance(config, dict):
        raise ValueError("設定はJSONオブジェクトである必要があります")
    allowlist = config.get("allowlist")
    if not isinstance(allowlist, list):
        raise ValueError("allowlistは配列である必要があります")
    for entry in allowlist:
        if isinstance(entry, str) and entry.strip():
            continue
        if isinstance(entry, dict) and isinstance(entry.get("name"), str) and entry["name"].strip():
            guard = entry.get("busy_guard", [])
            if not isinstance(guard, list) or not all(isinstance(x, str) for x in guard):
                raise ValueError("busy_guardは文字列の配列である必要があります")
            continue
        raise ValueError("allowlistの各要素は名前または{name, busy_guard}である必要があります")
    for key in ("busy_processes", "vr_processes", "work_processes"):
        value = config.get(key)
        if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
            raise ValueError(f"{key}は文字列の配列である必要があります")
    for key in ("cpu_idle_threshold_pct", "sample_interval_seconds", "exit_grace_seconds"):
        if not isinstance(config.get(key), (int, float)) or isinstance(config.get(key), bool):
            raise ValueError(f"{key}は数値である必要があります")
    budgets = config.get("budgets")
    if not isinstance(budgets, dict):
        raise ValueError("budgetsはオブジェクトである必要があります")
    for key in ("idle_ram_target_mb", "vr_extra_free_target_mb", "idle_cpu_pct_target", "leak_mb_per_24h"):
        if not isinstance(budgets.get(key), (int, float)) or isinstance(budgets.get(key), bool):
            raise ValueError(f"budgets.{key}は数値である必要があります")
    return config


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    config = copy.deepcopy(DEFAULT_CONFIG)
    if path:
        raw = Path(path).read_text(encoding="utf-8")
        override = json.loads(raw)
        if not isinstance(override, dict):
            raise ValueError("設定ファイルはJSONオブジェクトである必要があります")
        config = deep_merge(config, override)
    return validate_config(config)


def default_state_dir(platform: str | None = None, env: dict[str, str] | None = None) -> Path:
    platform = os.name if platform is None else platform
    env = os.environ if env is None else env
    if platform == "nt":
        local = env.get("LOCALAPPDATA")
        base = Path(local) if local else Path.home() / "AppData" / "Local"
        return base / "Kafstyler" / "pc-opt"
    return Path.home() / ".cache" / "kafstyler" / "pc-opt"


def default_backup_root(platform: str | None = None, env: dict[str, str] | None = None) -> Path:
    platform = os.name if platform is None else platform
    env = os.environ if env is None else env
    if platform == "nt":
        profile = env.get("USERPROFILE")
        base = Path(profile) if profile else Path.home()
    else:
        base = Path.home()
    return base / "PCOpt-Backup"


def get_allowlist(config: dict[str, Any]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for entry in config.get("allowlist", []):
        if isinstance(entry, str):
            result.append({"name": entry, "busy_guard": []})
        else:
            result.append({"name": str(entry["name"]), "busy_guard": [str(x) for x in entry.get("busy_guard", [])]})
    return result


# ---------------------------------------------------------------------------
# 純粋なサンプル組み立て・モード判定
# ---------------------------------------------------------------------------

def determine_mode(process_names: list[str], config: dict[str, Any]) -> str:
    names = {normalize_name(n) for n in process_names if normalize_name(n)}
    vr = {normalize_name(x) for x in config.get("vr_processes", [])}
    work = {normalize_name(x) for x in config.get("work_processes", [])}
    if names & vr:
        return "vr"
    if names & work:
        return "work"
    return "idle"


def _round(value: Any, digits: int = 2) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return round(float(value), digits)
    except (TypeError, ValueError):
        return None


def candidate_name_set(config: dict[str, Any]) -> set[str]:
    names = {normalize_name(e["name"]) for e in get_allowlist(config)}
    for key in ("busy_processes", "vr_processes", "work_processes"):
        names.update(normalize_name(x) for x in config.get(key, []))
    names.discard("")
    return names


def convert_process(proc: dict[str, Any]) -> dict[str, Any]:
    ws = float(proc.get("ws_bytes") or 0)
    pws = float(proc.get("private_ws_bytes") or 0)
    cpu_seconds = proc.get("cpu_seconds")
    return {
        "name": str(proc.get("name") or ""),
        "pid": int(proc["pid"]),
        "ppid": int(proc["ppid"]) if proc.get("ppid") is not None else None,
        "ws_mb": round(ws / MB, 2),
        "private_ws_mb": round(pws / MB, 2),
        "cpu_seconds": round(float(cpu_seconds), 3) if cpu_seconds is not None else None,
        "handles": proc.get("handles"),
        "threads": proc.get("threads"),
        "has_window": bool(proc.get("has_window", False)),
        "start_time": proc.get("start_time"),
    }


def select_processes(raw_processes: list[dict[str, Any]], config: dict[str, Any], top_n: int = 20) -> list[dict[str, Any]]:
    """WorkingSet上位20＋許可リスト/VR/work/busy系候補をpidで重複排除して返す。"""
    valid = [p for p in raw_processes if isinstance(p, dict) and p.get("pid") is not None]
    ordered = sorted(valid, key=lambda p: float(p.get("ws_bytes") or 0), reverse=True)
    chosen: dict[int, dict[str, Any]] = {}
    for proc in ordered[:top_n]:
        chosen[int(proc["pid"])] = proc
    candidates = candidate_name_set(config)
    for proc in valid:
        if normalize_name(proc.get("name")) in candidates:
            chosen.setdefault(int(proc["pid"]), proc)
    result = [convert_process(p) for p in chosen.values()]
    result.sort(key=lambda p: (-p["ws_mb"], p["pid"]))
    return result


def assemble_sample(
    config: dict[str, Any],
    os_snapshot: dict[str, Any],
    *,
    now: datetime | None = None,
    duration_ms: float = 0.0,
    hostname: str | None = None,
) -> dict[str, Any]:
    now = now or datetime.now().astimezone()
    raw_processes = [p for p in (os_snapshot.get("processes") or []) if isinstance(p, dict)]
    processes = select_processes(raw_processes, config)
    mode = determine_mode([str(p.get("name") or "") for p in raw_processes], config)
    memory = os_snapshot.get("memory_mb") or {}
    total = _round(memory.get("total"))
    available = _round(memory.get("available"))
    used = round(total - available, 2) if total is not None and available is not None else None
    power_plan = os_snapshot.get("power_plan") or {}
    self_ws = os_snapshot.get("self_ws_bytes")
    return {
        "ts": now.isoformat(timespec="milliseconds"),
        "hostname": hostname or os_snapshot.get("hostname") or socket.gethostname(),
        "uptime_seconds": _round(os_snapshot.get("uptime_seconds")),
        "mode": mode,
        "system": {
            "total_mb": total,
            "available_mb": available,
            "used_mb": used,
            "committed_mb": _round(memory.get("committed")),
            "cpu_percent": _round(os_snapshot.get("cpu_percent")),
            "process_count": os_snapshot.get("process_count"),
            "cpu_count": os_snapshot.get("cpu_count") or os.cpu_count(),
            "power_plan_guid": power_plan.get("guid"),
            "power_plan_name": power_plan.get("name"),
        },
        "battery": os_snapshot.get("battery"),
        "gpu": os_snapshot.get("gpu"),
        "processes": processes,
        "collector_overhead": {
            "duration_ms": round(float(duration_ms), 1),
            "self_ws_mb": _round(float(self_ws) / MB) if self_ws is not None else None,
        },
        "unavailable": list(os_snapshot.get("unavailable") or []),
    }


# ---------------------------------------------------------------------------
# OS境界（PowerShell / powercfg / nvidia-smi）: テストではここをモックする
# ---------------------------------------------------------------------------

POWERSHELL_COLLECT_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
function ToIso($d) {
  if ($null -eq $d) { return $null }
  try { return $d.ToUniversalTime().ToString('o') } catch { return $null }
}
$os = Get-CimInstance Win32_OperatingSystem
$totalKb = [double]$os.TotalVisibleMemorySize
$freeKb = [double]$os.FreePhysicalMemory
$virtTotalKb = [double]$os.TotalVirtualMemorySize
$virtFreeKb = [double]$os.FreeVirtualMemory
$committed = $null
if ($virtTotalKb -gt 0 -and $virtFreeKb -ge 0) { $committed = ($virtTotalKb - $virtFreeKb) / 1024.0 }
$uptime = $null
try { $uptime = ((Get-Date) - $os.LastBootUpTime).TotalSeconds } catch {}
$cpuAvg = $null
try {
  $cpu = Get-CimInstance Win32_Processor | Measure-Object -Property LoadPercentage -Average
  if ($null -ne $cpu.Average) { $cpuAvg = [double]$cpu.Average }
} catch {}
$parents = @{}
try {
  Get-CimInstance Win32_Process -Property ProcessId,ParentProcessId -ErrorAction SilentlyContinue | ForEach-Object {
    $parents[[int]$_.ProcessId] = [int]$_.ParentProcessId
  }
} catch {}
$battery = $null
try {
  $bat = Get-CimInstance Win32_Battery -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($null -ne $bat) {
    $battery = [pscustomobject]@{ percent = $bat.EstimatedChargeRemaining; status = $bat.BatteryStatus }
  }
} catch {}
$selfPid = 0
[void][int]::TryParse($env:KAFSTYLER_PC_OPT_SELF_PID, [ref]$selfPid)
$selfWs = $null
$all = @(Get-Process -ErrorAction SilentlyContinue)
$procs = @(foreach ($p in $all) {
  $ws = 0
  try { $ws = [int64]$p.WorkingSet64 } catch {}
  $pws = 0
  try { $pws = [int64]$p.PrivateMemorySize64 } catch {}
  $hw = $false
  try { $hw = ($p.MainWindowHandle -ne 0) } catch {}
  $cpuSec = $null
  try { if ($null -ne $p.CPU) { $cpuSec = [double]$p.CPU } } catch {}
  $threads = $null
  try { $threads = $p.Threads.Count } catch {}
  $handles = $null
  try { $handles = [int]$p.HandleCount } catch {}
  $start = $null
  try { $start = ToIso $p.StartTime } catch {}
  $procId = [int]$p.Id
  $ppid = $null
  if ($parents.ContainsKey($procId)) { $ppid = $parents[$procId] }
  if ($procId -eq $selfPid) { $selfWs = $ws }
  [pscustomobject]@{
    name = $p.ProcessName
    pid = $procId
    ppid = $ppid
    ws_bytes = $ws
    private_ws_bytes = $pws
    cpu_seconds = $cpuSec
    handles = $handles
    threads = $threads
    has_window = $hw
    start_time = $start
  }
})
$result = [pscustomobject]@{
  memory_mb = [pscustomobject]@{ total = $totalKb / 1024.0; available = $freeKb / 1024.0; committed = $committed }
  cpu_percent = $cpuAvg
  process_count = $all.Count
  uptime_seconds = $uptime
  battery = $battery
  self_ws_bytes = $selfWs
  processes = $procs
}
ConvertTo-Json -InputObject $result -Depth 5 -Compress
"""

GRACEFUL_CLOSE_SCRIPT = r"""
$ErrorActionPreference = 'Continue'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$ids = @(__PIDS__)
$results = @(foreach ($procId in $ids) {
  $p = Get-Process -Id $procId -ErrorAction SilentlyContinue
  if ($null -eq $p) { [pscustomobject]@{ pid = $procId; requested = $false; error = 'not_running' }; continue }
  try {
    $ok = $p.CloseMainWindow()
    [pscustomobject]@{ pid = $procId; requested = [bool]$ok; error = $null }
  } catch {
    [pscustomobject]@{ pid = $procId; requested = $false; error = $_.Exception.Message }
  }
})
ConvertTo-Json -InputObject @($results) -Depth 3 -Compress
"""

FORCE_TERMINATE_SCRIPT = r"""
$ErrorActionPreference = 'Continue'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$ids = @(__PIDS__)
$results = @(foreach ($procId in $ids) {
  $p = Get-Process -Id $procId -ErrorAction SilentlyContinue
  if ($null -eq $p) { [pscustomobject]@{ pid = $procId; terminated = $false; error = 'not_running' }; continue }
  try {
    Stop-Process -Id $procId -Force -ErrorAction Stop
    [pscustomobject]@{ pid = $procId; terminated = $true; error = $null }
  } catch {
    [pscustomobject]@{ pid = $procId; terminated = $false; error = $_.Exception.Message }
  }
})
ConvertTo-Json -InputObject @($results) -Depth 3 -Compress
"""


def run_command(argv: list[str], timeout: float = 20.0) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(argv, capture_output=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        raise CollectorError(f"コマンドがタイムアウトしました: {argv[0]}") from exc
    except OSError as exc:
        raise CollectorError(f"コマンドを実行できません ({argv[0]}): {exc}") from exc


def run_powershell_json(script: str, timeout: float = 60.0, env: dict[str, str] | None = None) -> Any:
    if os.name != "nt":
        raise CollectorError("PowerShellの実行にはWindowsが必要です")
    exe = shutil.which("powershell.exe") or shutil.which("powershell") or "powershell.exe"
    run_env = dict(os.environ)
    if env:
        run_env.update(env)
    try:
        proc = subprocess.run(
            [exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
            capture_output=True, timeout=timeout, check=False, env=run_env,
        )
    except subprocess.TimeoutExpired as exc:
        raise CollectorError("PowerShellがタイムアウトしました") from exc
    except OSError as exc:
        raise CollectorError(f"PowerShellを起動できません: {exc}") from exc
    if proc.returncode != 0:
        stderr = proc.stderr.decode("utf-8-sig", errors="replace").strip().replace("\n", " ")
        raise CollectorError(f"PowerShellが失敗しました (exit {proc.returncode}): {stderr[:300]}")
    text = proc.stdout.decode("utf-8-sig", errors="replace").strip()
    if not text:
        raise CollectorError("PowerShellの出力が空です")
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise CollectorError(f"PowerShellのJSONを解釈できません: {exc}") from exc


def decode_console(data: bytes) -> str:
    encodings = ["utf-8", locale.getpreferredencoding(False), "mbcs", "cp932", "latin-1"]
    for encoding in encodings:
        try:
            return data.decode(encoding)
        except (UnicodeDecodeError, LookupError):  # TRUSTED: try next Windows console codepage when decoding subprocess output
            continue
    return data.decode("utf-8", errors="replace")


def parse_power_plan(text: str) -> tuple[str | None, str | None]:
    match = GUID_RE.search(text or "")
    if not match:
        return None, None
    guid = match.group(0).lower()
    name = text[match.end():].strip()
    name = name.strip("()（） ").strip()
    if not name:
        prefix = text[:match.start()].strip().rstrip(":：").strip()
        name = prefix or None
    return guid, name


def collect_power_plan() -> tuple[str | None, str | None]:
    proc = run_command(["powercfg", "/getactivescheme"], timeout=10)
    if proc.returncode != 0:
        return None, None
    text = decode_console(proc.stdout or b"")
    return parse_power_plan(text)


def collect_gpu(which=shutil.which) -> dict[str, Any] | None:
    candidates: list[str] = []
    found = which("nvidia-smi")
    if found:
        candidates.append(found)
    if os.name == "nt":
        candidates.append(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "nvidia-smi.exe"))
        candidates.append(r"C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe")
    seen: set[str] = set()
    for exe in candidates:
        if not exe or exe in seen:
            continue
        seen.add(exe)
        if not Path(exe).is_file():
            continue
        try:
            proc = run_command(
                [exe, "--query-gpu=utilization.gpu,memory.used,memory.total,power.draw,power.limit",
                 "--format=csv,noheader,nounits"],
                timeout=10,
            )
        except CollectorError:  # TRUSTED: optional hardware counter unavailable on this host
            continue
        if proc.returncode != 0:
            continue
        text = (proc.stdout or b"").decode("utf-8", errors="replace").strip()
        if not text:
            continue
        parts = [x.strip() for x in text.splitlines()[0].split(",")]

        def num(value: str) -> float | None:
            try:
                return round(float(value), 2)
            except ValueError:
                return None

        if len(parts) < 3:
            continue
        utilization, used, total = num(parts[0]), num(parts[1]), num(parts[2])
        if utilization is None and used is None and total is None:
            continue
        return {
            "utilization_percent": utilization,
            "memory_used_mb": used,
            "memory_total_mb": total,
            "power_draw_w": num(parts[3]) if len(parts) > 3 else None,
            "power_limit_w": num(parts[4]) if len(parts) > 4 else None,
        }
    return None


def collect_os_snapshot(self_pid: int | None = None) -> dict[str, Any]:
    if os.name != "nt":
        raise CollectorError("sampleの実収集はWindows（PowerShell）向けです")
    self_pid = os.getpid() if self_pid is None else self_pid
    data = run_powershell_json(POWERSHELL_COLLECT_SCRIPT, timeout=60, env={"KAFSTYLER_PC_OPT_SELF_PID": str(self_pid)})
    if not isinstance(data, dict):
        raise CollectorError("PowerShellの収集結果がオブジェクトではありません")
    processes = data.get("processes")
    if processes is None:
        processes = []
    elif isinstance(processes, dict):
        processes = [processes]
    if not isinstance(processes, list):
        raise CollectorError("PowerShellのプロセス一覧が配列ではありません")
    data["processes"] = processes
    unavailable: list[str] = []
    power_plan = {"guid": None, "name": None}
    try:
        guid, name = collect_power_plan()
        power_plan = {"guid": guid, "name": name}
    except CollectorError:  # TRUSTED: optional power/battery collector unavailable on this host
        pass
    if power_plan["guid"] is None and power_plan["name"] is None:
        unavailable.append("power_plan")
    data["power_plan"] = power_plan
    if data.get("battery") is None:
        unavailable.append("battery")
    gpu = collect_gpu()
    data["gpu"] = gpu
    if gpu is None:
        unavailable.append("gpu")
    data["unavailable"] = unavailable
    data["cpu_count"] = os.cpu_count()
    return data


def take_sample(config: dict[str, Any], os_collector=None) -> dict[str, Any]:
    collector = os_collector or collect_os_snapshot
    started = time.perf_counter()
    snapshot = collector()
    duration_ms = (time.perf_counter() - started) * 1000.0
    return assemble_sample(config, snapshot, duration_ms=duration_ms)


def append_telemetry(state_dir: str | Path, sample: dict[str, Any], now: datetime | None = None) -> Path:
    now = now or datetime.now().astimezone()
    directory = Path(state_dir) / "telemetry"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{now.strftime('%Y%m%d')}.jsonl"
    line = json.dumps(sample, ensure_ascii=False, separators=(",", ":"))
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(line + "\n")
    return path


def append_log(state_dir: str | Path, entry: dict[str, Any]) -> str | None:
    try:
        directory = Path(state_dir)
        directory.mkdir(parents=True, exist_ok=True)
        with (directory / "log.jsonl").open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n")
        return None
    except OSError as exc:
        return f"log.jsonlへ追記できません: {exc}"


# ---------------------------------------------------------------------------
# check: 判定
# ---------------------------------------------------------------------------

def parse_ts(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.astimezone()
    return parsed


def _effective_interval(config: dict[str, Any], first: dict[str, Any], second: dict[str, Any] | None) -> float:
    if second is not None:
        t1, t2 = parse_ts(first.get("ts")), parse_ts(second.get("ts"))
        if t1 and t2:
            delta = (t2 - t1).total_seconds()
            if delta > 0:
                return delta
    fallback = float(config.get("sample_interval_seconds", 2.0))
    return fallback if fallback > 0 else 1.0


def compute_recent_cpu(
    first: dict[str, Any] | None,
    second: dict[str, Any],
    interval_seconds: float,
    cpu_count: int,
) -> dict[int, float | None]:
    first_cpu: dict[int, float | None] = {}
    if first is not None:
        for proc in first.get("processes") or []:
            if not isinstance(proc, dict) or proc.get("pid") is None:
                continue
            value = proc.get("cpu_seconds")
            try:
                first_cpu[int(proc["pid"])] = float(value) if value is not None else None
            except (TypeError, ValueError):
                first_cpu[int(proc["pid"])] = None
    result: dict[int, float | None] = {}
    for proc in second.get("processes") or []:
        if not isinstance(proc, dict) or proc.get("pid") is None:
            continue
        pid = int(proc["pid"])
        explicit = proc.get("recent_cpu_percent")
        if first is None and isinstance(explicit, (int, float)) and not isinstance(explicit, bool):
            result[pid] = round(float(explicit), 4)
            continue
        current = proc.get("cpu_seconds")
        try:
            c2 = float(current) if current is not None else None
        except (TypeError, ValueError):
            c2 = None
        c1 = first_cpu.get(pid)
        if c1 is None or c2 is None or cpu_count <= 0 or interval_seconds <= 0:
            result[pid] = None
            continue
        delta = c2 - c1
        if delta < -0.001:
            result[pid] = None
            continue
        pct = max(0.0, delta) / interval_seconds / cpu_count * 100.0
        result[pid] = round(pct, 4)
    return result


def evaluate_budgets(config: dict[str, Any], sample: dict[str, Any]) -> list[dict[str, Any]]:
    budgets = config.get("budgets", {})
    modes = sample.get("mode") or determine_mode([], config)
    system = sample.get("system") or {}
    used = system.get("used_mb")
    available = system.get("available_mb")
    cpu = system.get("cpu_percent")
    exceeded: list[dict[str, Any]] = []
    if modes == "idle":
        limit = budgets.get("idle_ram_target_mb")
        if limit is not None and used is not None and float(used) > float(limit):
            exceeded.append({"budget": "idle_ram_target_mb", "actual_mb": used, "limit_mb": limit, "mode": modes})
        cpu_limit = budgets.get("idle_cpu_pct_target")
        if cpu_limit is not None and cpu is not None and float(cpu) > float(cpu_limit):
            exceeded.append({"budget": "idle_cpu_pct_target", "actual_percent": cpu, "limit_percent": cpu_limit, "mode": modes})
    if modes == "vr":
        limit = budgets.get("vr_extra_free_target_mb")
        if limit is not None and available is not None and float(available) < float(limit):
            exceeded.append({"budget": "vr_extra_free_target_mb", "actual_available_mb": available, "target_available_mb": limit, "mode": modes})
    return exceeded


def find_unmeasured_budgets(config: dict[str, Any], sample: dict[str, Any]) -> list[dict[str, Any]]:
    """測定値が欠けて判定できない予算を返す。欠測は予算内とみなさない。"""
    mode = sample.get("mode") or determine_mode([], config)
    system = sample.get("system") or {}
    required = {
        "idle": (("idle_ram_target_mb", "used_mb"), ("idle_cpu_pct_target", "cpu_percent")),
        "vr": (("vr_extra_free_target_mb", "available_mb"),),
    }
    return [
        {"budget": budget, "status": "warn", "mode": mode}
        for budget, field in required.get(mode, ())
        if system.get(field) is None
    ]


def evaluate_check(
    config: dict[str, Any],
    first: dict[str, Any] | None,
    second: dict[str, Any] | None = None,
    *,
    interval_seconds: float | None = None,
    cpu_count: int | None = None,
) -> dict[str, Any]:
    current = second if second is not None else first
    if current is None:
        raise ValueError("スナップショットがありません")
    processes = [p for p in (current.get("processes") or []) if isinstance(p, dict) and p.get("pid") is not None]
    mode = current.get("mode") or determine_mode([str(p.get("name") or "") for p in processes], config)
    interval = interval_seconds if interval_seconds is not None else _effective_interval(config, first or {}, second)
    cores = cpu_count or (current.get("system") or {}).get("cpu_count") or os.cpu_count() or 1
    try:
        cores = max(1, int(cores))
    except (TypeError, ValueError):
        cores = 1
    cpu_map = compute_recent_cpu(first if second is not None else None, current, interval, cores)
    threshold = float(config.get("cpu_idle_threshold_pct", 2.0))

    all_norm = [normalize_name(p.get("name")) for p in processes]
    busy_set = {normalize_name(x) for x in config.get("busy_processes", [])}
    eligible: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    seen_groups: set[str] = set()
    for entry in get_allowlist(config):
        group_norm = normalize_name(entry["name"])
        if group_norm in seen_groups:
            continue
        seen_groups.add(group_norm)
        group = [p for p in processes if normalize_name(p.get("name")) == group_norm]
        if not group:
            continue
        pids = sorted(int(p["pid"]) for p in group)
        guard_set = {normalize_name(x) for x in entry.get("busy_guard", [])}
        busy_hits = sorted({str(p.get("name")) for p, n in zip(processes, all_norm)
                            if n in busy_set and n != group_norm})
        guard_hits = sorted({str(p.get("name")) for p, n in zip(processes, all_norm)
                             if n in guard_set and n != group_norm})
        reasons: list[str] = []
        if busy_hits:
            reasons.append("busy_process:" + ",".join(busy_hits))
        if guard_hits:
            reasons.append("busy_guard:" + ",".join(guard_hits))
        window_pids = sorted(int(p["pid"]) for p in group if bool(p.get("has_window", False)))
        if window_pids:
            reasons.append("window_open:" + ",".join(str(x) for x in window_pids))
        cpu_detail: dict[str, float | None] = {}
        unknown_pids: list[int] = []
        high_pids: list[int] = []
        for p in group:
            pid = int(p["pid"])
            pct = cpu_map.get(pid)
            cpu_detail[str(pid)] = pct
            if pct is None:
                unknown_pids.append(pid)
            elif pct >= threshold:
                high_pids.append(pid)
        if unknown_pids:
            reasons.append("cpu_unknown:" + ",".join(str(x) for x in sorted(unknown_pids)))
        if high_pids:
            reasons.append("cpu_high:" + ",".join(str(x) for x in sorted(high_pids)))
        ws_total = round(sum(float(p.get("ws_mb") or 0) for p in group), 2)
        pws_total = round(sum(float(p.get("private_ws_mb") or 0) for p in group), 2)
        if reasons:
            skipped.append({
                "name": entry["name"],
                "pids": pids,
                "ws_total_mb": ws_total,
                "private_ws_total_mb": pws_total,
                "reasons": reasons,
                "cpu_percent": cpu_detail,
            })
        else:
            known = [cpu_detail[str(pid)] for pid in pids if cpu_detail.get(str(pid)) is not None]
            eligible.append({
                "name": entry["name"],
                "pids": pids,
                "ws_total_mb": ws_total,
                "private_ws_total_mb": pws_total,
                "max_cpu_percent": round(max(known), 4) if known else None,
                "reason": f"全{len(pids)}プロセスがウィンドウなし・直近CPU {threshold}%未満・busyガード不在",
            })
    memory_source = current.get("system") or {}
    memory = {
        "used_mb": memory_source.get("used_mb"),
        "total_mb": memory_source.get("total_mb"),
        "available_mb": memory_source.get("available_mb"),
    }
    budgets_targets = dict(config.get("budgets", {}))
    exceeded = evaluate_budgets(config, current)
    noop = len(eligible) == 0
    return {
        "mode": mode,
        "memory": memory,
        "budgets": {**budgets_targets, "exceeded": exceeded, "unmeasured": find_unmeasured_budgets(config, current)},
        "eligible": eligible,
        "skipped": skipped,
        "noop": noop,
        "decision": "noop" if noop else "eligible",
        "sample_ts": current.get("ts"),
    }


# ---------------------------------------------------------------------------
# apply / rollback
# ---------------------------------------------------------------------------

def request_graceful_close(pids: list[int], timeout: float = 30.0) -> list[dict[str, Any]]:
    if not pids:
        return []
    if os.name != "nt":
        raise CollectorError("applyはWindowsのプロセスAPIが必要です")
    ids = ",".join(str(int(p)) for p in pids)
    script = GRACEFUL_CLOSE_SCRIPT.replace("__PIDS__", ids)
    data = run_powershell_json(script, timeout=timeout)
    if isinstance(data, dict):
        data = [data]
    return list(data or [])


def force_terminate(pids: list[int], timeout: float = 30.0) -> list[dict[str, Any]]:
    if not pids:
        return []
    if os.name != "nt":
        raise CollectorError("applyはWindowsのプロセスAPIが必要です")
    ids = ",".join(str(int(p)) for p in pids)
    script = FORCE_TERMINATE_SCRIPT.replace("__PIDS__", ids)
    data = run_powershell_json(script, timeout=timeout)
    if isinstance(data, dict):
        data = [data]
    return list(data or [])


def write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def create_backup_dir(backup_root: str | Path, now: datetime) -> Path:
    root = Path(backup_root)
    root.mkdir(parents=True, exist_ok=True)
    stem = now.strftime("%Y%m%d-%H%M%S")
    for index in range(1000):
        suffix = "-pcopt" if index == 0 else f"-pcopt-{index}"
        candidate = root / (stem + suffix)
        try:
            candidate.mkdir()
            return candidate
        except FileExistsError:  # TRUSTED: backup directory name already exists; try next suffix
            continue
    raise OSError("バックアップディレクトリを確保できません")


def _memory_view(sample: dict[str, Any] | None) -> dict[str, Any] | None:
    if sample is None:
        return None
    system = sample.get("system") or {}
    return {
        "used_mb": system.get("used_mb"),
        "total_mb": system.get("total_mb"),
        "available_mb": system.get("available_mb"),
        "committed_mb": system.get("committed_mb"),
    }


def run_apply(
    config: dict[str, Any],
    state_dir: str | Path,
    backup_root: str | Path,
    *,
    sample_interval: float | None = None,
    grace_seconds: float | None = None,
    allow_force: bool = False,
    sampler=None,
    close_fn=None,
    force_fn=None,
    now_fn=None,
) -> dict[str, Any]:
    interval = float(sample_interval if sample_interval is not None else config.get("sample_interval_seconds", 2.0))
    grace = float(grace_seconds if grace_seconds is not None else config.get("exit_grace_seconds", 5.0))
    sampler = sampler or (lambda: take_sample(config))
    close_fn = close_fn or request_graceful_close
    force_fn = force_fn or force_terminate
    now_fn = now_fn or (lambda: datetime.now().astimezone())

    def log(entry: dict[str, Any]) -> str | None:
        payload = {"ts": now_fn().isoformat(timespec="seconds"), "action": "apply", **entry}
        return append_log(state_dir, payload)

    first = sampler()
    if interval > 0:
        time.sleep(interval)  # TRUSTED: bounded telemetry sampling interval requested by --interval
    second = sampler()

    report = evaluate_check(config, first, second)

    if report["noop"]:
        return {
            "status": "noop",
            "exit_code": 1,
            "mode": report["mode"],
            "memory": report["memory"],
            "report": report,
            "warnings": [],
        }

    second_processes = {int(p["pid"]): p for p in (second.get("processes") or []) if isinstance(p, dict) and p.get("pid") is not None}
    targets: list[dict[str, Any]] = []
    planned_actions: list[dict[str, Any]] = []
    for item in report["eligible"]:
        pids = sorted(int(p) for p in item["pids"])
        targets.append({
            "name": item["name"],
            "pids": pids,
            "ws_total_mb": item.get("ws_total_mb"),
            "processes": [second_processes[pid] for pid in pids if pid in second_processes],
        })
        for pid in pids:
            planned_actions.append({"action": "close_main_window", "name": item["name"], "pid": pid})

    force_allowed = bool(allow_force and config.get("allow_force", False))
    created = now_fn()
    system = second.get("system") or {}
    manifest: dict[str, Any] = {
        "version": 1,
        "created_at": created.isoformat(timespec="seconds"),
        "hostname": second.get("hostname") or socket.gethostname(),
        "mode": report["mode"],
        "settings_changes": [],
        "allow_force": force_allowed,
        "config": {
            "allowlist": get_allowlist(config),
            "busy_processes": list(config.get("busy_processes", [])),
            "cpu_idle_threshold_pct": config.get("cpu_idle_threshold_pct"),
            "allow_force": bool(config.get("allow_force", False)),
        },
        "before": {
            "memory": _memory_view(second),
            "settings": {
                "power_plan_guid": system.get("power_plan_guid"),
                "power_plan_name": system.get("power_plan_name"),
                "battery": second.get("battery"),
            },
            "system": system,
            "processes": second.get("processes") or [],
        },
        "targets": targets,
        "planned_actions": planned_actions,
    }

    backup_dir = create_backup_dir(backup_root, created)
    manifest_path = backup_dir / "manifest.json"
    write_json_atomic(manifest_path, manifest)
    verified = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(verified, dict) or verified.get("version") != 1 or not verified.get("targets"):
        raise OSError("manifestの検証に失敗しました")

    all_pids = sorted({pid for target in targets for pid in target["pids"]})
    graceful_results: list[dict[str, Any]] = []
    force_results: list[dict[str, Any]] = []
    errors: list[str] = []
    graceful_results = close_fn(all_pids)
    if not isinstance(graceful_results, list):
        graceful_results = [graceful_results]
    for item in graceful_results:
        if not isinstance(item, dict):
            continue
        err = item.get("error")
        if err and err != "not_running":
            errors.append(f"通常終了要求 pid {item.get('pid')}: {err}")

    if grace > 0:
        time.sleep(grace)  # TRUSTED: bounded OS process shutdown grace wait before re-checking PID

    after: dict[str, Any] | None = sampler()

    def remaining_from(sample: dict[str, Any] | None, pids: set[int]) -> list[int]:
        if sample is None:
            return sorted(pids)
        present = {int(p["pid"]) for p in (sample.get("processes") or []) if isinstance(p, dict) and p.get("pid") is not None}
        return sorted(pids & present)

    remaining = remaining_from(after, set(all_pids))
    if after is not None and remaining and force_allowed:
        force_results = force_fn(remaining)
        if not isinstance(force_results, list):
            force_results = [force_results]
        for item in force_results:
            if isinstance(item, dict) and item.get("error") and item.get("error") != "not_running" and not item.get("terminated"):
                errors.append(f"強制終了 pid {item.get('pid')}: {item.get('error')}")
        if grace > 0:
            time.sleep(grace)  # TRUSTED: bounded OS process kill grace wait before final PID verification
        resampled = sampler()
        if resampled is not None:
            after = resampled
            remaining = remaining_from(after, set(all_pids))

    closed = sorted(set(all_pids) - set(remaining)) if after is not None else []
    if errors or after is None:
        status, exit_code = "error", 2
    elif closed:
        status, exit_code = "applied", 0
    else:
        status, exit_code = "no_effect", 1

    after_processes = []
    if after is not None:
        after_pids = set(all_pids)
        after_processes = [p for p in (after.get("processes") or []) if isinstance(p, dict) and p.get("pid") in after_pids]
    manifest["after"] = None if after is None else {
        "sampled_at": after.get("ts"),
        "memory": _memory_view(after),
        "remaining_pids": remaining,
        "closed_pids": closed,
        "processes": after_processes,
    }
    manifest["result"] = {
        "status": status,
        "exit_code": exit_code,
        "completed_at": now_fn().isoformat(timespec="seconds"),
        "graceful_requests": graceful_results,
        "force_requests": force_results,
        "errors": errors,
    }
    write_json_atomic(manifest_path, manifest)

    log_warning = log({
        "status": status,
        "exit_code": exit_code,
        "backup_dir": str(backup_dir),
        "mode": report["mode"],
        "targets": [{"name": t["name"], "pids": t["pids"]} for t in targets],
        "closed_pids": closed,
        "remaining_pids": remaining,
        "memory_before": _memory_view(second),
        "memory_after": _memory_view(after),
        "errors": errors,
    })
    warnings = [log_warning] if log_warning else []
    return {
        "status": status,
        "exit_code": exit_code,
        "mode": report["mode"],
        "backup_dir": str(backup_dir),
        "manifest": str(manifest_path),
        "targets": [{"name": t["name"], "pids": t["pids"]} for t in targets],
        "memory_before": _memory_view(second),
        "memory_after": _memory_view(after),
        "closed_pids": closed,
        "remaining_pids": remaining,
        "graceful_requests": graceful_results,
        "force_requests": force_results,
        "errors": errors,
        "warnings": warnings,
    }


def validate_manifest(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("manifestはJSONオブジェクトである必要があります")
    if data.get("version") != 1:
        raise ValueError("未対応のmanifest versionです")
    if not isinstance(data.get("created_at"), str) or not data["created_at"]:
        raise ValueError("created_atがありません")
    targets = data.get("targets")
    if not isinstance(targets, list):
        raise ValueError("targetsがありません")
    for target in targets:
        if not isinstance(target, dict) or not isinstance(target.get("name"), str):
            raise ValueError("targetsの形式が不正です")
        pids = target.get("pids")
        if not isinstance(pids, list) or not all(isinstance(x, int) and not isinstance(x, bool) for x in pids):
            raise ValueError("targets.pidsの形式が不正です")
    planned = data.get("planned_actions")
    if not isinstance(planned, list):
        raise ValueError("planned_actionsがありません")
    changes = data.get("settings_changes", [])
    if not isinstance(changes, list):
        raise ValueError("settings_changesの形式が不正です")
    if changes:
        raise ValueError("v1 rollbackは設定変更を含むmanifestを扱えません")
    return data


def rollback_manifest(backup_dir: str | Path) -> dict[str, Any]:
    directory = Path(backup_dir)
    manifest_path = directory / "manifest.json"
    if not manifest_path.is_file():
        raise ValueError(f"manifest.jsonが見つかりません: {directory}")
    try:
        raw = manifest_path.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"manifest.jsonを読めません: {exc}") from exc
    manifest = validate_manifest(data)
    result = manifest.get("result") if isinstance(manifest.get("result"), dict) else {}
    closed = result.get("closed_pids") if isinstance(result.get("closed_pids"), list) else []
    closed_set = {p for p in closed if isinstance(p, int)}
    candidates: list[dict[str, Any]] = []
    for target in manifest["targets"]:
        pids = [int(p) for p in target["pids"]]
        if closed_set:
            was_closed = [p for p in pids if p in closed_set]
        else:
            was_closed = list(pids)
        candidates.append({
            "name": target["name"],
            "pids": pids,
            "closed_pids": was_closed,
            "manual_restart_needed": bool(was_closed),
        })
    return {
        "backup_dir": str(directory),
        "valid": True,
        "created_at": manifest["created_at"],
        "hostname": manifest.get("hostname"),
        "mode": manifest.get("mode"),
        "status": result.get("status"),
        "settings_changed": False,
        "settings_restore": {
            "required": False,
            "reason": "v1はレジストリ・電源プラン・サービス等の設定を変更しない",
        },
        "manual_restart_candidates": candidates,
        "note": "手動で再起動する場合の候補を返す。自動再起動は行わない。",
    }


# ---------------------------------------------------------------------------
# summarize
# ---------------------------------------------------------------------------

def median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    if n % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def percentile(values: list[float], pct: float = 95.0) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    n = len(ordered)
    index = max(0, min(n - 1, math.ceil(pct / 100.0 * n) - 1))
    return ordered[index]


def linear_slope_per_hour(points: list[tuple[datetime, float]]) -> float | None:
    if len(points) < 2:
        return None
    ordered = sorted(points, key=lambda item: item[0])
    origin = ordered[0][0]
    xs = [(ts - origin).total_seconds() / 3600.0 for ts, _ in ordered]
    ys = [value for _, value in ordered]
    xbar = sum(xs) / len(xs)
    ybar = sum(ys) / len(ys)
    denom = sum((x - xbar) ** 2 for x in xs)
    if denom <= 0:
        return None
    numer = sum((x - xbar) * (y - ybar) for x, y in zip(xs, ys))
    return numer / denom


def _fmt(value: Any, digits: int = 1) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f"{float(value):.{digits}f}"
    return str(value)


def summarize_telemetry(
    state_dir: str | Path,
    days: int,
    config: dict[str, Any],
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    now = now or datetime.now().astimezone()
    days = max(1, int(days))
    cutoff = now - timedelta(days=days)
    telemetry_dir = Path(state_dir) / "telemetry"
    files: list[Path] = []
    if telemetry_dir.is_dir():
        for path in sorted(telemetry_dir.glob("*.jsonl")):
            stem = path.stem
            if len(stem) == 8 and stem.isdigit():
                try:
                    file_date = datetime.strptime(stem, "%Y%m%d").date()
                except ValueError:  # TRUSTED: skip non-YYYYMMDD telemetry filenames when filtering by date
                    continue
                if file_date < cutoff.date():
                    continue
            files.append(path)
    samples: list[tuple[datetime, dict[str, Any]]] = []
    corrupt_lines = 0
    unreadable_files = 0
    for path in files:
        try:
            raw = path.read_text(encoding="utf-8")
        except OSError:
            unreadable_files += 1
            continue
        for line in raw.splitlines():
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                corrupt_lines += 1
                continue
            if not isinstance(obj, dict):
                corrupt_lines += 1
                continue
            ts = parse_ts(obj.get("ts"))
            if ts is None:
                corrupt_lines += 1
                continue
            if ts < cutoff:
                continue
            samples.append((ts, obj))
    samples.sort(key=lambda item: item[0])

    leak_target = float(config.get("budgets", {}).get("leak_mb_per_24h", 200))
    process_points: dict[str, list[tuple[datetime, float, float]]] = {}
    samples_by_mode: dict[str, int] = {"idle": 0, "vr": 0, "work": 0}
    mode_values: dict[str, dict[str, list[float]]] = {
        "idle": {"used": [], "available": [], "cpu": []},
        "vr": {"used": [], "available": [], "cpu": []},
        "work": {"used": [], "available": [], "cpu": []},
    }
    daily: dict[str, dict[str, Any]] = {}
    unavailable = {
        "battery_null": 0,
        "gpu_null": 0,
        "committed_mb_null": 0,
        "power_plan_null": 0,
        "ppid_missing_samples": 0,
        "collector_overhead_missing": 0,
    }
    unmeasured_budgets: dict[str, int] = {}
    for ts, sample in samples:
        mode = sample.get("mode") if sample.get("mode") in ("idle", "vr", "work") else "idle"
        samples_by_mode[mode] = samples_by_mode.get(mode, 0) + 1
        mode_values.setdefault(mode, {"used": [], "available": [], "cpu": []})
        system = sample.get("system") if isinstance(sample.get("system"), dict) else {}
        used = system.get("used_mb")
        available = system.get("available_mb")
        cpu = system.get("cpu_percent")
        if isinstance(used, (int, float)):
            mode_values[mode]["used"].append(float(used))
        if isinstance(available, (int, float)):
            mode_values[mode]["available"].append(float(available))
        if isinstance(cpu, (int, float)):
            mode_values[mode]["cpu"].append(float(cpu))
        if sample.get("battery") is None:
            unavailable["battery_null"] += 1
        if sample.get("gpu") is None:
            unavailable["gpu_null"] += 1
        if system.get("committed_mb") is None:
            unavailable["committed_mb_null"] += 1
        if system.get("power_plan_guid") is None and system.get("power_plan_name") is None:
            unavailable["power_plan_null"] += 1
        if not isinstance(sample.get("collector_overhead"), dict):
            unavailable["collector_overhead_missing"] += 1
        per_name: dict[str, list[float]] = {}
        ppid_missing = False
        processes = sample.get("processes") if isinstance(sample.get("processes"), list) else []
        for proc in processes:
            if not isinstance(proc, dict):
                continue
            if proc.get("ppid") is None:
                ppid_missing = True
            key = normalize_name(proc.get("name"))
            if not key:
                continue
            if not isinstance(proc.get("ws_mb"), (int, float)):
                unmeasured_budgets["leak_mb_per_24h"] = unmeasured_budgets.get("leak_mb_per_24h", 0) + 1
                continue
            ws = proc["ws_mb"]
            pws = proc.get("private_ws_mb") if isinstance(proc.get("private_ws_mb"), (int, float)) else 0.0
            bucket = per_name.setdefault(key, [0.0, 0.0])
            bucket[0] += float(ws)
            bucket[1] += float(pws)
        if ppid_missing:
            unavailable["ppid_missing_samples"] += 1
        for key, (ws_sum, pws_sum) in per_name.items():
            process_points.setdefault(key, []).append((ts, ws_sum, pws_sum))

        for item in find_unmeasured_budgets(config, sample):
            name = item["budget"]
            unmeasured_budgets[name] = unmeasured_budgets.get(name, 0) + 1
        exceeded = evaluate_budgets(config, sample)
        if exceeded:
            day = str(sample.get("ts") or ts.date().isoformat())[:10]
            bucket = daily.setdefault(day, {
                "samples": 0,
                "idle_ram_target_mb": 0,
                "vr_extra_free_target_mb": 0,
                "idle_cpu_pct_target": 0,
            })
            for item in exceeded:
                name = item.get("budget")
                if name in bucket:
                    bucket[name] += 1
    for day in daily:
        day_samples = sum(1 for ts, s in samples if str(s.get("ts") or ts.date().isoformat())[:10] == day)
        daily[day]["samples"] = day_samples

    processes_report: dict[str, Any] = {}
    leak_candidates: list[str] = []
    for name, points in sorted(process_points.items()):
        ws_points = [(ts, ws) for ts, ws, _ in points]
        pws_points = [(ts, pws) for ts, _, pws in points]
        ws_values = [ws for _, ws in ws_points]
        pws_values = [pws for _, pws in pws_points]
        slope = linear_slope_per_hour(ws_points)
        monotonic = len(ws_values) >= 3 and all(b >= a for a, b in zip(ws_values, ws_values[1:]))
        growth_24h = slope * 24.0 if slope is not None else None
        leak = bool(monotonic and growth_24h is not None and growth_24h >= leak_target)
        if leak:
            leak_candidates.append(name)
        processes_report[name] = {
            "sample_count": len(points),
            "ws_mb": {
                "median": _round(median(ws_values)),
                "p95": _round(percentile(ws_values, 95)),
                "max": _round(max(ws_values) if ws_values else None),
            },
            "private_ws_mb": {
                "median": _round(median(pws_values)),
                "p95": _round(percentile(pws_values, 95)),
                "max": _round(max(pws_values) if pws_values else None),
            },
            "slope_mb_per_hour": _round(slope),
            "growth_mb_per_24h": _round(growth_24h),
            "monotonic_increase": bool(monotonic),
            "leak_candidate": leak,
        }

    mode_stats: dict[str, Any] = {}
    for mode in ("idle", "vr", "work"):
        values = mode_values.get(mode, {"used": [], "available": [], "cpu": []})
        used_values = values["used"]
        avail_values = values["available"]
        cpu_values = values["cpu"]
        mode_stats[mode] = {
            "sample_count": samples_by_mode.get(mode, 0),
            "ram_used_mb_median": _round(median(used_values)),
            "ram_used_mb_max": _round(max(used_values) if used_values else None),
            "ram_available_mb_median": _round(median(avail_values)),
            "cpu_percent_median": _round(median(cpu_values)),
            "cpu_percent_max": _round(max(cpu_values) if cpu_values else None),
        }

    if corrupt_lines or unreadable_files:
        status = "error"
    elif not samples or daily or leak_candidates or unmeasured_budgets:
        status = "warn"
    else:
        status = "ok"

    report: dict[str, Any] = {
        "status": status,
        "days": days,
        "samples": len(samples),
        "samples_by_mode": samples_by_mode,
        "sampled_from": samples[0][0].isoformat(timespec="seconds") if samples else None,
        "sampled_to": samples[-1][0].isoformat(timespec="seconds") if samples else None,
        "files": [str(p) for p in files],
        "corrupt_lines": corrupt_lines,
        "unreadable_files": unreadable_files,
        "mode_stats": mode_stats,
        "processes": processes_report,
        "leak_candidates": leak_candidates,
        "daily_budget_exceeded": dict(sorted(daily.items())),
        "budgets": dict(config.get("budgets", {})),
        "unavailable": unavailable,
        "unmeasured_budgets": unmeasured_budgets,
    }
    lines = [f"PCテレメトリ: サンプル {len(samples)}件（直近{days}日、破損行 {corrupt_lines} を除外）"]
    lines.append("モード別: " + ", ".join(
        f"{mode}={samples_by_mode.get(mode, 0)}件 RAM使用中央値 {_fmt(mode_stats[mode]['ram_used_mb_median'])}MB 最大 {_fmt(mode_stats[mode]['ram_used_mb_max'])}MB CPU中央値 {_fmt(mode_stats[mode]['cpu_percent_median'])}% 最大 {_fmt(mode_stats[mode]['cpu_percent_max'])}%"
        for mode in ("idle", "vr", "work")
    ))
    if leak_candidates:
        lines.append("リーク候補: " + ", ".join(
            f"{name} ({_fmt(processes_report[name]['growth_mb_per_24h'])}MB/24h)" for name in leak_candidates
        ))
    else:
        lines.append("リーク候補: なし")
    if daily:
        exceeded_days = ", ".join(
            f"{day}(" + ",".join(f"{k}={v}" for k, v in counts.items() if k not in ("samples",) and v) + ")"
            for day, counts in sorted(daily.items())
        )
        lines.append("予算超過日: " + exceeded_days)
    else:
        lines.append("予算超過日: なし")
    lines.append(
        "取得不能: " + ", ".join(f"{key}={value}" for key, value in unavailable.items())
    )
    lines.append(
        "欠測の予算: " + (", ".join(f"{key}={value}" for key, value in unmeasured_budgets.items()) or "なし")
    )
    lines.append(f"判定: {status}（読取不能ファイル {unreadable_files}）")
    report["text"] = "\n".join(lines)
    return report


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command")

    def add_common(p: argparse.ArgumentParser, *, state: bool = True) -> None:
        p.add_argument("--config", type=Path, help="既定値を上書きするJSON設定ファイル")
        if state:
            p.add_argument("--state-dir", type=Path, default=None, help="テレメトリ/log保存先ディレクトリ")

    sample = sub.add_parser("sample", help="1サンプルを読み取り専用で収集しJSONLへ追記")
    add_common(sample)

    check = sub.add_parser("check", help="安全に終了できる候補を判定（既定・読み取り専用）")
    add_common(check, state=False)
    check.add_argument("--from-snapshot", action="append", type=Path, default=None,
                       help="固定スナップショットJSONを読む（2回指定または2件の配列でCPU差分判定）")
    check.add_argument("--sample-interval", type=float, default=None, help="2回サンプルの間隔秒（既定2秒）")

    apply_p = sub.add_parser("apply", help="明示時のみバックアップ後に許可リスト対象へ通常終了を要求")
    add_common(apply_p)
    apply_p.add_argument("--backup-root", type=Path, default=None, help="バックアップ親ディレクトリ")
    apply_p.add_argument("--sample-interval", type=float, default=None, help="2回サンプルの間隔秒")
    apply_p.add_argument("--grace-seconds", type=float, default=None, help="終了猶予秒")
    apply_p.add_argument("--allow-force", action="store_true", help="設定のallow_force=trueと併用時のみ猶予後の強制終了を許可")

    rollback = sub.add_parser("rollback", help="manifestを検証し手動再起動候補を返す")
    rollback.add_argument("--backup-dir", type=Path, required=True, help="バックアップディレクトリ")
    rollback.add_argument("--config", type=Path, help="未使用（共通引数互換）")

    summarize = sub.add_parser("summarize", help="telemetry JSONLを0トークンで集計")
    add_common(summarize)
    summarize.add_argument("--days", type=int, default=7, help="直近何日を集計するか（既定7）")
    return parser


def _load_snapshots(paths: list[Path]) -> list[dict[str, Any]]:
    snapshots: list[dict[str, Any]] = []
    for path in paths:
        raw = path.read_text(encoding="utf-8")
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            rows: list[dict[str, Any]] = []
            for line in raw.splitlines():
                if not line.strip():
                    continue
                obj = json.loads(line)
                if not isinstance(obj, dict):
                    raise ValueError(f"スナップショットがオブジェクトではありません: {path}")
                rows.append(obj)
            if not rows:
                raise ValueError(f"スナップショットが空です: {path}")
            snapshots.extend(rows)
            continue
        if isinstance(data, list):
            if not all(isinstance(x, dict) for x in data):
                raise ValueError(f"スナップショット配列の要素がオブジェクトではありません: {path}")
            snapshots.extend(data)
        elif isinstance(data, dict):
            if isinstance(data.get("samples"), list):
                for item in data["samples"]:
                    if not isinstance(item, dict):
                        raise ValueError(f"samplesの要素がオブジェクトではありません: {path}")
                    snapshots.append(item)
            else:
                snapshots.append(data)
        else:
            raise ValueError(f"スナップショットの形式が不正です: {path}")
    if not snapshots:
        raise ValueError("スナップショットがありません")
    return snapshots


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError, OSError):  # TRUSTED: stdout reconfigure unsupported on redirected/custom stream objects
            pass
    args_list = list(sys.argv[1:] if argv is None else argv)
    commands = {"sample", "check", "apply", "rollback", "summarize"}
    if not args_list:
        args_list = ["check"]
    elif args_list[0] not in commands and args_list[0] not in ("-h", "--help"):
        args_list = ["check", *args_list]
    parser = build_parser()
    args = parser.parse_args(args_list)
    command = args.command or "check"
    try:
        config = load_config(args.config if hasattr(args, "config") else None)
        if command == "sample":
            state_dir = args.state_dir or default_state_dir()
            sample = take_sample(config)
            append_telemetry(state_dir, sample)
            print(json.dumps(sample, ensure_ascii=False, indent=2))
            return 0
        if command == "check":
            if args.from_snapshot:
                snapshots = _load_snapshots(args.from_snapshot)
                if len(snapshots) >= 2:
                    report = evaluate_check(
                        config, snapshots[0], snapshots[-1],
                        interval_seconds=args.sample_interval,
                    )
                else:
                    report = evaluate_check(
                        config, snapshots[0], None,
                        interval_seconds=args.sample_interval,
                    )
            else:
                interval = float(args.sample_interval if args.sample_interval is not None else config.get("sample_interval_seconds", 2.0))
                first = take_sample(config)
                if interval > 0:
                    time.sleep(interval)  # TRUSTED: bounded wait between before and after samples requested by --interval
                second = take_sample(config)
                report = evaluate_check(config, first, second, interval_seconds=interval)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 1 if report["noop"] else 0
        if command == "apply":
            state_dir = args.state_dir or default_state_dir()
            backup_root = args.backup_root or default_backup_root()
            result = run_apply(
                config,
                state_dir,
                backup_root,
                sample_interval=args.sample_interval,
                grace_seconds=args.grace_seconds,
                allow_force=bool(args.allow_force),
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return int(result.get("exit_code", 2))
        if command == "rollback":
            result = rollback_manifest(args.backup_dir)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if command == "summarize":
            state_dir = args.state_dir or default_state_dir()
            report = summarize_telemetry(state_dir, args.days, config)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return {"ok": 0, "warn": 1, "error": 2}[report["status"]]
    except CollectorError as exc:
        print(f"エラー: {exc}", file=sys.stderr)
        return 2
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        if command == "summarize":
            print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False))
        print(f"エラー: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    import traceback

    def exit_uncaught(exc_type, exc, tb) -> None:
        # Python's default exit 1 means noop/no_effect for check/apply and warn for summarize.
        if issubclass(exc_type, (KeyboardInterrupt, SystemExit)):
            sys.__excepthook__(exc_type, exc, tb)
            return
        traceback.print_exception(exc_type, exc, tb)
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(2)

    sys.excepthook = exit_uncaught
    raise SystemExit(main())
