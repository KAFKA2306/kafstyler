"""Pass one approved work item to an available non-interactive coding CLI."""
from __future__ import annotations

import argparse
import fcntl
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys

RUNNERS = ("agy", "codex", "claude")


def run(args: argparse.Namespace) -> int:
    task = sys.stdin.read() if args.task == "-" else Path(args.task).read_bytes().decode("utf-8")
    if not task.strip() or len(task.encode()) > 32_000 or "\x00" in task:
        raise ValueError("work item must be nonempty UTF-8, at most 32,000 bytes, without NUL")

    for runner in args.runner:
        binary = shutil.which(runner)
        if binary:
            break
    else:
        raise ValueError("none of the configured runners is installed")

    repo = args.repo.resolve()
    common_dir = subprocess.check_output(
        ["git", "-C", str(repo), "rev-parse", "--path-format=absolute", "--git-common-dir"],
        text=True,
    ).strip()
    # The operating system releases this lock when the owning process ends.
    with (Path(common_dir) / "kafstyler-handoff.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("this checkout already has a handoff in progress") from None

        gate = subprocess.run(
            [sys.executable, str(Path(__file__).with_name("orca-preflight.py")), "--repo", str(repo)],
            check=False, text=True, capture_output=True,
        )
        state = json.loads(gate.stdout)
        if gate.returncode:
            raise ValueError("; ".join(state["reasons"]))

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
            return worker.returncode if worker.returncode >= 0 else 128 - worker.returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--task", required=True, help="Approved work item; use - to read stdin")
    parser.add_argument("--runner", choices=RUNNERS, action="append", required=True, help="Allowed runners, in order")
    parser.add_argument("--timeout", type=int, default=900, help="Per-run time limit in seconds")
    args = parser.parse_args()
    if not 1 <= args.timeout <= 3600:
        parser.error("--timeout must be between 1 and 3600 seconds")
    try:
        return run(args)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"handoff: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
