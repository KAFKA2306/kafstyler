#!/usr/bin/env -S uv run --no-project --managed-python --python 3.12
"""Read-only Git checkout gate and authorized worker handoff."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys


class GitError(ValueError):
    pass


def git(root: Path, *args: str, timeout: int | None = None) -> str:
    env = os.environ.copy()
    env["GIT_OPTIONAL_LOCKS"] = "0"
    env["GIT_TERMINAL_PROMPT"] = "0"
    result = subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        check=False,
        timeout=timeout,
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
    return {
        "status": "ready" if not problems else "blocked",
        "checkout": str(checkout),
        "branch": branch,
        "head": head,
        "worktree_count": len(worktrees),
        "local_branches": branches,
        "clean": not bool(dirty),
        "stash_empty": not bool(stashes),
        "reasons": problems,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="Target Git checkout")
    args = parser.parse_args(argv)
    try:
        result = inspect(args.repo.resolve())
    except (GitError, OSError) as exc:
        print(json.dumps({"status": "error", "reasons": [str(exc)]}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] == "ready" else 2


RUNNERS = ("agy", "codex", "claude")


def run(args: argparse.Namespace) -> int:
    import fcntl
    import shutil
    import signal

    if args.task == "-":
        task = sys.stdin.read(32_001)
    else:
        with Path(args.task).open(encoding="utf-8", newline="") as source:
            task = source.read(32_001)
    if not task.strip() or len(task.encode()) > 32_000 or "\x00" in task:
        raise ValueError("work item must be nonempty UTF-8, at most 32,000 bytes, without NUL")

    for runner in args.runner:
        binary = shutil.which(runner)
        if binary:
            break
    else:
        raise ValueError("none of the configured runners is installed")

    repo = args.repo.resolve()
    common_dir = git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
    # The operating system releases this lock when the owning process ends.
    with (Path(common_dir) / "kafstyler-handoff.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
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
            command = [binary, "--prompt=" + task]
            stdin = None
        elif runner == "codex":
            command = [binary, "exec", "--sandbox", "workspace-write", "-"]
            stdin = task
        else:
            command = [binary, "-p"]
            stdin = task

        command[0] = str(Path(command[0]).resolve())
        print(f"handoff: {runner}", file=sys.stderr, flush=True)
        with subprocess.Popen(
            command, cwd=state["checkout"], stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
            text=True, start_new_session=True,
        ) as worker:
            try:
                worker.communicate(stdin, timeout=args.timeout)
            except (subprocess.TimeoutExpired, KeyboardInterrupt):
                os.killpg(worker.pid, signal.SIGTERM)
                try:
                    worker.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(worker.pid, signal.SIGKILL)
                    worker.wait()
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
        return 0


def handoff_main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Pass one approved work item to an available non-interactive coding CLI.")
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--task", required=True, help="Approved work item; use - to read stdin")
    parser.add_argument("--runner", choices=RUNNERS, action="append", required=True, help="Allowed runners, in order")
    parser.add_argument("--timeout", type=int, default=900, help="Per-run time limit in seconds")
    parser.add_argument("--local-only", action="store_true", help="Only for work explicitly authorized to remain local")
    args = parser.parse_args(argv)
    if not 1 <= args.timeout <= 3600:
        parser.error("--timeout must be between 1 and 3600 seconds")
    try:
        return run(args)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"handoff: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(handoff_main(sys.argv[2:]) if sys.argv[1:2] == ["handoff"] else main())
