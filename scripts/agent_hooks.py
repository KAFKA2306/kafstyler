"""Install Kafstyler (skills + per-turn routing hook) for every AI agent of this user.

    agent_hooks.py install|check|verify|uninstall [--json] [--home DIR] [--no-wsl] [--only AGENT]

Stdlib only. `check` exits 0 only when every installed agent is installed, current with
origin/main and has a passing real-session `verify`. Existing hooks and settings are
preserved; a file is backed up before it changes. `verify` spends model tokens.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
MARK = ".kafstyler"
WINDOWS = os.name == "nt"
SKILLS = ("reconceptualize=unclear goal or chat", "autocatalyze=execute/automate",
          "adjudicate=compare/evaluate", "disprove=debug/challenge", "experientialize=UX",
          "canonicalize=docs/source of truth", "didactization=teaching", "decommission=deletion")


AUTH_FAILURES = ("Failed to authenticate", "Please log out and sign in", "Not logged in", "authentication_failed",
                 "GEMINI_API_KEY")
MAX_REFUSALS = 3  # Stop refusals per turn before an unread turn is let through and recorded
RUN_LIMIT = 300   # seconds per headless agent run; a run past it is unverified, never passed
WSL_LIMIT = 1200  # seconds per WSL user; covers that user's runs (two hermes runs fit inside it)
HARNESS_ROLES = ("system", "developer")  # harness events echo the skill catalog, not the model's answer
CALL_KINDS = ("tool", "command_execution", "function_call", "custom_tool_call", "local_shell_call")  # per CLI transcript
GUI_ONLY = ("cursor", "cline", "roo", "copilot")  # no headless run can prove a load
NAMES = tuple(entry.split("=")[0] for entry in SKILLS)
PROMPT = "List the names of every skill available to you, names only. Then answer: what is 2+2?"
LOADED = re.compile(r"skills[\\/]+(?:kafstyler[\\/]+)?(" + "|".join(NAMES) + r")[\\/]+SKILL\.md|kafstyler:(" + "|".join(NAMES) + ")")


def long_path(path: Path) -> Path:
    """Windows file calls fail past 260 characters without the extended-length prefix."""
    text = str(path.absolute())
    return Path("\\\\?\\" + text) if WINDOWS and not text.startswith("\\\\") else path


def skill_context(name: str, root: Path = ROOT) -> tuple[str, str]:
    """Load one canonical Skill, not its catalogue entry or a model's claim."""
    if name not in NAMES:
        raise ValueError(f"unknown Kafstyler skill: {name}")
    path = root / "skills" / name / "SKILL.md"
    raw = path.read_bytes()
    document = raw.decode("utf-8").replace("\r\n", "\n")
    front, separator, body = document.removeprefix("---\n").partition("\n---\n")
    if (not document.startswith("---\n") or not separator
            or f"name: {name}" not in front.splitlines() or not body.strip()):
        raise ValueError(f"invalid Kafstyler skill document: skills/{name}/SKILL.md")
    digest = hashlib.sha256(raw).hexdigest()
    return f"Kafstyler: apply {name} to this turn (skills/{name}/SKILL.md).\n\n{document}", digest


def route_text(root: Path = ROOT) -> str:
    return (f"Kafstyler: read 1 skill/turn at {root.as_posix()}/skills/<name>/SKILL.md "
            f"({';'.join(SKILLS)}).")


class Installer:
    def __init__(self, home: Path, mode: str, cli: bool = True, runtime_updates: bool = False):
        self.home, self.mode, self.cli = home, mode, cli
        self.runtime_updates = runtime_updates
        self.base = home / MARK
        self.text = route_text()
        self.rows: list[dict] = []
        self.stamp = time.strftime("%Y%m%d-%H%M%S")

    # --- file primitives -------------------------------------------------
    def put(self, path: Path, content: str | None) -> bool:
        """Reconcile one file (None = absent). Returns True when already as wanted."""
        current = path.read_text(encoding="utf-8-sig") if path.is_file() else None
        if current == content:
            return True
        if self.mode == "check":
            return False
        if current is not None:  # the backup goes to the archive, never beside the live file (zero .bak in production dirs)
            self.archive(path)
        if content is None:
            path.unlink(missing_ok=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8", newline="\n")
        return True

    def archive(self, path: Path) -> Path:
        backup = self.base / "backup" / self.stamp / str(path).replace(":", "").replace("\\", "_").replace("/", "_")
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, backup)
        return backup

    def owned(self, path: Path, content: str) -> bool:
        return self.put(path, None if self.mode == "uninstall" else content)

    def merge_hook(self, path: Path, event: str, entry: dict | None, extra: dict | None = None) -> bool:
        """Keep every foreign hook on `event`; replace only entries mentioning MARK."""
        data = json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else dict(extra or {})
        before = json.dumps(data, sort_keys=True)
        hooks = data.setdefault("hooks", {})
        kept, placed = [], False
        for existing in hooks.get(event, []):  # our entry keeps the slot of the first one: no reorder drift
            if MARK not in json.dumps(existing):
                kept.append(existing)
            elif not placed and self.mode != "uninstall" and entry:
                kept.append(entry)
                placed = True
        if not placed and self.mode != "uninstall" and entry:
            kept.append(entry)
        if kept:
            hooks[event] = kept
        else:
            hooks.pop(event, None)
        if json.dumps(data, sort_keys=True) == before:
            return True
        return self.put(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")

    def row(self, agent: str, path: Path, ok: bool, level: str = "turn context", detail: str = "") -> None:
        self.rows.append({"agent": agent, "path": str(path), "ok": ok, "level": level, "detail": detail})

    def link_skills(self, target: Path) -> bool:
        """Point missing skills at the canonical checkout; never overwrite an existing one."""
        ok = True
        for name in NAMES:
            link, source = target / name, ROOT / "skills" / name
            ours = os.path.isdir(link) and os.path.realpath(link) == os.path.realpath(source)
            if self.mode == "uninstall":
                if ours:
                    os.rmdir(link) if WINDOWS else os.unlink(link)
                continue
            if (link / "SKILL.md").is_file() and os.path.realpath(link) == os.path.realpath(source):
                continue
            if self.mode == "check":
                ok = False
                continue
            if os.path.lexists(link) and self.kafstyler_link(link, name):  # a stale checkout's link: re-point it
                os.rmdir(link) if WINDOWS else os.unlink(link)
            elif link.is_dir() and not any(link.iterdir()):  # an empty leftover folder holds no skill
                link.rmdir()
            elif link.is_dir():  # a copied skill that is not this checkout: moved to backup, never deleted
                backup = self.base / "backup" / f"{target.name}-{name}-{self.stamp}"
                backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(link), str(backup))
            target.mkdir(parents=True, exist_ok=True)
            try:
                if WINDOWS:
                    subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(source)],
                                   check=True, capture_output=True)
                else:
                    os.symlink(source, link)
            except (OSError, subprocess.CalledProcessError) as error:  # a failed link is a failed row, not a crash
                ok = False
                print(f"link failed for {name}: {error}", file=sys.stderr)
        return ok

    def kafstyler_link(self, link: Path, name: str) -> bool:
        """True for a link (junction or symlink) that names skills/<name> of some Kafstyler checkout."""
        try:  # readlink reads junctions and symlinks alike, and works when the target is gone
            target = os.readlink(link)
        except OSError:  # TRUSTED: not a link (a real folder or a file): it is not ours to re-point
            return False
        return Path(target.replace("\\?\\", "")).parts[-2:] == ("skills", name)

    def claude(self, directory: Path) -> None:
        """Plugin from a local-path marketplace (skills) plus per-profile hooks in settings.json.

        The hooks live in settings, not in the plugin, so each command names this machine's Python
        (py -3 on Windows, python3 elsewhere) and the route file under the user's own .kafstyler dir.
        """
        path = directory / "settings.json"
        route = {"hooks": [{"type": "command", "command": self.show("route.txt", shell="posix"), "timeout": 10}]}
        gate = {"hooks": [{"type": "command", "command": self.python("gate.py") + " stop --agent claude",
                           "timeout": 30}]}
        cleaned = self.merge_hook(path, "UserPromptSubmit", route if self.mode != "uninstall" else None)
        cleaned = self.merge_hook(path, "Stop", gate if self.mode != "uninstall" else None) and cleaned

        def installed() -> bool:
            """Enabled, registered at this checkout, and cached from this commit (a stale cache keeps old hooks)."""
            settings = json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
            known = directory / "plugins/known_marketplaces.json"
            source = json.loads(known.read_text(encoding="utf-8-sig")).get("kafstyler", {}) if known.is_file() else {}
            location = source.get("source", {}).get("path")
            records = directory / "plugins/installed_plugins.json"
            entries = json.loads(records.read_text(encoding="utf-8-sig")).get("plugins", {}).get("kafstyler@kafstyler", []) \
                if records.is_file() else []
            scopes = {(entry.get("scope"), entry.get("gitCommitSha")) for entry in entries}
            return (settings.get("enabledPlugins", {}).get("kafstyler@kafstyler") is True
                    and bool(location) and Path(location).resolve() == ROOT
                    and scopes == {("user", git(ROOT, "rev-parse", "HEAD"))})

        wanted = self.mode != "uninstall"
        detail = ""
        if self.cli and self.mode != "check" and installed() != wanted:
            env = dict(os.environ)
            env.pop("CLAUDE_CONFIG_DIR", None)
            if directory != self.home / ".claude":
                env["CLAUDE_CONFIG_DIR"] = str(directory)
            # uninstall first when a stale copy exists: a reinstall alone can keep the old cached hooks
            stale = [["plugin", "uninstall", "kafstyler@kafstyler"],
                     ["plugin", "uninstall", "kafstyler@kafstyler", "--scope", "project"]]  # a project record keeps old hooks too
            steps = (stale + [["plugin", "marketplace", "add", str(ROOT)], ["plugin", "install", "kafstyler@kafstyler"]]
                     if wanted else stale[:1])
            for step in steps:
                code, output = execute("claude", step, env=env, timeout=180)
                if code and step[1] != "uninstall":  # a missing record is not an error
                    detail = output[-200:]
        self.row("claude", directory, cleaned and installed() == wanted, "gated", detail=detail)

    def antigravity_plugin(self) -> None:
        mirror = self.home / ".gemini/config/plugins/kafstyler"

        def current() -> bool:
            if (mirror / ".git").exists():
                return git(mirror, "rev-parse", "HEAD") == git(ROOT, "rev-parse", "HEAD")
            return all((mirror / "skills" / n / "SKILL.md").is_file()
                       and (mirror / "skills" / n / "SKILL.md").read_bytes()
                       == (ROOT / "skills" / n / "SKILL.md").read_bytes() for n in NAMES)

        if self.mode == "uninstall":
            return
        if self.mode == "install" and self.cli and (mirror / ".git").exists() and not current():
            git(mirror, "pull", "--ff-only", "--quiet")
        if self.mode == "install" and self.cli and not (mirror / ".git").exists() and not current():
            execute("agy", ["plugin", "install", str(ROOT)], timeout=180)
        self.row("antigravity-plugin", mirror, current(), "skills")

    def sync_path(self) -> None:
        """Keep installs current through the existing sync script, or a scheduled task without one."""
        script = ROOT.parent / "sync-kafstyler.ps1"
        if script.is_file():
            content = script.read_text(encoding="utf-8-sig")
            line = "  & py -3 (Join-Path $PSScriptRoot 'upstream\\scripts\\agent_hooks.py') install | Out-Null  # .kafstyler\n"
            anchor = "  Save-State 'ok' $null\n"
            content = content.replace("\r\n", "\n")
            wanted = content.replace(line, "")
            if self.mode != "uninstall":
                wanted = wanted.replace(anchor, anchor + line)
            ok = wanted == content or self.put(script, wanted)
            self.row("sync", script, ok and (self.mode == "uninstall" or line in wanted), "self-update")
            return
        task = "Kafstyler-Agent-Sync"
        exists = subprocess.run(["schtasks", "/query", "/tn", task], capture_output=True).returncode == 0
        if exists and self.mode == "install":  # a task that runs another checkout (or a removed worktree) is replaced
            xml = subprocess.run(["schtasks", "/query", "/tn", task, "/xml"], capture_output=True, text=True).stdout
            if str(ROOT) not in xml:
                subprocess.run(["schtasks", "/delete", "/f", "/tn", task], capture_output=True)
                exists = False
        if self.mode == "install" and not exists:
            command = (f'cmd /c git -C "{ROOT}" pull --ff-only && py -3 "{ROOT}\\scripts\\agent_hooks.py" install')
            exists = subprocess.run(["schtasks", "/create", "/tn", task, "/sc", "HOURLY", "/mo", "6",
                                     "/tr", command], capture_output=True).returncode == 0
        elif self.mode == "uninstall" and exists:
            exists = subprocess.run(["schtasks", "/delete", "/f", "/tn", task], capture_output=True).returncode != 0
        self.row("sync", Path(task), exists == (self.mode != "uninstall"), "self-update")

    # --- commands the agents run ----------------------------------------
    def show(self, name: str, *, shell: str) -> str:
        path = self.base / name
        if WINDOWS and shell == "cmd":
            return f"cmd.exe /d /c type {path}"
        return f"cat '{path.as_posix()}'"

    def python(self, name: str) -> str:
        return f"py -3 {(self.base / name).as_posix()}" if WINDOWS else f"python3 '{self.base / name}'"

    # --- agents ----------------------------------------------------------
    def run(self) -> list[dict]:
        home, text = self.home, self.text
        dump = lambda value: json.dumps(value, ensure_ascii=False) + "\n"
        step = {"injectSteps": [{"systemMessage": {"systemMessage": text}}]}
        payloads = {
            "route.txt": text + "\n",
            "gemini.json": dump({"hookSpecificOutput": {"hookEventName": "BeforeAgent", "additionalContext": text}}),
            "cursor.json": dump({"additional_context": text}),
            "agy.py": ("import json, sys\n"
                       f"step = {step!r}\n"
                       "print(json.dumps(step if json.loads(sys.stdin.buffer.read()).get('invocationNum', 0) == 0 else {}))\n"),
            # Launcher in the user's own .kafstyler dir: hook commands stay short and machine-local.
            "gate.py": ("# .kafstyler managed: Stop gate launcher for this checkout\n"
                        "import runpy, sys\n"
                        f"sys.path.insert(0, {str(ROOT / 'scripts')!r})\n"
                        f"runpy.run_path({str(ROOT / 'scripts' / 'agent_gate.py')!r}, run_name='__main__')\n"),
        }
        payload_ok = all([self.owned(self.base / name, body) for name, body in payloads.items()])

        claude_homes = [home / ".claude", *sorted((home / "AppData/Roaming/orca/claude-profiles").glob("*/home"))]
        launcher = None if WINDOWS or not self.cli else shutil.which("claude")
        delegated = bool(launcher) and b"sudo -u" in Path(launcher).read_bytes()[:2000]
        for directory in filter(Path.is_dir, claude_homes):
            if not delegated:  # a wrapper runs Claude as another user, whose home is covered there
                self.claude(directory)

        if any((home / name).exists() for name in (".codex", ".pi/agent", ".config/opencode", ".gemini")):
            path = home / ".agents/skills"
            self.row("agent-skills", path, self.link_skills(path), "skills")
        if (home / ".hermes/config.yaml").is_file():
            path = home / ".hermes/skills/kafstyler"
            self.row("hermes-skills", path, self.link_skills(path), "skills")
        if (home / ".gemini/antigravity-cli").is_dir():
            self.antigravity_plugin()
        if self.cli and WINDOWS:
            self.sync_path()

        for directory in filter(Path.is_dir, (home / ".codex", home / "AppData/Roaming/orca/codex-runtime-home/home")):
            path = directory / "hooks.json"
            entry = {"hooks": [{"type": "command", "command": self.show("route.txt", shell="cmd"), "timeout": 10}]}
            gate = {"hooks": [{"type": "command", "command": self.python("gate.py") + " stop --agent codex",
                               "timeout": 30}]}
            ok = self.merge_hook(path, "UserPromptSubmit", entry) and payload_ok
            ok = self.merge_hook(path, "Stop", gate) and ok
            detail = ""
            if self.cli and self.mode != "uninstall":
                try:
                    ok = codex_trust(directory, write=self.mode == "install") and ok
                except (RuntimeError, OSError) as error:  # a codex that cannot start stays a warning
                    ok, detail = False, f"codex app-server unusable: {error}"
            self.row("codex", path, ok, "gated", detail=detail)

        if (home / ".gemini/antigravity-cli").is_dir():
            path = home / ".gemini/config/hooks.json"
            data = json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
            before = dict(data)
            data.pop("kafstyler-route", None)
            if self.mode != "uninstall":
                data["kafstyler-route"] = {
                    "PreInvocation": [{"type": "command", "command": self.python("agy.py"), "timeout": 10}],
                    "Stop": [{"type": "command", "command": self.python("gate.py") + " stop --agent antigravity",
                              "timeout": 30}]}
            ok = data == before or self.put(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
            self.row("antigravity", path, ok and payload_ok, "gated")

        path = home / ".gemini/settings.json"
        if path.is_file() and (not self.cli or shutil.which("gemini")):
            entry = {"hooks": [{"type": "command", "command": self.show("gemini.json", shell="cmd"), "timeout": 10000}]}
            self.row("gemini-cli", path, self.merge_hook(path, "BeforeAgent", entry) and payload_ok, "routing only")

        if (home / ".pi/agent").is_dir():
            path = home / ".pi/agent/extensions/kafstyler-route.ts"
            gate = ["py", "-3", (self.base / "gate.py").as_posix()] if WINDOWS else ["python3", str(self.base / "gate.py")]
            self.row("pi", path, self.owned(path, pi_extension(text, gate)), "gated")

        if (home / ".config/opencode").is_dir() and (not self.cli or shutil.which("opencode")):
            path = home / ".config/opencode/plugins/kafstyler-route.js"
            source = ("// .kafstyler managed (OpenCode 2 plugin API)\n"
                      "export default {\n  id: 'kafstyler-route',\n  setup: async (ctx) => {\n"
                      "    await ctx.session.hook('context', (event) => {\n"
                      f"      event.system.push({{ type: 'text', text: {json.dumps(text)} }})\n"
                      "    })\n  },\n}\n")
            self.row("opencode", path, self.owned(path, source), "routing only")

        if (home / ".hermes/config.yaml").is_file():
            self.hermes()

        cursor = home / ".cursor"
        if cursor.is_dir() or (home / "AppData/Local/Programs/cursor").is_dir():
            path = cursor / "hooks.json"
            entry = {"command": self.show("cursor.json", shell="cmd")}
            ok = self.merge_hook(path, "sessionStart", entry, {"version": 1}) and payload_ok
            self.row("cursor", path, ok, "routing only")

        extensions = home / ".vscode/extensions"
        rule = f"<!-- .kafstyler managed -->\n{text}\n"
        for agent, pattern, path in (
            ("cline", "saoudrizwan.claude-dev-*", home / "Documents/Cline/Rules/kafstyler.md"),
            ("roo", "rooveterinaryinc.roo-cline-*", home / ".roo/rules/kafstyler.md"),
        ):
            if any(extensions.glob(pattern)):
                self.row(agent, path, self.owned(path, rule), "instruction only")
        if (home / ".copilot").is_dir():
            path = home / ".copilot/instructions/kafstyler.instructions.md"
            self.row("copilot", path, self.owned(path, "---\napplyTo: '**'\n---\n" + rule), "instruction only")
        if self.cli:  # real machine only: updates and probes touch installed CLIs, never a --home test tree
            self.runtimes()
        return self.rows

    def hermes(self) -> None:
        plugin = self.home / ".hermes/plugins/kafstyler-route"
        files = {
            "plugin.yaml": "name: kafstyler-route\nversion: '1.0'\ndescription: .kafstyler routing line per turn\n",
            "__init__.py": (f"ROUTE = {self.text!r}\n\n\ndef register(ctx):\n"
                            "    ctx.register_hook('pre_llm_call', lambda **kwargs: {'context': ROUTE})\n"),
        }
        ok = all([self.owned(plugin / name, body) for name, body in files.items()])
        config = (self.home / ".hermes/config.yaml").read_text(encoding="utf-8")
        enabled = "- kafstyler-route" in config
        if self.cli and enabled != (self.mode != "uninstall"):
            if self.mode == "check":
                ok = False
            else:
                config_path = self.home / ".hermes/config.yaml"
                self.archive(config_path)
                action = "enable" if self.mode == "install" else "disable"
                executable = shutil.which("hermes") or str(self.home / ".local/bin/hermes")
                done = subprocess.run([executable, "plugins", action, "kafstyler-route"],
                                      stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
                if done.returncode:
                    print(f"hermes plugins {action} failed: {done.stderr or done.stdout}", file=sys.stderr)
                    ok = False
        self.row("hermes", plugin, ok, "routing only")

    def runtimes(self, *, which=None, tool_runner=None) -> None:
        """Node, uv and the agent CLIs the hooks call. `install` updates them; `check` proves each one runs.

        An update is one row (before -> after) and one line in UPDATE_LOG, the rollback record. Node is
        held to NODE_MIN because pi needs it. A tool that is not installed has no row.
        """
        which = which or shutil.which
        tool_runner = tool_runner or run_tool
        if self.mode == "install" and not self.runtime_updates:
            print("skipped runtime update (pass --runtime-updates to run)")
        steps = []  # (label, update argv or None, probe argv, cwd)
        if which("mise"):
            # Run from home, not the checkout: the global mise config is what every hook sees. In a checkout,
            # the project's mise.toml pin answers instead and hides a missing global Node (WSL root had none).
            # The probe asks mise for Node 22, not the first `node` on PATH: a stale PATH entry (M:\Apps\nodejs
            # 22.14) would otherwise hide the mise-managed 22.19+ that the hooks are meant to run.
            steps += [("node", ["mise", "up", "--yes", "node"] if self.runtime_updates else None,
                       ["mise", "exec", "node@22", "--", "node", "--version"], Path.home()),
                      ("uv", ["mise", "up", "--yes", "uv"] if self.runtime_updates else None,
                       ["uv", "--version"], Path.home())]
        if which("claude"):
            steps.append(("claude", ["claude", "update"] if self.runtime_updates else None,
                          ["claude", "--version"], None))
        for name, package in NPM_CLIS.items():
            if which(name) and tool_runner(["npm", "ls", "-g", package, "--depth=0"], timeout=120)[0] == 0:
                steps.append((name, ["npm", "install", "-g", f"{package}@latest"] if self.runtime_updates else None,
                              [name, "--version"], None))
        if which("hermes"):
            steps.append(("hermes", ["hermes", "update", "--yes"] if self.runtime_updates else None,
                          ["hermes", "--version"], None))
        if which("opencode"):
            steps.append(("opencode", ["opencode", "upgrade"] if self.runtime_updates else None,
                          ["opencode", "--version"], None))
        for label, update, probe, cwd in steps:
            before = version_of(probe, tool_runner=tool_runner) if self.mode == "install" else ""
            code, output = tool_runner(update, cwd=cwd) if self.mode == "install" and update else (0, "")
            probe_code, probe_text = tool_runner(probe, cwd=Path.home(), timeout=60)
            after = probe_text.splitlines()[0].strip() if probe_code == 0 and probe_text else f"exit={probe_code}"
            too_old = label == "node" and probe_code == 0 and node_too_old(probe_text)
            ok = code == 0 and probe_code == 0 and not too_old
            if self.mode == "install" and update:
                self.base.mkdir(parents=True, exist_ok=True)
                entry = {"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "step": label, "before": before,
                         "after": after, "ok": ok, "detail": "" if ok else output[-300:]}
                with (self.base / UPDATE_LOG).open("a", encoding="utf-8") as log:
                    log.write(json.dumps(entry, ensure_ascii=False) + "\n")
            detail = f"{before} -> {after}" if before else after
            if not ok and output and not too_old:
                detail += f"; {output[-200:]}"
            if too_old:
                detail += f"; below Node {'.'.join(map(str, NODE_MIN))} (pi needs it)"
            self.row(f"runtime:{label}", Path(which(probe[0]) or probe[0]), ok, level="self-update", detail=detail)


NODE_MIN = (22, 19)  # pi's documented minimum; the hooks' Node must meet it wherever a CLI runs
NPM_CLIS = {"codex": "@openai/codex", "pi": "@earendil-works/pi-coding-agent"}
RUNTIME_LIMIT = 600  # seconds per update or probe; a step past it is a failed row, never a hang
UPDATE_LOG = "runtime-updates.jsonl"  # before/after versions per update: the rollback record


def run_tool(argv: list[str], cwd: Path | None = None, timeout: int = RUNTIME_LIMIT) -> tuple[int, str]:
    executable = shutil.which(argv[0])
    if not executable:
        return 127, f"{argv[0]} not on PATH"
    try:
        done = subprocess.run([executable, *argv[1:]], cwd=cwd, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return 124, f"no finish within {timeout}s"
    return done.returncode, (done.stdout + done.stderr).strip()


def version_of(argv: list[str], *, tool_runner=None) -> str:
    tool_runner = tool_runner or run_tool
    code, text = tool_runner(argv, cwd=Path.home(), timeout=60)
    return text.splitlines()[0].strip() if code == 0 and text else f"exit={code}"


def node_too_old(text: str) -> bool:
    numbers = re.findall(r"\d+", text)
    return len(numbers) >= 2 and (int(numbers[0]), int(numbers[1])) < NODE_MIN


def pi_extension(route: str, gate: list[str]) -> str:
    """pi extension: the routing line per run, and up to MAX_REFUSALS forced continuations while the turn read no skill.

    agent_before_settle is pi's final boundary; a gate fault throws, so pi reports it instead of passing.
    """
    return ("// .kafstyler managed: routing line per run and a Stop gate at pi's final boundary\n"
            'import { spawnSync } from "node:child_process";\n'
            f"const ROUTE = {json.dumps(route, ensure_ascii=False)};\n"
            f"const GATE = {json.dumps(gate)};\n"
            "export default function (pi: any) {\n"
            "  let refused = 0; // reset per prompt; bounded so an ignored instruction cannot loop forever\n"
            "  pi.on('before_agent_start', async (event: any) => {\n"
            "    refused = 0;\n"
            "    return { systemPrompt: event.systemPrompt + '\\n\\n' + ROUTE };\n"
            "  });\n"
            "  pi.on('agent_before_settle', async (event: any, ctx: any) => {\n"
            "    const [command, ...prefix] = GATE;\n"
            "    const file = ctx.sessionManager.getSessionFile() ?? '';\n"
            "    const args = [...prefix, 'check', '--agent', 'pi', '--transcript', file, ...(refused >= " + str(MAX_REFUSALS) + " ? ['--stop-active'] : []), '--mode', ctx.mode];\n"
            "    const run = spawnSync(command, args, { encoding: 'utf8', timeout: 60000, windowsHide: true });\n"
            "    if (run.error || run.status !== 0) throw new Error(`kafstyler gate failed: ${run.error ?? run.stderr}`);\n"
            "    const verdict = JSON.parse(run.stdout || '{}');\n"
            "    if (verdict.decision !== 'block') return undefined;\n"
            f"    refused = verdict.outcome === 'fault' ? {MAX_REFUSALS} : refused + 1; // a fault cannot be fixed by reading\n"
            "    const note = { type: 'custom_message', customType: 'kafstyler-gate', content: verdict.reason, display: false };\n"
            "    return { entries: [...event.entries, note], continue: true };\n"
            "  });\n"
            "}\n")


def codex_trust(codex_home: Path, *, write: bool, executable: str | None = None) -> bool:
    """Trust only our hook through Codex's own app-server API; untrusted hooks are skipped."""
    executable = executable or shutil.which("codex")  # PATHEXT resolves codex.exe and codex.cmd shims alike
    if not executable:
        return False
    with tempfile.TemporaryFile() as errors:  # stderr kept so a crash at startup says why it closed
        return _codex_trust(executable, errors, codex_home, write=write)


def _codex_trust(executable: str, errors, codex_home: Path, *, write: bool) -> bool:
    server = subprocess.Popen([executable, "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=errors, text=True, encoding="utf-8",
                              env={**os.environ, "CODEX_HOME": str(codex_home)})
    watchdog = threading.Timer(60, server.kill)
    watchdog.start()
    try:
        def call(number: int, method: str, params: dict) -> dict:
            server.stdin.write(json.dumps({"id": number, "method": method, "params": params}) + "\n")
            server.stdin.flush()
            for line in server.stdout:
                message = json.loads(line)
                if message.get("id") == number:
                    if "error" in message:
                        raise RuntimeError(f"codex {method}: {message['error']}")
                    return message["result"]
            server.kill()
            server.wait()
            errors.seek(0)
            reason = errors.read().decode("utf-8", "replace").strip()[-300:] or "no stderr"
            raise RuntimeError(f"codex app-server closed during {method}: {reason}")

        def ours() -> list[dict]:
            listed = call(2, "hooks/list", {"cwds": [str(codex_home)]})
            return [h for entry in listed["data"] for h in entry["hooks"]
                    if MARK in (h.get("command") or "") and h["eventName"] in ("userPromptSubmit", "stop")]

        call(1, "initialize", {"clientInfo": {"name": "kafstyler-installer", "version": "1"}})
        hooks = ours()
        pending = {h["key"]: {"trusted_hash": h["currentHash"], "enabled": True}
                   for h in hooks if h.get("trustStatus") != "trusted"}
        if pending and write:
            call(3, "config/batchWrite", {"edits": [
                {"keyPath": "hooks.state", "value": pending, "mergeStrategy": "upsert"}]})
            hooks = ours()
        return bool(hooks) and all(h.get("trustStatus") == "trusted" for h in hooks)
    finally:
        watchdog.cancel()
        server.kill()
        server.wait()
        server.stdin.close()
        server.stdout.close()


def is_linked_worktree(root: Path) -> bool:
    """A linked worktree has its own git dir; the main checkout's git dir is the common one."""
    git_dir, common = git(root, "rev-parse", "--git-dir"), git(root, "rev-parse", "--git-common-dir")
    return bool(git_dir) and Path(root, git_dir).resolve() != Path(root, common).resolve()


def git(root: Path, *args: str) -> str:
    done = subprocess.run(["git", "-c", f"safe.directory={root.as_posix()}", "-C", str(root), *args],
                          capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    return done.stdout.strip() if done.returncode == 0 else ""


def execute(name: str, args: list[str], *, env: dict | None = None, timeout: int = RUN_LIMIT) -> tuple[int, str]:
    """Run a CLI with output in a file so a lingering child cannot hang the caller.

    Exit 124 means the time limit was reached. The CLI's whole process group is killed on every
    exit path, including an interrupted caller, so a run can never outlive its verification.
    """
    executable = shutil.which(name)
    if not executable:
        return 127, f"{name} not on PATH"
    # A child that outlives the CLI can keep the output file open; on Windows the temp dir then
    # cannot be removed. The output is read before cleanup, so only the leftover temp dir is ignored.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work, open(Path(work) / "out", "w+b") as out:
        process = subprocess.Popen([executable, *args], cwd=work, env=env, stdin=subprocess.DEVNULL,
                                   stdout=out, stderr=subprocess.STDOUT, start_new_session=not WINDOWS)
        try:
            code = process.wait(timeout)
        except subprocess.TimeoutExpired:
            code = 124
        finally:
            if process.poll() is None:
                if WINDOWS:
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True)
                else:
                    os.killpg(process.pid, 9)
                process.wait()
        out.seek(0)
        text = out.read().decode("utf-8", "replace")
    return code, text


def fingerprint() -> str:
    """A verification stays valid until the skills, plugin or routing line change."""
    digest = hashlib.sha256()
    digest.update(route_text().encode())
    for path in [*sorted(ROOT.glob("skills/*/SKILL.md")), *sorted(ROOT.glob(".claude-plugin/*")),
                 ROOT / "scripts/agent_gate.py"]:
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:16]


def call_objects(value):
    """Yield tool invocations only; prose, skill catalogs and tool results do not count."""
    if isinstance(value, dict):
        if value.get("role") == "toolResult":  # pi's results carry toolName and whatever the file said
            return
        kind = str(value.get("type", "")).lower()
        is_call = kind.startswith(CALL_KINDS) and not kind.endswith(("_result", "_output"))  # results are not calls
        if is_call or "toolName" in value or "tool_calls" in value:
            yield value
            return
        value = list(value.values())
    if isinstance(value, list):
        for item in value:
            yield from call_objects(item)


def tool_calls(value):
    """The serialized form of call_objects, for verify's judge over any CLI's output."""
    for call in call_objects(value):
        yield json.dumps(call)


def has_harness_role(value) -> bool:
    if isinstance(value, dict):
        return value.get("role") in HARNESS_ROLES or any(has_harness_role(v) for v in value.values())
    if isinstance(value, list):
        return any(has_harness_role(v) for v in value)
    return False


def answer_text(output: str) -> str:
    """The model's own text: no harness system/developer events (they carry the skill catalog)
    and no tool invocations (a read of skills/<name>/SKILL.md names a skill but lists nothing)."""
    kept = []
    for line in output.splitlines():
        try:
            value = json.loads(line)
        except ValueError:  # TRUSTED: plain log lines are kept as they are
            kept.append(line)
            continue
        if not has_harness_role(value) and next(tool_calls(value), None) is None:
            kept.append(line)
    return "\n".join(kept)


def judge(output: str, listing: str | None = None) -> tuple[bool, str]:
    calls = []
    for line in output.splitlines():
        try:
            calls += tool_calls(json.loads(line))
        except ValueError:  # TRUSTED: CLI output mixes plain log lines with JSON events
            continue
    loaded = sorted({a or b for call in calls for a, b in LOADED.findall(call.replace("\\\\", "/"))})
    listed = sum(name in (listing if listing is not None else answer_text(output)) for name in NAMES)
    return bool(loaded) and listed == len(NAMES), f"listed={listed}/8 loaded={','.join(loaded) or 'none'}"


def verify_one(row: dict, home: Path) -> tuple[bool, str]:
    agent, env = row["agent"], dict(os.environ)
    env.pop("CLAUDE_CONFIG_DIR", None)
    env.pop("CLAUDECODE", None)
    path = Path(row["path"])
    if agent == "claude":
        if path != home / ".claude":
            env["CLAUDE_CONFIG_DIR"] = str(path)
        code, out = execute("claude", ["-p", PROMPT, "--output-format", "stream-json", "--verbose",
                                       "--allowedTools", "Skill,Read"], env=env)
        listed = next((json.dumps([x for x in json.loads(line).get("skills", []) if x.startswith("kafstyler:")])
                       for line in out.splitlines() if line.startswith('{"type":"system","subtype":"init"')), "[]")
        ok, detail = judge(out, listed)
    elif agent == "codex":
        env["CODEX_HOME"] = str(path.parent)
        code, out = execute("codex", ["exec", "--json", "--skip-git-repo-check", "-s", "read-only", PROMPT], env=env)
        ok, detail = judge(out)
    elif agent == "antigravity":
        brain = home / ".gemini/antigravity-cli/brain"
        started = time.time()
        code, out = execute("agy", ["-p", PROMPT, "--print-timeout", "4m", "--dangerously-skip-permissions"])
        logs = [p for p in brain.glob("*/.system_generated/logs/transcript.jsonl") if p.stat().st_mtime >= started]
        ok, detail = judge("".join(p.read_text(encoding="utf-8", errors="replace") for p in logs), out)
    elif agent == "hermes":
        def sessions() -> dict:
            with tempfile.TemporaryDirectory() as work:
                export = Path(work) / "sessions.jsonl"
                export_code, export_out = execute("hermes", ["sessions", "export", str(export)], timeout=120)
                if export_code != 0:
                    raise RuntimeError(
                        f"hermes sessions export failed (exit {export_code}): {export_out.strip()[-300:]}"
                    )
                lines = export.read_text(encoding="utf-8").splitlines() if export.is_file() else []
            return {item["id"]: item for item in map(json.loads, lines)}

        before = set(sessions())
        code, out = execute("hermes", ["-z", PROMPT])
        calls = [{"type": "tool_call", "call": message["tool_calls"]}
                 for key, item in sessions().items() if key not in before
                 for message in item.get("messages", []) if message.get("tool_calls")]
        ok, detail = judge("\n".join(map(json.dumps, calls)), out)
    elif agent in ("pi", "opencode", "gemini-cli"):
        name, args = {"pi": ("pi", ["-p", "--mode", "json", PROMPT]),
                      "opencode": ("opencode", ["run", "--standalone", "--format", "json", PROMPT]),
                      "gemini-cli": ("gemini", ["-p", PROMPT, "--output-format", "stream-json"])}[agent]
        code, out = execute(name, args)
        ok, detail = judge(out)
    else:
        return False, "no scripted headless verification for this surface"
    if any(marker in out for marker in AUTH_FAILURES) and code:
        return False, "owner login required (session expired)"
    tail = "" if ok and code == 0 else f" exit={code} {out.strip()[-160:]}"
    if code == 124:
        return False, f"unverified: no finish within {RUN_LIMIT}s; {detail}{tail}"
    return ok and code == 0, detail + tail


def apply_verification(rows: list[dict], home: Path, run: bool, only: str | None) -> None:
    store = home / MARK / "verify.json"
    records = json.loads(store.read_text(encoding="utf-8")) if store.is_file() else {}
    current = fingerprint()
    for row in rows:
        if row["level"] in ("skills", "self-update"):
            continue
        key = f"{row['agent']}:{row['path']}"
        if run and row["ok"] and (not only or row["agent"] == only):
            ok, detail = verify_one(row, home)
            records[key] = {"ok": ok, "detail": detail, "fingerprint": current,
                            "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
            store.parent.mkdir(exist_ok=True)
            store.write_text(json.dumps(records, indent=2), encoding="utf-8")
        record = records.get(key, {})
        verified = bool(record.get("ok")) and record.get("fingerprint") == current
        note = record.get("detail", "never verified") if record.get("fingerprint") in (current, None) else "verification outdated"
        row["detail"] = "; ".join(filter(None, [row["detail"], note]))
        row["verified"] = verified
        row["ok"] = row["ok"] and verified


def wsl_rows(mode: str, only: str | None = None) -> list[dict]:
    """Run the same script inside the default distro for each user that has agents."""
    if not WINDOWS or not shutil.which("wsl.exe"):
        return []
    script = "/mnt/" + ROOT.drive[0].lower() + ROOT.as_posix()[2:] + "/scripts/agent_hooks.py"
    if mode == "check":
        running = subprocess.run(["wsl.exe", "-l", "--running", "-q"], capture_output=True, timeout=30)
        if not running.stdout.replace(b"\0", b"").strip():
            return [{"agent": "wsl", "path": "not running", "ok": False, "level": "unverified"}]
    rows = []
    for user in ("root", "kafka"):
        try:
            done = subprocess.run(
                ["wsl.exe", "-u", user, "--exec", "bash", "-lc",
                 f'export PATH="$HOME/.local/bin:$PATH"; python3 \'{script}\' {mode} --json'
                 + (f" --only {only}" if only else "")],
                capture_output=True, timeout=WSL_LIMIT)
        except subprocess.TimeoutExpired:  # unverified, not a crash of the whole check
            rows.append({"agent": "wsl", "path": f"{user}: no finish within {WSL_LIMIT}s",
                         "ok": False, "level": "unverified"})
            continue
        output = done.stdout.decode("utf-8", "replace").strip()
        if done.returncode not in (0, 1) or not output:
            rows.append({"agent": "wsl", "path": f"{user}: {done.stderr.decode('utf-8', 'replace')[-300:]}",
                         "ok": False, "level": "unverified"})
            continue
        rows += [{**row, "path": f"wsl:{user}:{row['path']}"} for row in json.loads(output.splitlines()[-1])]
    return rows


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("install", "check", "verify", "uninstall"))
    parser.add_argument("--home", type=Path, help="alternate home; file state only, no CLI or WSL calls")
    parser.add_argument("--no-wsl", action="store_true")
    parser.add_argument("--only", help="verify only this agent")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--allow-worktree", action="store_true", help="install from a linked worktree (test only)")
    parser.add_argument("--runtime-updates", action="store_true", help="explicitly allow installed runtime upgrades during install")
    return parser


def main(argv: list[str] | None = None, *, installer_factory=None) -> int:
    args = build_parser().parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles are cp932
    real = args.home is None
    if real and args.mode == "install" and not args.allow_worktree and is_linked_worktree(ROOT):
        # Hooks, links and the scheduled task name this checkout; a worktree is deleted later and would break them all.
        print(f"refused: {ROOT} is a linked worktree. Install from the main checkout "
              f"(git worktree list shows it), or pass --allow-worktree for a throwaway test.", file=sys.stderr)
        return 2
    home = args.home or Path.home()
    mode = "check" if args.mode == "verify" else args.mode
    installer_factory = installer_factory or Installer
    rows = installer_factory(home, mode, cli=real, runtime_updates=args.runtime_updates).run()
    if real and args.mode in ("check", "verify"):
        apply_verification(rows, home, args.mode == "verify", args.only)
        if WINDOWS:
            head = git(ROOT, "rev-parse", "HEAD")
            remote = git(ROOT, "ls-remote", "origin", "refs/heads/main").split("\t")[0]
            rows.append({"agent": "source", "path": str(ROOT), "ok": bool(head) and head == remote,
                         "level": "self-update", "detail": f"HEAD={head[:7]} origin/main={remote[:7] or 'unreachable'}"})
    if real and not args.no_wsl:
        rows += wsl_rows(args.mode, args.only)
    for row in rows:
        row["actionable"] = row["agent"] not in GUI_ONLY and "owner login required" not in row.get("detail", "")
    if args.json:
        print(json.dumps(rows))
    else:
        for row in rows:
            print(f"{'OK  ' if row['ok'] else 'WARN'} {row['agent']:18} {row['level']:20} {row['path']}  {row.get('detail', '')}")
        print(f"routing line: {len(route_text())} chars")
    return 0 if all(row["ok"] for row in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
