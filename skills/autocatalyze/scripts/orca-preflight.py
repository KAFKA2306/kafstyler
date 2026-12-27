#!/usr/bin/env -S uv run --no-project --managed-python --python 3.12
"""Read-only Git checkout gate and authorized worker handoff."""

import argparse
import ast
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import tokenize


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


_UNREASONED_TRUST_RE = re.compile(r"\b(?:TODO|TBD|FIXME|PLACEHOLDER|ASSUME|ADMIT)\b", re.I)
_CDD_SKIP_DIRS = frozenset({".git", ".venv", "venv", "__pycache__", "node_modules"})
_TRUSTED_TAG = "#" + " TRUSTED:"
_CORE_GATE_PATHS = (
    "scripts/transfer_kit.py",
    "scripts/ux_journey_check.py",
    "skills/autocatalyze/scripts/orca-preflight.py",
    "skills/canonicalize/scripts/export-skills.py",
)


def _is_silent_handler(body: list[ast.stmt]) -> bool:
    if len(body) != 1:
        return False
    stmt = body[0]
    if isinstance(stmt, (ast.Pass, ast.Continue)):
        return True
    if isinstance(stmt, ast.Return):
        val = stmt.value
        if val is None:
            return True
        if isinstance(val, ast.Constant) and val.value in (False, "", 0):
            return True
        if isinstance(val, (ast.Dict, ast.List)) and not (
            (isinstance(val, ast.Dict) and val.keys)
            or (isinstance(val, ast.List) and val.elts)
        ):
            return True
    return False


def _extract_trusted_comments(source: str, rel: str) -> tuple[dict[int, str], list[str]]:
    trusted_by_line: dict[int, str] = {}
    violations: list[str] = []
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        if tok.type != tokenize.COMMENT:
            continue
        comment = tok.string
        if _TRUSTED_TAG not in comment:
            continue
        reason = comment.split(_TRUSTED_TAG, 1)[1].strip()
        lineno = tok.start[0]
        if len(reason) < 8 or _UNREASONED_TRUST_RE.search(reason):
            violations.append(f"{rel}:{lineno}: unreasoned {_TRUSTED_TAG} annotation")
        else:
            trusted_by_line[lineno] = reason
    return trusted_by_line, violations


def run_cdd_check(repo: Path, paths: list[str] | None = None) -> dict:
    violations: list[str] = []
    trusted: list[dict[str, str]] = []
    scanned = 0
    if paths:
        targets = [repo / p for p in paths if (repo / p).is_file()]
    else:
        targets = sorted(repo.rglob("*.py"))
    for path in targets:
        if any(part in _CDD_SKIP_DIRS for part in path.relative_to(repo).parts):
            continue
        rel = path.relative_to(repo).as_posix()
        source = path.read_text(encoding="utf-8")
        scanned += 1
        trusted_by_line, comment_violations = _extract_trusted_comments(source, rel)
        violations.extend(comment_violations)
        for lineno, reason in sorted(trusted_by_line.items()):
            trusted.append({"boundary": f"{rel}:{lineno}", "reason": reason})
        tree = ast.parse(source, filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler):
                if node.type is None:
                    violations.append(f"{rel}:{node.lineno}: bare except:")
                elif _is_silent_handler(node.body) and node.lineno not in trusted_by_line:
                    violations.append(f"{rel}:{node.lineno}: silent except handler")
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                mod = getattr(node, "module", "") or ""
                names = [alias.name for alias in node.names]
                is_mock = (
                    "unittest.mock" in mod
                    or any(n in ("MagicMock", "patch", "mock") for n in names)
                )
                if is_mock and node.lineno not in trusted_by_line:
                    violations.append(f"{rel}:{node.lineno}: disallowed mock import")
            elif isinstance(node, ast.Call):
                func = node.func
                is_sleep = (
                    isinstance(func, ast.Attribute)
                    and func.attr == "sleep"
                    and isinstance(func.value, ast.Name)
                    and func.value.id == "time"
                )
                if is_sleep and node.lineno not in trusted_by_line:
                    violations.append(f"{rel}:{node.lineno}: unannotated time.sleep")
    return {
        "status": "fail" if violations else "ok",
        "files_scanned": scanned,
        "violations": violations,
        "trust_partition": {
            "proven": [] if violations else [f"cdd-ast:{scanned}-files"],
            "tested": [],
            "trusted": trusted,
            "not_applicable": [],
        },
    }


def cdd_check_main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="0-token AST CDD & Trust-Gate static scanner.")
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--path", action="append", dest="paths", help="Relative Python file to scan (repeatable)")
    parser.add_argument("--core", action="store_true", help="Scan only core gate scripts")
    args = parser.parse_args(argv)
    paths = list(_CORE_GATE_PATHS) if args.core else args.paths
    result = run_cdd_check(args.repo.resolve(), paths=paths)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] == "ok" else 1


def gate_main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Run deterministic preconditions, CDD AST check, and verification commands.")
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    _add_preconditions(parser)
    args = parser.parse_args(argv)
    repo = args.repo.resolve()
    try:
        state = inspect(repo)
        if state["status"] != "ready":
            raise ValueError("checkout not ready: " + "; ".join(state["reasons"]))
        cdd = run_cdd_check(repo)
        if cdd["status"] != "ok":
            raise ValueError("cdd-check failed: " + "; ".join(cdd["violations"][:5]))
        ux_manifest = repo / "references" / "kafstyler-ux-journey.json"
        ux_script = repo / "scripts" / "ux_journey_check.py"
        if ux_manifest.is_file() and ux_script.is_file():
            rc = subprocess.run(
                [sys.executable, "-B", str(ux_script), "validate", str(ux_manifest), "--root", str(repo)],
                cwd=str(repo), shell=False, check=False,
            ).returncode
            if rc != 0:
                raise ValueError(f"ux-journey self-audit failed ({rc})")
        _run_checks(args)
        _run_verifications(args.verify, str(repo))
        return 0
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"gate: {error}", file=sys.stderr)
        return 2


RUNNERS = ("agy", "codex", "claude")


def _agent_hooks():
    scripts = str(Path(__file__).resolve().parents[3] / "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    import agent_hooks

    return agent_hooks


def run(args: argparse.Namespace) -> int:
    if args.task == "-":
        task = sys.stdin.read(32_001)
    else:
        with Path(args.task).open(encoding="utf-8", newline="") as source:
            task = source.read(32_001)
    if not task.strip() or len(task.encode()) > 32_000 or "\x00" in task:
        raise ValueError("work item must be nonempty UTF-8, at most 32,000 bytes, without NUL")
    context, digest = _agent_hooks().skill_context(args.skill)
    task = f"{context}\n\n## Approved work item\n\n{task}"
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
        print(f"handoff: {runner} skill={args.skill} sha256={digest}", file=sys.stderr, flush=True)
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
    parser.add_argument("--skill", choices=_agent_hooks().NAMES, default="autocatalyze", help="Canonical skill included before starting a runner")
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
    "unknown": {
        "retryable": False, "max_retries": 0, "escalate": True, "exit_code": 2, "ms_hint": 0,
        "action": "inspect redacted error signal before acting",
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
    ("rate_limit", re.compile(r"rate[\s_-]?limit(?:ed)?|\b429\b|quota.?exhaust|too many requests|\b\d+[\s-]hour limit\b|limit is used up|usage limit", re.I)),
    ("transient_net", re.compile(r"transient_net|ECONNRESET|ETIMEDOUT|timeout|socket hang up|50[234]\b", re.I)),
    ("provider_misconfig", re.compile(r"provider_misconfig|openai-compatible|invalid.*provider|corrupt.*config", re.I)),
    ("missing_prerequisite", re.compile(r"missing_prerequisite|command not found|not recognized|no such file|enoent|module not found|not set|not installed|missing env", re.I)),
)


def classify_error_signal(text: str) -> dict:
    signal = text.strip()
    if signal in ERROR_POLICIES:
        return {"error_class": signal, **ERROR_POLICIES[signal]}
    for error_class, pattern in _ERROR_PATTERNS:
        if pattern.search(signal):
            return {"error_class": error_class, **ERROR_POLICIES[error_class]}
    return {
        "error_class": "unknown",
        **ERROR_POLICIES["unknown"],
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


def _find_windows_python_shadow(
    py_which: str | None,
    path_env: str | None = None,
    *,
    is_windows: bool | None = None,
) -> tuple[str, int] | None:
    if not (os.name == "nt" if is_windows is None else is_windows):
        return None
    raw_path = os.environ.get("PATH", "") if path_env is None else path_env
    py_dir = os.path.normcase(os.path.abspath(os.path.dirname(py_which))) if py_which else None
    for entry in raw_path.split(os.pathsep):
        if not entry:
            continue
        candidate = Path(entry) / "python"
        if candidate.is_file():
            size = candidate.stat().st_size
            if _is_windows_stub(str(candidate)) or size == 0:
                return str(candidate), size
        if py_dir is not None and os.path.normcase(os.path.abspath(entry)) == py_dir:
            break
    return None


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
        git(repo, "fetch", "--no-tags", "--quiet", "origin", "refs/heads/main", timeout=15)
    head = git(repo, "rev-parse", "HEAD")
    behind_ahead = None
    refs = subprocess.run(
        ["git", "-C", str(repo), "show-ref", "--verify", "--quiet", "refs/remotes/origin/main"],
        capture_output=True, check=False,
    )
    if refs.returncode == 0:
        counts = git(repo, "rev-list", "--left-right", "--count", "HEAD...origin/main")
        parts = counts.split()
        if len(parts) == 2:
            behind_ahead = {"ahead": int(parts[0]), "behind": int(parts[1])}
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
        except (OSError, json.JSONDecodeError) as exc:
            result["status"] = "error"
            result["sync_status"] = "corrupt"
            result["error"] = f"{type(exc).__name__}: {exc}"
            return result
        if isinstance(state, dict):
            sync_status = state.get("status")
            commit = state.get("commit")
            result["sync_status"] = sync_status
            result["last_sha"] = commit if isinstance(commit, str) else None
            if sync_status == "error":
                result["status"] = "error"
            elif sync_status not in (None, "ok"):
                result["status"] = "warn"
    return result


def _resolve_orca_cli() -> str:
    """Resolve Orca CLI deterministically, never matching Windows desktop GUI Orca.exe."""
    explicit = os.environ.get("ORCA_CLI_COMMAND", "").strip()
    if explicit:
        p = Path(explicit)
        if not p.is_file():
            raise RuntimeError(f"ORCA_CLI_COMMAND not found: {explicit}")
        return str(p)
    path_env = os.environ.get("PATH", "")
    for raw_dir in path_env.split(os.pathsep):
        if not raw_dir:
            continue
        d = Path(raw_dir)
        exe = d / "orca.exe"
        cmd = d / "orca.cmd"
        if exe.is_file() and cmd.is_file():
            return str(exe)
    local_appdata = os.environ.get("LOCALAPPDATA", "")
    if local_appdata:
        candidate = Path(local_appdata) / "Programs" / "orca" / "resources" / "bin" / "orca.exe"
        if candidate.is_file():
            return str(candidate)
    which_orca = shutil.which("orca", path=path_env) if path_env else None
    if which_orca:
        wp = Path(which_orca)
        parts = [part.lower() for part in wp.parts]
        if wp.name.lower() == "orca.exe" and not ("bin" in parts and "resources" in parts) and not (wp.parent / "orca.cmd").is_file():
            raise RuntimeError(f"PATH matched desktop GUI Orca.exe (not CLI): {which_orca}")
        return str(wp)
    raise RuntimeError("orca CLI not found (set ORCA_CLI_COMMAND or install Orca CLI)")


def _orca_json(*args: str) -> dict:
    """Run a read-only Orca CLI query and return its result, failing loudly."""
    executable = _resolve_orca_cli()
    done = subprocess.run(
        [executable, *args, "--json"], capture_output=True, encoding="utf-8", timeout=60, check=False,
    )
    if done.returncode != 0:
        raise RuntimeError(f"orca {' '.join(args)} failed (exit {done.returncode}): {done.stdout[:300]}{done.stderr[:300]}")
    return json.loads(done.stdout)["result"]


# Items closed from this moment on must say where the result was used; older ones are only unrecorded.
USE_REQUIRED_SINCE_MS = datetime(2026, 12, 23, tzinfo=timezone(timedelta(hours=9))).timestamp() * 1000
_USE_LINE = re.compile(r"^[ \t]*使用先[:：](.*)$", re.MULTILINE)


def _use_state(item: dict) -> str:
    """Classify a done Item as used, line_without_use or unrecorded from its note and comments."""
    text = "\n".join([item.get("closeNote") or "", *item.get("comments", [])])
    values = [value.strip() for value in _USE_LINE.findall(text)]
    if not values:
        return "unrecorded"
    empty = ("", "-", "なし", "未定", "TBD")
    concrete = any(v not in empty and not v.startswith(("未使用", "不明")) for v in values)
    return "used" if concrete else "line_without_use"


def _read_item_store() -> list[dict]:
    """Read Items with their comments from Orca's local store (the CLI needs one call per Item for comments)."""
    path = Path(os.environ.get("APPDATA", "~")).expanduser() / "orca" / "bot-items.sqlite"
    connection = sqlite3.connect(f"file:{path.resolve().as_posix()}?mode=ro", uri=True)
    try:
        comments: dict[str, list[str]] = {}
        for uid, data in connection.execute("SELECT item_uid, data FROM item_events WHERE kind = 'commented' ORDER BY id"):
            comments.setdefault(uid, []).append(json.loads(data).get("text") or "")
        return [
            {"uid": uid, "number": number, "status": status, "closedAt": closed, "closeNote": note, "comments": comments.get(uid, [])}
            for uid, number, status, closed, note in connection.execute(
                "SELECT uid, number, status, closed_at, close_note FROM items"
            )
        ]
    finally:
        connection.close()


def _load_delivery_records(path: Path | None, *, with_items: bool) -> dict:
    """Return real automation runs (and Items) from a snapshot file or the live Orca CLI."""
    if path is not None:
        return json.loads(path.read_text(encoding="utf-8"))
    records = {
        "automations": _orca_json("automations", "list")["automations"],
        "runs": _orca_json("automations", "runs")["runs"],
        "items": [],
        "unreadable_bots": [],
    }
    if with_items:
        for bot in _orca_json("bot", "list")["bots"]:
            cursor = None
            while True:
                try:
                    page = _orca_json(
                        "bot", "item", "list", "--bot", bot["name"], "--all", "--limit", "100",
                        *(["--cursor", cursor] if cursor else []),
                    )
                except RuntimeError as error:
                    records["unreadable_bots"].append({"name": bot["name"], "error": " ".join(str(error).split())[:200]})
                    break
                records["items"] += page["items"]
                cursor = page.get("nextCursor")
                if not cursor:
                    break
        comments = {item["uid"]: item["comments"] for item in _read_item_store()}
        for item in records["items"]:
            item["comments"] = comments.get(item["uid"], [])
    else:
        records["items"] = _read_item_store()
    return records


def _delivered(run: dict) -> bool:
    # A run can be "completed" while its result was never posted; that is not delivery.
    return run["status"] == "completed" and not run.get("error")


def summarize_delivery(records: dict, *, since_ms: float = 0) -> dict:
    """Count what reached the requester; a finished worker alone is not counted as value."""
    settled = sorted(
        (r for r in records["runs"] if r["status"] not in ("skipped_precheck", "dispatched")),
        key=lambda r: r["createdAt"],
    )
    window = [r for r in settled if r["createdAt"] >= since_ms]
    failures: dict[str, int] = {}
    for run in window:
        if not _delivered(run):
            reason = re.sub(r"\d+", "N", str(run.get("error") or run["status"]))[:100]
            failures[reason] = failures.get(reason, 0) + 1
    stuck = []
    for automation in records["automations"]:
        if not automation.get("enabled"):
            continue
        streak = 0
        for run in reversed([r for r in settled if r["automationId"] == automation["id"]]):
            if _delivered(run):
                break
            streak += 1
        if streak >= 2:
            stuck.append({"id": automation["id"], "name": automation["name"], "failed_in_a_row": streak})
    delivered = sum(_delivered(r) for r in window)
    done = [i for i in records.get("items", []) if i["status"] == "done" and (i.get("closedAt") or 0) >= since_ms]
    # A dispatch link only says a worker ran, so it is not evidence.
    evidenced = sum(
        bool(i.get("closeNote")) or any(link.get("kind") != "dispatch" for link in i.get("links") or [])
        for i in done
    )
    states = [_use_state(i) for i in done]
    used = states.count("used")
    return {
        "runs": {
            "attempted": len(window),
            "delivered": delivered,
            "delivery_rate": round(delivered / len(window), 3) if window else None,
            "failures": dict(sorted(failures.items(), key=lambda kv: -kv[1])),
        },
        "items": {
            "done": len(done),
            "done_with_evidence": evidenced,
            "done_without_evidence": len(done) - evidenced,
            "used": used,
            "used_rate": round(used / len(done), 3) if done else None,
            "line_without_use": states.count("line_without_use"),
            "use_unrecorded": states.count("unrecorded"),
        },
        "unreadable_bots": records.get("unreadable_bots", []),
        "stuck_automations": sorted(stuck, key=lambda s: -s["failed_in_a_row"]),
    }


def _check_delivery(path: Path | None) -> dict:
    try:
        records = _load_delivery_records(path, with_items=False)
        summary = summarize_delivery(records)
    except (OSError, RuntimeError, KeyError, ValueError, sqlite3.Error, subprocess.TimeoutExpired) as error:
        return {"status": "warn", "measured": False, "error": f"{type(error).__name__}: {error}"}
    stuck = summary["stuck_automations"]
    missing_use = sorted(
        item["number"] for item in records.get("items", [])
        if item["status"] == "done" and (item.get("closedAt") or 0) >= USE_REQUIRED_SINCE_MS and _use_state(item) != "used"
    )
    return {
        "status": "warn" if stuck or missing_use else "ok",
        "measured": True,
        "stuck_automations": stuck,
        "done_without_use_count": len(missing_use),
        "done_without_use": missing_use[-20:],
    }


def _check_agent_hooks(home: Path) -> dict:
    """File-state check: an installed agent without the Kafstyler mechanism is a warning."""
    rows = _agent_hooks().Installer(home, "check", cli=False).run()
    missing = [f"{row['agent']}: {row['path']}" for row in rows if not row["ok"]]
    return {"status": "warn" if missing else "ok", "agents": len(rows), "missing": missing}


# Operational invariants from the owner rules of 2026-12-27 (Item 617). Each finding is a warning with its evidence.
_BACKUP_NAME = re.compile(r"[.\-_](bak|staged)", re.IGNORECASE)
_SUPERSEDED_KEY = re.compile(r"^superseded_by\s*:", re.MULTILINE)
_SUPERSEDED_BANNER_WINDOW = 1200
_FINISHED_ITEM_STATUSES = ("done", "cancelled", "canceled")


def _live_backup_files(repo: Path) -> list[str]:
    """Backup or staging leftovers in the checkout, tracked or not, ignored or not (zero tolerance in production dirs)."""
    listing = git(repo, "ls-files", "-c", "-o")
    return sorted(rel for rel in listing.splitlines() if rel and _BACKUP_NAME.search(Path(rel).name))


# Production homes of the agent runtimes on this PC; a backup left in them is live (zero tolerance).
_PRODUCTION_DIRS = (
    (".codex", "skills", "kafstyler"),
    (".agents", "skills"),
    (".gemini", "config"),
    (".pi", "agent"),
    (".config", "opencode"),
    (".local", "bin"),
    ("AppData", "Roaming", "orca", "claude-profiles"),
)
_PRODUCTION_DEPTH = 5


def _production_backup_files(home: Path) -> list[str]:
    found = []
    for parts in _PRODUCTION_DIRS:
        root = home.joinpath(*parts)
        if not root.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            depth = Path(dirpath).relative_to(root).parts
            if len(depth) >= _PRODUCTION_DEPTH:
                dirnames[:] = []
            for name in filenames:
                if _BACKUP_NAME.search(name):
                    found.append(str(Path(dirpath, name)))
    return sorted(found)


def _superseded_without_banner(repo: Path) -> list[str]:
    """A design document with `superseded_by:` must say `Superseded` at the top of its body, not only in the title."""
    missing = []
    for rel in git(repo, "ls-files", "-c", "--", "*.md").splitlines():
        text = (repo / rel).read_text(encoding="utf-8", errors="replace")
        if _SUPERSEDED_KEY.search(text) and "Superseded" not in text[:_SUPERSEDED_BANNER_WINDOW]:
            missing.append(rel)
    return missing


def _automation_rules(path: Path | None) -> dict:
    """Duplicate enabled automations (one purpose, one dispatcher) and Items waiting on a disabled automation."""
    try:
        records = _load_delivery_records(path, with_items=True)
    except (OSError, RuntimeError, KeyError, ValueError, sqlite3.Error, subprocess.TimeoutExpired) as error:
        return {"measured": False, "error": f"{type(error).__name__}: {error}"}
    automations = records.get("automations", [])
    enabled = [a for a in automations if a.get("enabled")]
    by_name: dict[str, list[str]] = {}
    by_prompt: dict[str, list[str]] = {}
    for a in enabled:
        by_name.setdefault(a["name"].strip(), []).append(a["id"])
        prompt = " ".join((a.get("prompt") or "").split())
        if prompt:
            by_prompt.setdefault(hashlib.sha256(prompt.encode("utf-8")).hexdigest(), []).append(a["id"])
    duplicates = [ids for group in (by_name, by_prompt) for ids in group.values() if len(ids) > 1]
    disabled = {a["id"][:8]: a["name"] for a in automations if not a.get("enabled")}
    waits = []
    for item in records.get("items", []):
        wait = item.get("wait") or {}
        text = wait.get("text") or ""
        if item.get("status") in _FINISHED_ITEM_STATUSES or not text:
            continue
        for prefix, name in disabled.items():
            if re.search(rf"\b{re.escape(prefix)}\b", text):
                waits.append({"item": item.get("number"), "automation_prefix": prefix, "automation_name": name})
    return {"measured": True, "duplicate_enabled": duplicates, "disabled_wait_refs": waits}


def _check_ops_rules(repo: Path, records_path: Path | None, home: Path | None = None) -> dict:
    """0-token: live .bak*/.staged* files, superseded docs without banner, duplicate automations, Items waiting on disabled ones."""
    if not (repo / ".git").exists():
        return {"status": "warn", "reason": "not a git checkout", "path": str(repo)}
    backups = _live_backup_files(repo)
    production = _production_backup_files(home) if home is not None else []
    superseded = _superseded_without_banner(repo)
    automation = _automation_rules(records_path)
    problems = bool(backups or production or superseded)
    if automation["measured"]:
        problems = problems or bool(automation["duplicate_enabled"] or automation["disabled_wait_refs"])
    status = "warn" if (problems or not automation["measured"]) else "ok"
    return {
        "status": status,
        "live_backup_files": backups,
        "production_backup_files": production,
        "superseded_without_banner": superseded,
        "automation": automation,
    }


def _scripts_dir() -> str:
    scripts = str(Path(__file__).resolve().parents[3] / "scripts")
    if scripts not in sys.path:
        sys.path.append(scripts)
    return scripts


def _check_runtimes(home: Path) -> dict:
    """Node, uv and agent CLIs run and Node meets pi's minimum; a failing one is a warning with its reason."""
    _scripts_dir()
    from agent_hooks import Installer

    installer = Installer(home, "check", cli=True)
    installer.runtimes()
    failing = [f"{row['agent']}: {row['detail']}" for row in installer.rows if not row["ok"]]
    return {"status": "warn" if failing else "ok", "tools": len(installer.rows), "failing": failing}


def _check_skill_usage(home: Path) -> dict:
    """0-token: how often answers read a kafstyler skill (30 days), and gate violations in the last 24 hours."""
    _scripts_dir()
    from agent_usage import UNMEASURED, summarize

    report = summarize(home, days=30, gate_hours=24)
    status = "warn" if report["violations"] or report["unreadable"] else "ok"
    keys = ("service", "answers", "called", "rate", "gated")
    return {"status": status, "window_days": 30, "violations_24h": report["violations"],
            "services": [{k: row[k] for k in keys} for row in report["services"]],
            "gate": report["gate"], "excluded": report["excluded"], "unreadable": report["unreadable"],
            "unmeasured": list(UNMEASURED)}


def outcomes_main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Measure delivered results from real Orca records. Exit 0 ok, 1 stuck automations, 2 unmeasured."
    )
    parser.add_argument("--days", type=float, default=30)
    parser.add_argument("--records", type=Path, help="JSON snapshot {automations, runs, items} instead of the live CLI")
    args = parser.parse_args(argv)
    since_ms = (time.time() - args.days * 86400) * 1000
    summary = summarize_delivery(_load_delivery_records(args.records, with_items=True), since_ms=since_ms)
    print(json.dumps({"days": args.days, **summary}, ensure_ascii=False))
    return 1 if summary["stuck_automations"] else 0


def doctor_main(argv=None) -> int:
    start = time.monotonic()
    parser = argparse.ArgumentParser(description="0-token Kafstyler and agent-runtime hygiene check.")
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--opencode-config", type=Path, default=Path.home() / ".config" / "opencode" / "opencode.json")
    parser.add_argument("--opencode-log", type=Path, default=Path.home() / ".local" / "share" / "opencode" / "log" / "opencode.log")
    parser.add_argument("--pi-settings", type=Path, default=Path.home() / ".pi" / "agent" / "settings.json")
    parser.add_argument("--plugin-mirror", type=Path, default=Path.home() / ".gemini" / "config" / "plugins" / "kafstyler")
    parser.add_argument("--sync-state", type=Path, default=Path.home() / ".codex" / "skills" / "kafstyler" / "sync-state.json")
    parser.add_argument("--agent-home", type=Path, default=Path.home(), help="home inspected for agent hooks")
    parser.add_argument("--since-hours", type=int, default=24)
    parser.add_argument("--delivery-records", type=Path, help="JSON snapshot instead of the live Orca CLI")
    parser.add_argument("--acknowledged-before", help="ISO-8601 watermark; log errors <= this timestamp are reported under acknowledged_errors instead of blocking")
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--skip-runtimes", action="store_true", help="skip the host runtime and CLI probes (tests)")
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
    py_shadow = _find_windows_python_shadow(py_which)
    py_stub = _is_windows_stub(py_which) or py_shadow is not None
    runtime_check = {
        "status": "error" if (py_stub and not uv_which) else ("warn" if py_stub else "ok"),
        "python_on_path": py_which,
        "python_is_windows_stub": py_stub,
        "uv_available": bool(uv_which),
    }
    if py_shadow is not None:
        runtime_check["python_shadow"] = py_shadow[0]
        runtime_check["python_shadow_bytes"] = py_shadow[1]
    checkout_check = _check_checkout_hygiene(args.repo.resolve(), fetch=args.fetch)
    if args.strict and checkout_check.get("dirty_files", 0) > 0:
        checkout_check["status"] = "error"
    config_check = _lint_opencode_config(args.opencode_config)
    log_check = _scan_opencode_log(args.opencode_log, args.since_hours, acknowledged_before=ack_dt)
    pi_settings_check = _lint_pi_settings(args.pi_settings)
    mirror_check = _check_plugin_mirror(args.plugin_mirror, args.sync_state)
    if (
        mirror_check.get("available")
        and mirror_check.get("status") == "ok"
        and mirror_check.get("last_sha")
        and checkout_check.get("head")
        and checkout_check.get("dirty_files", 0) == 0
        and mirror_check["last_sha"] != checkout_check["head"]
    ):
        mirror_check["status"] = "error"
        mirror_check["mirror_drift"] = True

    checks = {
        "runtime": runtime_check,
        "checkout": checkout_check,
        "opencode_config": config_check,
        "opencode_log": log_check,
        "pi_settings": pi_settings_check,
        "plugin_mirror": mirror_check,
        "delivery": _check_delivery(args.delivery_records),
        "agent_hooks": _check_agent_hooks(args.agent_home),
        "runtimes": {"status": "skipped"} if args.skip_runtimes else _check_runtimes(args.agent_home),
        "skill_usage": _check_skill_usage(args.agent_home),
        "ops_rules": _check_ops_rules(args.repo.resolve(), args.delivery_records, args.agent_home),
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


_SLOT_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_TRIM_ERROR_RE = re.compile(
    r"\b(?:error|err|warn|warning|fail|failed|failure|exception|traceback|timeout|timed\s*out|zdr|denied|refused|econnrefused|econnreset)\b",
    re.I,
)


def _read_lock_holder(meta_path: Path) -> dict | None:
    if not meta_path.is_file():
        return None
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {k: data[k] for k in ("pid", "started_at_utc", "label", "slot") if k in data}
    except (OSError, json.JSONDecodeError):
        return None
    return None


def _try_acquire_lock(lock_path: Path):
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = lock_path.open("a+")
    try:
        _locking(handle)
        return handle
    except (BlockingIOError, OSError) as error:
        handle.close()
        if isinstance(error, OSError) and error.errno not in (None, 13, 36) and getattr(error, "winerror", None) not in (None, 33, 36):
            raise
        return None


def local_llm_lock_main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "0-token non-blocking OS file lock for direct GPU/llama.cpp launchers only "
            "(trials, evals, perf checks, model downloads). NEVER wrap HTTP gateway callers "
            "(pi, bots, automations), which are already FIFO-serialized by the gateway."
        )
    )
    parser.add_argument("--slot", required=True, help="Safe slot name matching [A-Za-z0-9._-]+")
    parser.add_argument("--lock-dir", type=Path, default=Path.home() / ".orca" / "locks", help="Lock directory (outside repos)")
    parser.add_argument("--label", default="", help="Short caller label (capped at 120 chars; no secrets)")
    parser.add_argument("--wait-ms", type=int, default=0, help="Max wait milliseconds (0..30000)")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="Non-blocking probe")
    mode.add_argument("--run", action="store_true", help="Acquire lock, execute command after --, release lock")
    parser.add_argument("cmd", nargs=argparse.REMAINDER, help="Command to run after --")
    args = parser.parse_args(argv)

    if not _SLOT_RE.match(args.slot):
        print(json.dumps({"status": "error", "reason": "invalid --slot; allowed [A-Za-z0-9._-]+"}, ensure_ascii=False), file=sys.stderr)
        return 2
    if args.wait_ms < 0 or args.wait_ms > 30000:
        print(json.dumps({"status": "error", "reason": "--wait-ms must be between 0 and 30000"}, ensure_ascii=False), file=sys.stderr)
        return 2

    lock_dir = args.lock_dir.expanduser().resolve()
    lock_path = lock_dir / f"{args.slot}.lock"
    meta_path = lock_dir / f"{args.slot}.meta.json"
    label = (args.label or "")[:120]

    if args.check:
        handle = _try_acquire_lock(lock_path)
        if handle is None:
            holder = _read_lock_holder(meta_path)
            print(json.dumps({"status": "busy", "slot": args.slot, "holder": holder, "action": "defer_or_fallback"}, ensure_ascii=False))
            return 1
        handle.close()
        print(json.dumps({"status": "free", "slot": args.slot}, ensure_ascii=False))
        return 0

    cmd = list(args.cmd)
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        print(json.dumps({"status": "error", "reason": "--run requires a command after --"}, ensure_ascii=False), file=sys.stderr)
        return 2

    deadline = time.monotonic() + (args.wait_ms / 1000.0)
    handle = _try_acquire_lock(lock_path)
    while handle is None and time.monotonic() < deadline:
        remaining = deadline - time.monotonic()
        time.sleep(min(0.05, max(0.0, remaining)))  # TRUSTED: OS file locks lack cross-platform wait-timeout API; bounded poll honors --wait-ms
        handle = _try_acquire_lock(lock_path)

    if handle is None:
        holder = _read_lock_holder(meta_path)
        print(json.dumps({"status": "busy", "slot": args.slot, "holder": holder, "action": "defer_or_fallback"}, ensure_ascii=False))
        return 1

    meta = {
        "pid": os.getpid(),
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "label": label,
        "slot": args.slot,
    }
    try:
        meta_path.write_text(json.dumps(meta, ensure_ascii=False) + "\n", encoding="utf-8")
        result = subprocess.run(cmd, shell=False, check=False)
        return result.returncode if result.returncode >= 0 else 128 - result.returncode
    finally:
        meta_path.unlink(missing_ok=True)
        handle.close()


def _truncate_utf8_line(text: str, max_chars: int = 240) -> str:
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 3] + "..."


def trim_output_text(
    raw_text: str,
    *,
    max_lines: int = 120,
    max_bytes: int = 16384,
    head: int = 30,
    tail: int = 40,
    max_errors: int = 20,
    save_dir: Path | None = None,
) -> tuple[str, bool]:
    raw_bytes = raw_text.encode("utf-8", errors="replace")
    lines = raw_text.splitlines()
    if len(lines) <= max_lines and len(raw_bytes) <= max_bytes:
        return raw_text, False

    saved_path_str = None
    if save_dir is not None:
        save_dir.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(raw_bytes).hexdigest()[:12]
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        saved_path = save_dir / f"trimmed-{stamp}-{digest}.txt"
        saved_path.write_bytes(raw_bytes)
        saved_path_str = str(saved_path)

    head_count = min(max(0, head), len(lines))
    tail_count = min(max(0, tail), max(0, len(lines) - head_count))
    middle_start = head_count
    middle_end = len(lines) - tail_count if tail_count > 0 else len(lines)

    head_lines = [_truncate_utf8_line(line) for line in lines[:head_count]]
    tail_lines = [_truncate_utf8_line(line) for line in lines[middle_end:]] if tail_count > 0 else []

    seen_errors: set[str] = set()
    error_lines: list[str] = []
    for idx in range(middle_start, middle_end):
        if len(error_lines) >= max(0, max_errors):
            break
        line = lines[idx]
        if _TRIM_ERROR_RE.search(line):
            normalized = _truncate_utf8_line(line.strip())
            if normalized in seen_errors:
                continue
            seen_errors.add(normalized)
            error_lines.append(f"L{idx + 1}: {normalized}")

    header = f"[trimmed: {len(lines)} lines, {len(raw_bytes)} bytes -> head={len(head_lines)}, errors={len(error_lines)}, tail={len(tail_lines)}]"
    if saved_path_str:
        header += f"\n[saved_full: {saved_path_str}]"

    sections = [header]
    if head_lines:
        sections.append("\n".join(head_lines))
    if error_lines:
        sections.append(f"--- middle errors ({len(error_lines)}) ---\n" + "\n".join(error_lines))
    if tail_lines:
        sections.append(f"--- tail ({len(tail_lines)}) ---\n" + "\n".join(tail_lines))
    out = "\n".join(sections)

    hard_cap = max_bytes + 512
    encoded = out.encode("utf-8", errors="replace")
    if len(encoded) > hard_cap:
        suffix = f"\n[hard_capped_at: {hard_cap} bytes]"
        budget = max(0, hard_cap - len(suffix.encode("utf-8")))
        clipped = encoded[:budget].decode("utf-8", errors="ignore")
        out = clipped + suffix
    return out, True


def trim_output_main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="0-token bounded output trimmer preserving head, middle errors, and tail.")
    parser.add_argument("--input", type=Path, help="Input file path; defaults to stdin")
    parser.add_argument("--max-lines", type=int, default=120)
    parser.add_argument("--max-bytes", type=int, default=16384)
    parser.add_argument("--head", type=int, default=30)
    parser.add_argument("--tail", type=int, default=40)
    parser.add_argument("--max-errors", type=int, default=20)
    parser.add_argument("--save-dir", type=Path, help="When trimming occurs, save full original to this directory")
    args = parser.parse_args(argv)

    if args.input is not None:
        raw_text = args.input.read_bytes().decode("utf-8", errors="replace")
    else:
        raw_text = sys.stdin.buffer.read().decode("utf-8", errors="replace")
    trimmed, _ = trim_output_text(
        raw_text,
        max_lines=args.max_lines,
        max_bytes=args.max_bytes,
        head=args.head,
        tail=args.tail,
        max_errors=args.max_errors,
        save_dir=args.save_dir,
    )
    sys.stdout.buffer.write(trimmed.encode("utf-8", errors="replace"))
    if trimmed and not trimmed.endswith("\n"):
        sys.stdout.buffer.write(b"\n")
    return 0


if __name__ == "__main__":
    command = sys.argv[1:2]
    if command == ["handoff"]:
        sys.exit(handoff_main(sys.argv[2:]))
    if command == ["cdd-check"]:
        sys.exit(cdd_check_main(sys.argv[2:]))
    if command == ["gate"]:
        sys.exit(gate_main(sys.argv[2:]))
    if command == ["doctor"]:
        sys.exit(doctor_main(sys.argv[2:]))
    if command == ["outcomes"]:
        sys.exit(outcomes_main(sys.argv[2:]))
    if command == ["classify-error"]:
        sys.exit(classify_error_main(sys.argv[2:]))
    if command == ["consolidate-precheck"]:
        sys.exit(consolidate_precheck_main(sys.argv[2:]))
    if command == ["local-llm-lock"]:
        sys.exit(local_llm_lock_main(sys.argv[2:]))
    if command == ["trim-output"]:
        sys.exit(trim_output_main(sys.argv[2:]))
    sys.exit(main(sys.argv[1:]))
