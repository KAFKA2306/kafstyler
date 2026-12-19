#!/usr/bin/env -S uv run --no-project --managed-python --python 3.12
"""Read-only Git checkout gate and authorized worker handoff."""

import argparse
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys


class GitError(ValueError):
    pass


HANDOFF_KEYS = ("intent", "decisions", "next_action", "verification")


def _nonempty_string(value, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a nonempty string")
    return value


def _require_keys(value, keys, label: str) -> None:
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    unknown = sorted(set(value) - set(keys))
    if unknown:
        raise ValueError(f"{label} has unknown key(s): {', '.join(unknown)}")
    missing = [key for key in keys if key not in value]
    if missing:
        raise ValueError(f"{label} is missing key(s): {', '.join(missing)}")


def _validate_reference(ref, repo: Path, label: str) -> None:
    _nonempty_string(ref, label)
    scheme, separator, rest = ref.partition(":")
    if not separator or not rest:
        raise ValueError(f"{label} has invalid reference: {ref}")
    if scheme == "item":
        if not re.fullmatch(r"[0-9]+", rest):
            raise ValueError(f"{label} has invalid item reference: {ref}")
    elif scheme == "event":
        if not re.fullmatch(r"e[0-9A-Za-z_-]+", rest):
            raise ValueError(f"{label} has invalid event reference: {ref}")
    elif scheme == "dispatch":
        if not re.fullmatch(r"ctx_[0-9A-Za-z_-]+", rest):
            raise ValueError(f"{label} has invalid dispatch reference: {ref}")
    elif scheme == "commit":
        if not re.fullmatch(r"[0-9a-fA-F]{4,40}", rest):
            raise ValueError(f"{label} has invalid commit reference: {ref}")
        try:
            git(repo, "rev-parse", "--verify", rest + "^{commit}")
        except GitError:
            raise ValueError(f"{label} commit does not exist: {ref}") from None
    elif scheme == "path":
        candidate = Path(rest)
        if candidate.is_absolute() or candidate.anchor or rest.startswith(("/", "\\")):
            raise ValueError(f"{label} path must be relative: {ref}")
        target = (repo / candidate).resolve()
        root = repo.resolve()
        if target != root and root not in target.parents:
            raise ValueError(f"{label} path escapes repository: {ref}")
        if not target.exists():
            raise ValueError(f"{label} path does not exist: {ref}")
    else:
        raise ValueError(f"{label} has unsupported reference scheme: {ref}")


def _contains_nul(value) -> bool:
    if isinstance(value, str):
        return "\x00" in value
    if isinstance(value, dict):
        return any(_contains_nul(key) or _contains_nul(item) for key, item in value.items())
    if isinstance(value, list):
        return any(_contains_nul(item) for item in value)
    return False


def _parse_handoff(raw: bytes, repo: Path) -> dict:
    if len(raw) > 32_000:
        raise ValueError("handoff must be at most 32,000 bytes")
    if b"\x00" in raw:
        raise ValueError("handoff must not contain NUL")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("handoff must be valid UTF-8") from None
    if not text.strip():
        raise ValueError("handoff must not be empty")
    try:
        packet = json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError(f"handoff is not valid JSON: {error.msg}") from None
    if _contains_nul(packet):
        raise ValueError("handoff must not contain NUL")
    _require_keys(packet, HANDOFF_KEYS, "handoff")
    intent = packet["intent"]
    _require_keys(intent, ("request", "source"), "intent")
    _nonempty_string(intent["request"], "intent.request")
    _validate_reference(intent["source"], repo, "intent.source")
    decisions = packet["decisions"]
    if not isinstance(decisions, list) or not decisions:
        raise ValueError("decisions must be a nonempty array")
    for index, item in enumerate(decisions):
        label = f"decisions[{index}]"
        _require_keys(item, ("decision", "rationale", "evidence"), label)
        _nonempty_string(item["decision"], f"{label}.decision")
        _nonempty_string(item["rationale"], f"{label}.rationale")
        evidence = item["evidence"]
        if not isinstance(evidence, list) or not evidence:
            raise ValueError(f"{label}.evidence must be a nonempty array")
        for position, ref in enumerate(evidence):
            _validate_reference(ref, repo, f"{label}.evidence[{position}]")
    next_action = packet["next_action"]
    _require_keys(next_action, ("action", "done_when"), "next_action")
    _nonempty_string(next_action["action"], "next_action.action")
    _nonempty_string(next_action["done_when"], "next_action.done_when")
    verification = packet["verification"]
    if not isinstance(verification, list) or not verification:
        raise ValueError("verification must be a nonempty array")
    for index, item in enumerate(verification):
        label = f"verification[{index}]"
        if not isinstance(item, dict):
            raise ValueError(f"{label} must be an object")
        result = item.get("result")
        if not isinstance(result, str) or result not in ("passed", "failed", "not_run"):
            raise ValueError(f"{label}.result must be passed, failed, or not_run")
        keys = ("command", "result", "exit_code") + (("reason",) if result == "not_run" else ())
        _require_keys(item, keys, label)
        _nonempty_string(item["command"], f"{label}.command")
        exit_code = item["exit_code"]
        if result == "passed":
            if type(exit_code) is not int or exit_code != 0:
                raise ValueError(f"{label}: passed requires integer exit_code 0")
        elif result == "failed":
            if type(exit_code) is not int or exit_code == 0:
                raise ValueError(f"{label}: failed requires a nonzero integer exit_code")
        else:
            if exit_code is not None:
                raise ValueError(f"{label}: not_run requires exit_code null")
            _nonempty_string(item["reason"], f"{label}.reason")
    return packet


def _render_handoff(packet: dict) -> str:
    intent = packet["intent"]
    lines = [
        "## 意図",
        f"要求: {intent['request']}",
        f"出所: {intent['source']}",
        "",
        "## 決定と根拠",
    ]
    for index, item in enumerate(packet["decisions"], 1):
        lines.append(f"{index}. 決定: {item['decision']}")
        lines.append(f"   理由: {item['rationale']}")
        for ref in item["evidence"]:
            lines.append(f"   根拠: {ref}")
    next_action = packet["next_action"]
    lines.extend([
        "",
        "## 次の行動",
        f"やること: {next_action['action']}",
        f"完了条件: {next_action['done_when']}",
        "",
        "## 検証結果",
    ])
    for index, item in enumerate(packet["verification"], 1):
        lines.append(f"{index}. コマンド: {item['command']}")
        if item["result"] == "not_run":
            lines.append("   結果: not_run (exit_code=null)")
            lines.append(f"   理由: {item['reason']}")
        else:
            lines.append(f"   結果: {item['result']} (exit_code={item['exit_code']})")
    return "\n".join(lines) + "\n"


def _load_handoff(source: str, repo: Path) -> str:
    try:
        if source == "-":
            data = sys.stdin.buffer.read(32_001)
        else:
            with Path(source).open("rb") as stream:
                data = stream.read(32_001)
    except OSError as error:
        raise ValueError(f"cannot read handoff: {error}") from None
    if len(data) > 32_000:
        raise ValueError("handoff must be at most 32,000 bytes")
    rendered = _render_handoff(_parse_handoff(data, repo))
    if len(rendered.encode("utf-8")) > 32_000:
        raise ValueError("rendered handoff must be at most 32,000 bytes")
    return rendered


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
    parser.add_argument("--handoff", help="Handoff packet JSON file; use - to read stdin")
    _add_preconditions(parser)
    args = parser.parse_args(argv)
    try:
        if args.handoff is not None:
            _load_handoff(args.handoff, args.repo.resolve())
        _run_checks(args)
        _run_verifications(args.verify, str(args.repo.resolve()))
        return 0
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"gate: {error}".replace("\r", " ").replace("\n", " "), file=sys.stderr)
        return 2


RUNNERS = ("agy", "codex", "claude")


def run(args: argparse.Namespace) -> int:
    handoff = getattr(args, "handoff", None)
    if args.task is not None and handoff is not None:
        raise ValueError("specify exactly one of --task or --handoff")
    if args.task is None and handoff is None:
        raise ValueError("one of --task or --handoff is required")
    repo = args.repo.resolve()
    args.repo = repo
    if handoff is not None:
        task = _load_handoff(handoff, repo)
    elif args.task == "-":
        task = sys.stdin.read(32_001)
    else:
        with Path(args.task).open(encoding="utf-8", newline="") as source:
            task = source.read(32_001)
    if handoff is None and (not task.strip() or len(task.encode()) > 32_000 or "\x00" in task):
        raise ValueError("work item must be nonempty UTF-8, at most 32,000 bytes, without NUL")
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
    parser.add_argument("--task", help="Approved work item; use - to read stdin")
    parser.add_argument("--handoff", help="Handoff packet JSON file; use - to read stdin")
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
        print(f"handoff: {error}".replace("\r", " ").replace("\n", " "), file=sys.stderr)
        return 2


if __name__ == "__main__":
    command = sys.argv[1:2]
    if command == ["handoff"]:
        sys.exit(handoff_main(sys.argv[2:]))
    if command == ["gate"]:
        sys.exit(gate_main(sys.argv[2:]))
    sys.exit(main(sys.argv[1:]))
