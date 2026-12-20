#!/usr/bin/env -S uv run --no-project --managed-python --python 3.12
"""Read-only Git checkout gate and authorized worker handoff."""

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time


class GitError(ValueError):
    pass


def git(root: Path, *args: str, timeout: int | None = None) -> str:
    env = os.environ.copy()
    env["GIT_OPTIONAL_LOCKS"] = "0"
    env["GIT_TERMINAL_PROMPT"] = "0"
    result = subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True,
        encoding="utf-8", errors="replace", env=env, check=False, timeout=timeout,
    )
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip()
        raise GitError(f"git {' '.join(args)} failed ({result.returncode}): {detail}")
    return result.stdout.strip()


def inspect(root: Path) -> dict:
    top, head = git(root, "rev-parse", "--show-toplevel", "HEAD").rsplit("\n", 1)
    checkout = Path(top).resolve()
    worktrees = [line for line in git(root, "worktree", "list", "--porcelain").splitlines() if line.startswith("worktree ")]
    rows = [line.split("\t", 2) for line in git(root, "branch", "--format=%(refname)%09%(HEAD)%09%(refname:short)").splitlines()]
    branch = next((ref.removeprefix("refs/heads/") for ref, marker, _ in rows if marker == "*" and ref.startswith("refs/heads/")), "")
    branches = [short for _, _, short in rows]
    status = git(root, "status", "--porcelain=v2", "--show-stash", "-unormal").split("\n")
    dirty = any(line and not line.startswith("# ") for line in status)
    stashes = any(line.startswith("# stash ") for line in status)
    problems = []
    if branch != "main":
        problems.append(f"current branch is {branch!r}, expected 'main'")
    if len(worktrees) != 1:
        problems.append(f"expected one worktree, found {len(worktrees)}")
    if branches != ["main"]:
        problems.append(f"expected only local main branch, found {branches!r}")
    if dirty:
        problems.append("checkout contains staged, unstaged, or untracked changes")
    if stashes:
        problems.append("stash entries need review")
    return {"status": "ready" if not problems else "blocked", "checkout": str(checkout),
            "branch": branch, "head": head, "worktree_count": len(worktrees),
            "local_branches": branches, "clean": not bool(dirty), "stash_empty": not bool(stashes), "reasons": problems}


def _run_checks(args: argparse.Namespace) -> None:
    for raw in args.ensure_dir:
        Path(raw).mkdir(parents=True, exist_ok=True)
    for raw in args.require_path:
        if not Path(raw).exists():
            raise ValueError(f"required path does not exist: {raw}")
    for name in args.require_env:
        if not os.environ.get(name):
            raise ValueError(f"required environment variable is unset or empty: {name}")
    for name in args.require_cmd:
        if not shutil.which(name):
            raise ValueError(f"required command not found: {name}")
    for required_head in args.require_head or []:
        head = git(args.repo.resolve(), "rev-parse", "HEAD")
        try:
            resolved = git(args.repo.resolve(), "rev-parse", "--verify", required_head + "^{commit}")
        except GitError:
            resolved = ""
        if len(required_head) < 4 or resolved != head:
            raise ValueError("HEAD does not match the required full or unique prefix SHA")
    for raw in args.check:
        rc = subprocess.run(shlex.split(raw, posix=os.name != "nt"), cwd=args.repo.resolve(), shell=False, check=False).returncode
        if rc:
            raise ValueError(f"precondition command failed ({rc}): {raw}")


def _run_verifications(commands: list[str], cwd: str) -> None:
    for raw in commands:
        rc = subprocess.run(shlex.split(raw, posix=os.name != "nt"), cwd=cwd, shell=False, check=False).returncode
        if rc:
            raise ValueError(f"verification command failed ({rc}): {raw}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="Target Git checkout")
    args = parser.parse_args(argv)
    try:
        result = inspect(args.repo.resolve())
    except (GitError, OSError, subprocess.SubprocessError) as exc:
        print(json.dumps({"status": "error", "reasons": [str(exc)]}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] == "ready" else 2


def _locking(lock):
    if os.name == "nt":
        import msvcrt
        lock.seek(0)
        if not lock.read(1):
            lock.seek(0)
            lock.write("\0")
            lock.flush()
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _stop_worker(worker) -> None:
    if os.name == "nt":
        worker.terminate()
        try:
            worker.wait(timeout=5)
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/PID", str(worker.pid), "/T", "/F"], capture_output=True, check=False)
            worker.wait()
    else:
        import signal
        os.killpg(worker.pid, signal.SIGTERM)
        try:
            worker.wait(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(worker.pid, signal.SIGKILL)
            worker.wait()


def _add_preconditions(parser) -> None:
    parser.add_argument("--require-path", action="append", default=[])
    parser.add_argument("--ensure-dir", action="append", default=[])
    parser.add_argument("--require-env", action="append", default=[])
    parser.add_argument("--require-cmd", action="append", default=[])
    parser.add_argument("--require-head", action="append", default=[])
    parser.add_argument("--check", action="append", default=[])
    parser.add_argument("--verify", action="append", default=[])


def gate_main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Run deterministic preconditions and optional verification commands.")
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    _add_preconditions(parser)
    args = parser.parse_args(argv)
    try:
        _run_checks(args)
        _run_verifications(args.verify, str(args.repo.resolve()))
        return 0
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"gate: {error}", file=sys.stderr)
        return 2


RUNNERS = ("agy", "codex", "claude")


def run(args: argparse.Namespace) -> int:
    if args.task == "-":
        task = sys.stdin.read(32_001)
    else:
        with Path(args.task).open(encoding="utf-8", newline="") as source:
            task = source.read(32_001)
    if not task.strip() or len(task.encode()) > 32_000 or "\x00" in task:
        raise ValueError("work item must be nonempty UTF-8, at most 32,000 bytes, without NUL")
    repo = args.repo.resolve()
    args.repo = repo
    _run_checks(args)
    for runner in args.runner:
        binary = shutil.which(runner)
        if binary:
            break
    else:
        raise ValueError("none of the configured runners is installed")
    common_dir = git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
    with (Path(common_dir) / "kafstyler-handoff.lock").open("a+") as lock:
        try:
            _locking(lock)
        except (BlockingIOError, OSError) as error:
            if isinstance(error, OSError) and error.errno not in (None, 13, 36) and getattr(error, "winerror", None) not in (None, 33, 36):
                raise
            raise ValueError("this checkout already has a handoff in progress") from None
        state = inspect(repo)
        if state["status"] != "ready":
            raise ValueError("; ".join(state["reasons"]))
        origin = None if args.local_only else git(repo, "remote", "get-url", "origin")
        remote_head = None
        if origin is not None:
            git(repo, "fetch", "--no-tags", "--no-recurse-submodules", "origin", "refs/heads/main", timeout=30)
            remote_head = git(repo, "rev-parse", "FETCH_HEAD")
            if remote_head != state["head"]:
                git(repo, "merge", "--ff-only", "--no-edit", remote_head)
                state = inspect(repo)
                if state["status"] != "ready":
                    raise ValueError("checkout invalid after synchronization: " + "; ".join(state["reasons"]))
        if runner == "agy":
            command, stdin = [binary, "--prompt=" + task], None
        elif runner == "codex":
            command, stdin = [binary, "exec", "--sandbox", "workspace-write", "-"], task
        else:
            command, stdin = [binary, "-p"], task
        command[0] = str(Path(command[0]).resolve())
        print(f"handoff: {runner}", file=sys.stderr, flush=True)
        creation = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
        with subprocess.Popen(command, cwd=state["checkout"], stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                              text=True, **creation) as worker:
            try:
                worker.communicate(stdin, timeout=args.timeout)
            except (subprocess.TimeoutExpired, KeyboardInterrupt):
                _stop_worker(worker)
                raise ValueError("handoff interrupted; inspect the checkout before retrying") from None
            if worker.returncode:
                return worker.returncode if worker.returncode >= 0 else 128 - worker.returncode
        final = inspect(repo)
        if final["status"] != "ready":
            raise ValueError("worker exited successfully but checkout is invalid: " + "; ".join(final["reasons"]))
        if final["head"] != state["head"]:
            git(repo, "merge-base", "--is-ancestor", state["head"], final["head"])
        if origin is not None:
            if git(repo, "remote", "get-url", "origin") != origin:
                raise ValueError("worker changed origin; publication cannot be confirmed")
            if final["head"] != remote_head:
                remote = git(repo, "ls-remote", "--exit-code", "origin", "refs/heads/main", timeout=30)
                if remote != final["head"] + "\trefs/heads/main":
                    raise ValueError("local main is not confirmed as origin/main; reconcile and publish authorized changes")
        _run_verifications(args.verify, state["checkout"])
        return 0


def handoff_main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Pass one approved work item to an available non-interactive coding CLI.")
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--task", required=True, help="Approved work item; use - to read stdin")
    parser.add_argument("--runner", choices=RUNNERS, action="append", required=True, help="Allowed runners, in order")
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--local-only", action="store_true")
    _add_preconditions(parser)
    args = parser.parse_args(argv)
    if not 1 <= args.timeout <= 3600:
        parser.error("--timeout must be between 1 and 3600 seconds")
    try:
        return run(args)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"handoff: {error}", file=sys.stderr)
        return 2


ERROR_POLICIES = {
    "transient_net": {
        "retryable": True, "max_retries": 2, "escalate": False, "exit_code": 1, "ms_hint": 2000,
        "action": "Retry with exponential backoff (up to 2 attempts).",
    },
    "rate_limit": {
        "retryable": False, "max_retries": 0, "escalate": False, "exit_code": 1, "ms_hint": 60000,
        "action": "Pause and wait for cooldown; do not busy-loop.",
    },
    "dirty_generated_cache": {
        "retryable": True, "max_retries": 1, "escalate": False, "exit_code": 1, "ms_hint": 0,
        "action": "Re-run with PYTHONDONTWRITEBYTECODE=1 or python -B.",
    },
    "stub_runtime": {
        "retryable": True, "max_retries": 1, "escalate": False, "exit_code": 1, "ms_hint": 0,
        "action": "Switch to uv run --no-project --managed-python --python 3.12 python -B.",
    },
    "cli_path_mangling": {
        "retryable": True, "max_retries": 1, "escalate": False, "exit_code": 1, "ms_hint": 0,
        "action": "Re-run with MSYS_NO_PATHCONV=1.",
    },
    "zdr_unavailable": {
        "retryable": False, "max_retries": 0, "escalate": True, "exit_code": 2, "ms_hint": 0,
        "action": "Stop immediately and escalate; never weaken ZDR policy.",
    },
    "sse_event_too_large": {
        "retryable": False, "max_retries": 0, "escalate": True, "exit_code": 2, "ms_hint": 0,
        "action": "Stop and compact context; do not blindly retry.",
    },
    "missing_prerequisite": {
        "retryable": False, "max_retries": 0, "escalate": True, "exit_code": 2, "ms_hint": 0,
        "action": "Fail fast and install or configure the missing tool, path, or env var.",
    },
    "provider_misconfig": {
        "retryable": False, "max_retries": 0, "escalate": True, "exit_code": 2, "ms_hint": 0,
        "action": "Fail fast; inspect the reported config path and key name only.",
    },
    "true_human_gate": {
        "retryable": False, "max_retries": 0, "escalate": True, "exit_code": 2, "ms_hint": 0,
        "action": "Stop immediately and request owner action (auth/CAPTCHA/force-push/conflict/scope).",
    },
    "local_queue_saturated": {
        "retryable": True, "max_retries": 1, "escalate": False, "exit_code": 1, "ms_hint": 5000,
        "action": "Serialize requests and retry once with jittered backoff; do not hammer a 1-slot local server.",
    },
    "local_gpu_vram_busy": {
        "retryable": False, "max_retries": 0, "escalate": False, "exit_code": 1, "ms_hint": 10000,
        "action": "Defer or fall back to an API or smaller model; do not busy-retry while GPU VRAM is busy.",
    },
    "local_server_down": {
        "retryable": False, "max_retries": 0, "escalate": True, "exit_code": 2, "ms_hint": 0,
        "action": "Local LLM server is unreachable; restart the service or route to a fallback provider.",
    },
    "socket_drop": {
        "retryable": True, "max_retries": 1, "escalate": False, "exit_code": 1, "ms_hint": 2000,
        "action": "Retry once on transient socket drop (UND_ERR_SOCKET).",
    },
}

_ERROR_PATTERNS = (
    ("zdr_unavailable", re.compile(r"zdr_unavailable|No audited ZDR\b.*providers", re.I)),
    ("sse_event_too_large", re.compile(r"sse_event_too_large|Pending SSE event exceeded|SSE.*exceed", re.I)),
    ("true_human_gate", re.compile(r"true_human_gate|CAPTCHA|force[- ]push|non-fast-forward|permission denied|unauthorized", re.I)),
    ("local_queue_saturated", re.compile(r"local_queue_saturated|queue_saturated", re.I)),
    ("local_gpu_vram_busy", re.compile(r"local_gpu_vram_busy|gpu_vram_busy", re.I)),
    ("local_server_down", re.compile(r"local_server_down|ECONNREFUSED|server is shutting down", re.I)),
    ("socket_drop", re.compile(r"socket_drop|UND_ERR_SOCKET", re.I)),
    ("stub_runtime", re.compile(r"stub_runtime|WindowsApps.*python|System32\\python|Python was not found", re.I)),
    ("cli_path_mangling", re.compile(r"cli_path_mangling|Program Files/Git/|MSYS_NO_PATHCONV", re.I)),
    ("dirty_generated_cache", re.compile(r"dirty_generated_cache|__pycache__|\.py[cod]\b", re.I)),
    ("rate_limit", re.compile(r"rate_limit|\b429\b|quota.?exhaust|too many requests", re.I)),
    ("transient_net", re.compile(r"transient_net|ECONNRESET|ETIMEDOUT|timeout|socket hang up|50[234]\b", re.I)),
    ("provider_misconfig", re.compile(r"provider_misconfig|openai-compatible|invalid.*provider|corrupt.*config", re.I)),
    ("missing_prerequisite", re.compile(r"missing_prerequisite|not found|command not found|does not exist", re.I)),
)


def classify_error_signal(text: str) -> dict:
    signal = text.strip()
    if signal in ERROR_POLICIES:
        return {"error_class": signal, **ERROR_POLICIES[signal]}
    for error_class, pattern in _ERROR_PATTERNS:
        if pattern.search(signal):
            return {"error_class": error_class, **ERROR_POLICIES[error_class]}
    return {
        "error_class": "missing_prerequisite",
        **ERROR_POLICIES["missing_prerequisite"],
    }


def classify_error_main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Classify an error signal into a bounded recovery policy.")
    parser.add_argument("signal", nargs="?", help="Error class or message; reads stdin when omitted")
    args = parser.parse_args(argv)
    text = args.signal if args.signal is not None else sys.stdin.read(8192)
    result = classify_error_signal(text)
    print(json.dumps(result, ensure_ascii=False))
    return 0


def _is_windows_stub(path_str: str | None) -> bool:
    if not path_str:
        return False
    lower = path_str.replace("/", "\\").lower()
    return "\\windowsapps\\python" in lower or "\\system32\\python" in lower


def _lint_opencode_config(path: Path) -> dict:
    if not path.is_file():
        return {"status": "ok", "available": False, "path": str(path), "warnings": [], "errors": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"status": "error", "available": True, "path": str(path), "warnings": [], "errors": [f"invalid JSON: {type(exc).__name__}"]}
    warnings = []
    errors = []
    if not isinstance(data, dict):
        return {"status": "error", "available": True, "path": str(path), "warnings": [], "errors": ["root must be a JSON object"]}
    provider_obj = data.get("provider") if isinstance(data.get("provider"), dict) else {}
    providers_obj = data.get("providers") if isinstance(data.get("providers"), dict) else {}
    vercel = providers_obj.get("vercel") or provider_obj.get("vercel")
    encoding = None
    if isinstance(vercel, dict):
        settings = vercel.get("settings") if isinstance(vercel.get("settings"), dict) else {}
        encoding = settings.get("encoding")
        if vercel.get("npm") == "@ai-sdk/openai-compatible" or vercel.get("type") == "openai-compatible":
            warnings.append("vercel provider overrides built-in with openai-compatible")
    compaction = data.get("compaction")
    compaction_keys = sorted(compaction.keys()) if isinstance(compaction, dict) else None
    return {
        "status": "warn" if warnings else "ok",
        "available": True,
        "path": str(path),
        "has_provider": bool(provider_obj or providers_obj),
        "vercel_encoding": encoding if isinstance(encoding, str) else None,
        "compaction_keys": compaction_keys,
        "warnings": warnings,
        "errors": errors,
    }


def _scan_opencode_log(path: Path, since_hours: int, acknowledged_before: datetime | None = None) -> dict:
    if not path.is_file():
        return {"status": "ok", "available": False, "path": str(path), "counts": {}, "acknowledged_errors": {}}
    cutoff = datetime.now(timezone.utc) - timedelta(hours=since_hours)
    ts_re = re.compile(r"\b(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?Z?)\b")
    patterns = (
        ("zdr_unavailable", re.compile(r"No audited ZDR\b.*providers|zdr.*unavailable", re.I)),
        ("sse_event_too_large", re.compile(r"Pending SSE event exceeded|SSE.*exceed", re.I)),
        ("cli_path_or_usage_error", re.compile(r"Program Files/Git/|MSYS|unknown option|usage:", re.I)),
    )
    counts = {name: 0 for name, _ in patterns}
    acked = {name: 0 for name, _ in patterns}
    with path.open(encoding="utf-8", errors="replace") as source:
        for line in source:
            if "ERROR" not in line and "WARN" not in line:
                continue
            dt = None
            m = ts_re.search(line)
            if m:
                try:
                    dt = datetime.fromisoformat(m.group(1).replace(" ", "T").replace("Z", "+00:00"))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    if dt < cutoff:
                        continue
                except ValueError:
                    dt = None
            for name, pat in patterns:
                if pat.search(line):
                    if acknowledged_before is not None and dt is not None and dt <= acknowledged_before:
                        acked[name] += 1
                    else:
                        counts[name] += 1
                    break
    nonzero = {k: v for k, v in counts.items() if v > 0}
    nonzero_acked = {k: v for k, v in acked.items() if v > 0}
    status = "error" if nonzero.get("zdr_unavailable") else ("warn" if nonzero else "ok")
    return {
        "status": status,
        "available": True,
        "path": str(path),
        "since_hours": since_hours,
        "counts": nonzero,
        "acknowledged_errors": nonzero_acked,
    }


def _check_checkout_hygiene(repo: Path, *, fetch: bool = False) -> dict:
    if not (repo / ".git").exists():
        return {"status": "warn", "available": False, "path": str(repo), "reason": "not a git checkout"}
    if fetch:
        try:
            git(repo, "fetch", "--no-tags", "--quiet", "origin", "refs/heads/main", timeout=15)
        except (GitError, subprocess.TimeoutExpired):
            pass
    head = git(repo, "rev-parse", "HEAD")
    behind_ahead = None
    try:
        counts = git(repo, "rev-list", "--left-right", "--count", "HEAD...origin/main")
        parts = counts.split()
        if len(parts) == 2:
            behind_ahead = {"ahead": int(parts[0]), "behind": int(parts[1])}
    except GitError:
        pass
    porcelain = git(repo, "status", "--porcelain", "-uall")
    cache_files = 0
    real_dirty = []
    for line in porcelain.splitlines():
        if not line:
            continue
        rel = line[3:].strip()
        if "__pycache__" in rel or rel.endswith((".pyc", ".pyo", ".pyd")):
            cache_files += 1
        else:
            real_dirty.append(rel)
    status = "warn" if (real_dirty or cache_files or (behind_ahead and behind_ahead["behind"] > 0)) else "ok"
    return {
        "status": status,
        "available": True,
        "path": str(repo),
        "head": head,
        "origin_main": behind_ahead,
        "dirty_files": len(real_dirty),
        "cache_files": cache_files,
    }


def _lint_pi_settings(path: Path) -> dict:
    if not path.is_file():
        return {"status": "ok", "available": False, "path": str(path), "warnings": [], "errors": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"status": "error", "available": True, "path": str(path), "warnings": [], "errors": [f"invalid JSON: {type(exc).__name__}"]}
    if not isinstance(data, dict):
        return {"status": "error", "available": True, "path": str(path), "warnings": [], "errors": ["root must be a JSON object"]}
    retry = data.get("retry") if isinstance(data.get("retry"), dict) else {}
    provider = retry.get("provider") if isinstance(retry.get("provider"), dict) else {}
    max_retries = retry.get("maxRetries")
    timeout_ms = provider.get("timeoutMs")
    http_idle_ms = data.get("httpIdleTimeoutMs")
    warnings = []
    if isinstance(timeout_ms, (int, float)) and timeout_ms >= 1_800_000:
        warnings.append(f"retry.provider.timeoutMs is {int(timeout_ms)}ms (>=30m)")
    if isinstance(http_idle_ms, (int, float)) and http_idle_ms >= 1_800_000:
        warnings.append(f"httpIdleTimeoutMs is {int(http_idle_ms)}ms (>=30m)")
    return {
        "status": "warn" if warnings else "ok",
        "available": True,
        "path": str(path),
        "max_retries": max_retries,
        "provider_timeout_ms": timeout_ms,
        "http_idle_timeout_ms": http_idle_ms,
        "warnings": warnings,
        "errors": [],
    }


def _check_plugin_mirror(mirror_dir: Path, sync_state: Path | None) -> dict:
    result: dict = {"status": "ok", "available": mirror_dir.exists(), "path": str(mirror_dir)}
    if sync_state and sync_state.is_file():
        try:
            state = json.loads(sync_state.read_text(encoding="utf-8"))
            if isinstance(state, dict):
                result["sync_status"] = state.get("status")
                result["last_sha"] = state.get("sha") or state.get("head")
        except (OSError, json.JSONDecodeError):
            result["status"] = "warn"
            result["sync_status"] = "corrupt"
    return result


def doctor_main(argv=None) -> int:
    start = time.monotonic()
    parser = argparse.ArgumentParser(description="0-token Kafstyler and agent-runtime hygiene check.")
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--opencode-config", type=Path, default=Path.home() / ".config" / "opencode" / "opencode.json")
    parser.add_argument("--opencode-log", type=Path, default=Path.home() / ".local" / "share" / "opencode" / "log" / "opencode.log")
    parser.add_argument("--pi-settings", type=Path, default=Path.home() / ".pi" / "agent" / "settings.json")
    parser.add_argument("--plugin-mirror", type=Path, default=Path.home() / ".gemini" / "config" / "plugins" / "kafstyler")
    parser.add_argument("--sync-state", type=Path, default=Path.home() / ".codex" / "skills" / "kafstyler" / "sync-state.json")
    parser.add_argument("--since-hours", type=int, default=24)
    parser.add_argument("--acknowledged-before", help="ISO-8601 watermark; log errors <= this timestamp are reported under acknowledged_errors instead of blocking")
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--strict", action="store_true", help="Treat dirty upstream checkout as blocking error (exit 2)")
    args = parser.parse_args(argv)

    ack_dt = None
    if args.acknowledged_before:
        try:
            ack_dt = datetime.fromisoformat(args.acknowledged_before.replace("Z", "+00:00"))
            if ack_dt.tzinfo is None:
                ack_dt = ack_dt.replace(tzinfo=timezone.utc)
        except ValueError:
            print(json.dumps({"status": "error", "reason": f"invalid --acknowledged-before timestamp: {args.acknowledged_before}"}, ensure_ascii=False), file=sys.stderr)
            return 2

    py_which = shutil.which("python")
    uv_which = shutil.which("uv")
    py_stub = _is_windows_stub(py_which)
    runtime_check = {
        "status": "error" if (py_stub and not uv_which) else ("warn" if py_stub else "ok"),
        "python_on_path": py_which,
        "python_is_windows_stub": py_stub,
        "uv_available": bool(uv_which),
    }
    checkout_check = _check_checkout_hygiene(args.repo.resolve(), fetch=args.fetch)
    if args.strict and checkout_check.get("dirty_files", 0) > 0:
        checkout_check["status"] = "error"
    config_check = _lint_opencode_config(args.opencode_config)
    log_check = _scan_opencode_log(args.opencode_log, args.since_hours, acknowledged_before=ack_dt)
    pi_settings_check = _lint_pi_settings(args.pi_settings)
    mirror_check = _check_plugin_mirror(args.plugin_mirror, args.sync_state)

    checks = {
        "runtime": runtime_check,
        "checkout": checkout_check,
        "opencode_config": config_check,
        "opencode_log": log_check,
        "pi_settings": pi_settings_check,
        "plugin_mirror": mirror_check,
    }
    recovery_hints = []
    if runtime_check["python_is_windows_stub"]:
        recovery_hints.append(classify_error_signal("stub_runtime"))
    if checkout_check.get("cache_files", 0) > 0:
        recovery_hints.append(classify_error_signal("dirty_generated_cache"))
    if config_check.get("status") == "error":
        recovery_hints.append(classify_error_signal("provider_misconfig"))
    if log_check.get("counts", {}).get("zdr_unavailable"):
        recovery_hints.append(classify_error_signal("zdr_unavailable"))
    if log_check.get("counts", {}).get("sse_event_too_large"):
        recovery_hints.append(classify_error_signal("sse_event_too_large"))
    if log_check.get("counts", {}).get("cli_path_or_usage_error"):
        recovery_hints.append(classify_error_signal("cli_path_mangling"))

    statuses = [c["status"] for c in checks.values()]
    overall = "error" if "error" in statuses else ("warn" if "warn" in statuses else "ok")
    exit_code = 2 if overall == "error" else (1 if overall == "warn" else 0)
    elapsed_ms = int((time.monotonic() - start) * 1000)
    print(json.dumps({
        "status": overall,
        "elapsed_ms": elapsed_ms,
        "checks": checks,
        "recovery_hints": recovery_hints,
    }, ensure_ascii=False))
    return exit_code


def _fingerprint_inputs(inputs: list[Path]) -> tuple[str, dict[str, str]]:
    files: dict[str, str] = {}
    for raw in inputs:
        target = raw.resolve()
        if not target.exists():
            raise FileNotFoundError(f"input does not exist: {raw}")
        if target.is_file():
            digest = hashlib.sha256(target.read_bytes()).hexdigest()
            files[target.as_posix()] = digest
        elif target.is_dir():
            for entry in sorted(target.rglob("*")):
                if not entry.is_file():
                    continue
                rel = entry.relative_to(target)
                if any(part in ("__pycache__", ".git") for part in rel.parts):
                    continue
                digest = hashlib.sha256(entry.read_bytes()).hexdigest()
                files[f"{target.name}/{rel.as_posix()}"] = digest
        else:
            raise ValueError(f"unsupported input: {raw}")
    h = hashlib.sha256()
    for rel_key in sorted(files):
        h.update(f"{rel_key}\0{files[rel_key]}\n".encode("utf-8"))
    return h.hexdigest(), files


def consolidate_precheck_main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="0-token SHA-256 unchanged-skip precheck for memory consolidation.")
    parser.add_argument("--input", type=Path, action="append", required=True, dest="inputs", help="Input file or directory (repeatable, read-only)")
    parser.add_argument("--state-file", type=Path, required=True, help="Local state JSON file outside the repo")
    parser.add_argument("--commit-state", action="store_true", help="Atomically write the new fingerprint to --state-file")
    args = parser.parse_args(argv)
    try:
        fingerprint, current_files = _fingerprint_inputs(args.inputs)
    except (OSError, ValueError) as exc:
        print(json.dumps({"status": "error", "reason": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2

    prev_fingerprint = None
    prev_files: dict[str, str] = {}
    if args.state_file.is_file():
        try:
            saved = json.loads(args.state_file.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                prev_fingerprint = saved.get("fingerprint")
                if isinstance(saved.get("files"), dict):
                    prev_files = saved["files"]
        except (OSError, json.JSONDecodeError):
            prev_fingerprint = None

    if prev_fingerprint == fingerprint:
        print(json.dumps({"status": "noop", "reason": "unchanged", "fingerprint": fingerprint, "file_count": len(current_files)}, ensure_ascii=False))
        return 1

    added = sorted(k for k in current_files if k not in prev_files)
    removed = sorted(k for k in prev_files if k not in current_files)
    modified = sorted(k for k in current_files if k in prev_files and current_files[k] != prev_files[k])
    if args.commit_state:
        args.state_file.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({"fingerprint": fingerprint, "files": current_files}, ensure_ascii=False, indent=2) + "\n"
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=args.state_file.parent, delete=False, suffix=".tmp") as tmp:
            tmp.write(payload)
            tmp_path = Path(tmp.name)
        tmp_path.replace(args.state_file)
    print(json.dumps({
        "status": "changed",
        "fingerprint": fingerprint,
        "file_count": len(current_files),
        "delta": {"added": added, "modified": modified, "removed": removed},
        "state_committed": bool(args.commit_state),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    command = sys.argv[1:2]
    if command == ["handoff"]:
        sys.exit(handoff_main(sys.argv[2:]))
    if command == ["gate"]:
        sys.exit(gate_main(sys.argv[2:]))
    if command == ["doctor"]:
        sys.exit(doctor_main(sys.argv[2:]))
    if command == ["classify-error"]:
        sys.exit(classify_error_main(sys.argv[2:]))
    if command == ["consolidate-precheck"]:
        sys.exit(consolidate_precheck_main(sys.argv[2:]))
    sys.exit(main(sys.argv[1:]))
