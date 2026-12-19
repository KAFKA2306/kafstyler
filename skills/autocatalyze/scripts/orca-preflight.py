#!/usr/bin/env -S uv run --no-project --managed-python --python 3.12
"""Read-only Git checkout gate and authorized worker handoff."""

import argparse
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys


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


if __name__ == "__main__":
    command = sys.argv[1:2]
    if command == ["handoff"]:
        sys.exit(handoff_main(sys.argv[2:]))
    if command == ["gate"]:
        sys.exit(gate_main(sys.argv[2:]))
    sys.exit(main(sys.argv[1:]))
