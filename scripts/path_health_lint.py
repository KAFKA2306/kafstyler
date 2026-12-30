#!/usr/bin/env python3
"""Zero-token deterministic cross-layer PATH & toolchain health lint.

Checks:
  1. Windows Machine & User PATH hygiene (missing, file, truncated, duplicates,
     venv leaks, GUI directories shadowing CLI bin directories)
  2. Stray non-exe files in System32 (e.g. System32\\python)
  3. WindowsApps python/python3 App Execution Aliases
  4. Zombie mise shims (python/node/npm/npx/pip reappearing in mise shims dir)
  5. Legacy backup binaries (*.legacy-*) left in any PATH directory
  6. Critical CLI collisions separated into cross-provider vs same-dir wrappers

On non-Windows platforms (or when explicit entries are injected), registry
reads are skipped cleanly and the checks run against the supplied PATH entries.

Exit codes:
  Default mode:
    0: clean (blocking_count == 0)
    1: anomalies detected (blocking_count > 0)
  --nightly mode (matches nightly_unified_precheck trigger contract):
    1: clean / no-trigger
    0: anomaly triggered
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import tomllib
from pathlib import Path
from typing import Any

if sys.platform == "win32":
    import winreg
else:
    winreg = None  # type: ignore[assignment]

EXIT_CLEAN = 0
EXIT_ANOMALY = 1

CRITICAL_CLIS = (
    "python",
    "python3",
    "py",
    "uv",
    "node",
    "npm",
    "npx",
    "git",
    "orca",
    "zed",
    "cargo",
    "rustc",
)

ZOMBIE_MISE_SHIMS = frozenset(
    {
        "python.exe",
        "python3.exe",
        "pythonw.exe",
        "pip.exe",
        "pip3.exe",
        "node.exe",
        "npm.exe",
        "npx.exe",
    }
)

BLOCKING_KEYS = (
    "stray_system32_python",
    "missing_entries",
    "file_entries",
    "truncated_entries",
    "duplicate_machine",
    "duplicate_user",
    "duplicate_cross_scope",
    "venv_in_global_path",
    "gui_shadowing_cli",
    "windowsapps_python_alias",
    "zombie_mise_shims",
    "legacy_backup_binaries",
)


def _norm(p: str) -> str:
    return p.strip().rstrip("\\/").lower()


def _default_gui_cli_shadow_pairs(local_appdata: Path) -> list[tuple[str, str]]:
    programs = local_appdata / "Programs"
    return [
        (str(programs / "Orca"), str(programs / "orca" / "resources" / "bin")),
        (str(programs / "Zed"), str(programs / "Zed" / "bin")),
    ]


def _mise_config_paths(config_path: Path | None) -> list[Path]:
    paths: list[Path] = []
    configured = os.environ.get("MISE_CONFIG_FILE")
    if configured:
        paths.extend(Path(item).expanduser() for item in configured.split(os.pathsep) if item)
    else:
        paths.append(Path.home() / ".config" / "mise" / "config.toml")
        paths.append(Path.home() / ".mise.toml")
        if config_path is not None:
            paths.append(config_path)
            paths.extend(parent / "mise.toml" for parent in config_path.parents)
    return list(dict.fromkeys(path.resolve() for path in paths))


def _configured_mise_shim_names(config_paths: list[Path]) -> set[str]:
    names: set[str] = set()
    for config_path in config_paths:
        if not config_path.is_file():
            continue
        with config_path.open("rb") as stream:
            config = tomllib.load(stream)
        tools = config.get("tools", {})
        if not isinstance(tools, dict):
            continue
        for tool, version in tools.items():
            if version is False or version is None:
                continue
            names.add(f"{tool.lower()}.exe")
            if tool.lower() == "python":
                names.update({"python3.exe", "pythonw.exe", "pip.exe", "pip3.exe"})
    return names


def _read_reg_path(root: Any, subkey: str) -> list[str]:
    if winreg is None:
        return []
    with winreg.OpenKey(root, subkey, 0, winreg.KEY_READ) as key:
        val, _ = winreg.QueryValueEx(key, "Path")
    return [e.strip() for e in str(val).split(";") if e.strip()]


def _default_path_entries() -> tuple[list[str], list[str]]:
    if winreg is not None:
        machine = _read_reg_path(
            winreg.HKEY_LOCAL_MACHINE,
            r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment",
        )
        user = _read_reg_path(winreg.HKEY_CURRENT_USER, r"Environment")
        return machine, user
    env_path = os.environ.get("PATH", "")
    return [], [e.strip() for e in env_path.split(os.pathsep) if e.strip()]


def _find_all_on_path(cmd: str, path_entries: list[str], pathext: list[str]) -> list[str]:
    hits: list[str] = []
    seen: set[str] = set()
    for d in path_entries:
        dp = Path(d)
        if not dp.is_dir():
            continue
        candidates = [dp / cmd] + [dp / f"{cmd}{ext}" for ext in pathext]
        for c in candidates:
            try:
                if c.is_file():
                    key = str(c).lower()
                    if key not in seen:
                        seen.add(key)
                        hits.append(str(c))
            except OSError:
                continue
    return hits


def _check_scope_entries(
    entries: list[str],
    scope: str,
    anomalies: dict[str, list[Any]],
    seen_other: set[str] | None = None,
) -> set[str]:
    seen: set[str] = set()
    dup_key = "duplicate_machine" if scope == "machine" else "duplicate_user"
    for e in entries:
        k = _norm(e)
        if seen_other is not None and k in seen_other:
            anomalies["duplicate_cross_scope"].append(e)
        if k in seen:
            anomalies[dup_key].append(e)
        seen.add(k)
        p = Path(e)
        if e.endswith("."):
            anomalies["truncated_entries"].append({"scope": scope, "path": e})
        elif not p.exists():
            anomalies["missing_entries"].append({"scope": scope, "path": e})
        elif p.is_file():
            anomalies["file_entries"].append({"scope": scope, "path": e})
        norm_slash = k.replace("/", "\\")
        if r"\venv\scripts" in norm_slash or r"\.venv\scripts" in norm_slash:
            anomalies["venv_in_global_path"].append({"scope": scope, "path": e})
    return seen


def check_path_health(
    *,
    machine_entries: list[str] | None = None,
    user_entries: list[str] | None = None,
    system32_python: Path | None = None,
    windowsapps_dir: Path | None = None,
    mise_shims_dir: Path | None = None,
    mise_config_path: Path | None = None,
    required_tools: set[str] | None = None,
    gui_cli_shadow_pairs: list[tuple[str, str]] | None = None,
    pathext: list[str] | None = None,
    critical_clis: tuple[str, ...] = CRITICAL_CLIS,
) -> dict[str, Any]:
    if machine_entries is None or user_entries is None:
        default_machine, default_user = _default_path_entries()
        if machine_entries is None:
            machine_entries = default_machine
        if user_entries is None:
            user_entries = default_user

    local_appdata = Path(os.environ.get("LOCALAPPDATA", "") or (Path.home() / "AppData" / "Local"))
    if system32_python is None:
        system_root = Path(os.environ.get("SystemRoot", r"C:\Windows"))
        system32_python = system_root / "System32" / "python"
    if windowsapps_dir is None:
        windowsapps_dir = local_appdata / "Microsoft" / "WindowsApps"
    if mise_shims_dir is None:
        mise_shims_dir = local_appdata / "mise" / "shims"
    if gui_cli_shadow_pairs is None:
        gui_cli_shadow_pairs = _default_gui_cli_shadow_pairs(local_appdata)
    if pathext is None:
        pathext = [
            e.lower()
            for e in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";")
            if e
        ]

    combined_entries = list(machine_entries) + list(user_entries)
    configured_shims = _configured_mise_shim_names(_mise_config_paths(mise_config_path or Path.cwd() / "mise.toml"))
    non_shim_entries = [entry for entry in combined_entries if _norm(entry) != _norm(str(mise_shims_dir))]
    tools_required = {
        tool
        for tool in ("python", "python3", "pythonw", "pip", "pip3", "node", "npm", "npx")
        if _find_all_on_path(tool, non_shim_entries, pathext)
    }
    tools_required.update(required_tools or ())
    for tool in tools_required:
        configured_shims.add(f"{tool.lower()}.exe")
        if tool.lower() == "python":
            configured_shims.update({"python3.exe", "pythonw.exe", "pip.exe", "pip3.exe"})

    anomalies: dict[str, list[Any]] = {
        "stray_system32_python": [],
        "missing_entries": [],
        "file_entries": [],
        "truncated_entries": [],
        "duplicate_machine": [],
        "duplicate_user": [],
        "duplicate_cross_scope": [],
        "venv_in_global_path": [],
        "gui_shadowing_cli": [],
        "windowsapps_python_alias": [],
        "zombie_mise_shims": [],
        "legacy_backup_binaries": [],
        "cross_provider_collisions": [],
        "same_dir_wrappers": [],
    }

    # 1. Stray non-exe python in System32
    if system32_python.exists() and system32_python.is_file():
        anomalies["stray_system32_python"].append(
            {"path": str(system32_python), "size": system32_python.stat().st_size}
        )

    # 2. Entry-level hygiene
    seen_m = _check_scope_entries(machine_entries, "machine", anomalies)
    _check_scope_entries(user_entries, "user", anomalies, seen_other=seen_m)

    # 3. GUI directory shadowing CLI bin directory
    norm_user = {_norm(e) for e in user_entries}
    for gui_dir, cli_dir in gui_cli_shadow_pairs:
        if _norm(gui_dir) in norm_user and _norm(cli_dir) in norm_user:
            anomalies["gui_shadowing_cli"].append({"gui": gui_dir, "cli": cli_dir})

    # 4. WindowsApps python execution alias presence
    for alias in ("python.exe", "python3.exe"):
        ap = windowsapps_dir / alias
        if ap.exists():
            anomalies["windowsapps_python_alias"].append(str(ap))

    # 5. Zombie mise shims
    if mise_shims_dir.is_dir():
        for entry in mise_shims_dir.iterdir():
            if (
                entry.is_file()
                and entry.name.lower() in ZOMBIE_MISE_SHIMS
                and entry.name.lower() not in configured_shims
            ):
                anomalies["zombie_mise_shims"].append(str(entry))

    # 6. Legacy backup binaries (*.legacy-*) in PATH directories (deduplicated)
    seen_dirs: set[str] = set()
    for d in combined_entries:
        k = _norm(d)
        if k in seen_dirs:
            continue
        seen_dirs.add(k)
        dp = Path(d)
        if not dp.is_dir():
            continue
        try:
            for item in dp.glob("*.legacy-*"):
                if item.is_file():
                    anomalies["legacy_backup_binaries"].append(str(item))
        except OSError:
            continue

    # 7. Critical CLI collisions (cross-provider vs same-dir wrappers)
    for cli in critical_clis:
        hits = _find_all_on_path(cli, combined_entries, pathext)
        if len(hits) <= 1:
            continue
        distinct_dirs = {_norm(str(Path(h).parent)) for h in hits}
        entry_obj = {"cli": cli, "count": len(hits), "hits": hits}
        if len(distinct_dirs) > 1:
            anomalies["cross_provider_collisions"].append(entry_obj)
        else:
            anomalies["same_dir_wrappers"].append(entry_obj)

    blocking_count = sum(len(anomalies[k]) for k in BLOCKING_KEYS)
    healthy = blocking_count == 0

    return {
        "ok": healthy,
        "healthy": healthy,
        "action": "skip" if healthy else "triage",
        "reason": "clean" if healthy else f"path_anomalies:{blocking_count}",
        "machine_count": len(machine_entries),
        "user_count": len(user_entries),
        "blocking_count": blocking_count,
        "cross_provider_collision_count": len(anomalies["cross_provider_collisions"]),
        "same_dir_wrapper_count": len(anomalies["same_dir_wrappers"]),
        "anomalies": anomalies,
        "resolved_which": {
            cli: shutil.which(cli) for cli in ("python", "python3", "uv", "node", "orca", "zed")
        },
    }


def _run_self_test() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        clean_dir = root / "bin"
        clean_dir.mkdir()
        clean = check_path_health(
            machine_entries=[str(clean_dir)],
            user_entries=[],
            system32_python=root / "missing-python",
            windowsapps_dir=root / "wapps",
            mise_shims_dir=root / "shims",
            gui_cli_shadow_pairs=[],
        )
        if not clean["ok"] or clean["blocking_count"] != 0:
            print(json.dumps({"self_test": "fail", "case": "clean", "report": clean}), file=sys.stderr)
            return EXIT_ANOMALY

        shims_dir = root / "shims"
        shims_dir.mkdir()
        (shims_dir / "python.exe").write_text("", encoding="utf-8")
        dirty = check_path_health(
            machine_entries=[str(clean_dir), str(clean_dir)],
            user_entries=[str(root / "does-not-exist")],
            system32_python=root / "missing-python",
            windowsapps_dir=root / "wapps",
            mise_shims_dir=shims_dir,
            gui_cli_shadow_pairs=[],
        )
        if dirty["ok"] or dirty["blocking_count"] != 3:
            print(json.dumps({"self_test": "fail", "case": "dirty", "report": dirty}), file=sys.stderr)
            return EXIT_ANOMALY

    print(json.dumps({"self_test": "ok"}))
    return EXIT_CLEAN


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Zero-token PATH & toolchain health lint",
    )
    parser.add_argument(
        "--nightly",
        action="store_true",
        help="Use nightly_unified_precheck trigger exit codes (1=clean, 0=anomaly)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Do not write report JSON even when --report-file is given",
    )
    parser.add_argument(
        "--report-file",
        type=Path,
        default=None,
        help="Optional path to write the JSON report",
    )
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="Run built-in synthetic self-test and exit",
    )
    args = parser.parse_args(argv)

    if args.self_test:
        return _run_self_test()

    report = check_path_health()
    if args.report_file is not None and not args.dry_run:
        args.report_file.parent.mkdir(parents=True, exist_ok=True)
        args.report_file.write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.nightly:
        return EXIT_ANOMALY if report["ok"] else EXIT_CLEAN
    return EXIT_CLEAN if report["ok"] else EXIT_ANOMALY


if __name__ == "__main__":
    sys.exit(main())
