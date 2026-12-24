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
RUN_LIMIT = 300   # seconds per headless agent run; a run past it is unverified, never passed
WSL_LIMIT = 1200  # seconds per WSL user; covers that user's runs (two hermes runs fit inside it)
HARNESS_ROLES = ("system", "developer")  # harness events echo the skill catalog, not the model's answer
GUI_ONLY = ("cursor", "cline", "roo", "copilot")  # no headless run can prove a load
NAMES = tuple(entry.split("=")[0] for entry in SKILLS)
PROMPT = "List the names of every skill available to you, names only. Then answer: what is 2+2?"
LOADED = re.compile(r"skills[\\/]+(?:kafstyler[\\/]+)?(" + "|".join(NAMES) + r")[\\/]+SKILL\.md|kafstyler:(" + "|".join(NAMES) + ")")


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
    context, _ = skill_context("reconceptualize", root)
    return (context + f"\nIf the task calls for a specialized procedure, load it from "
            f"{root.as_posix()}/skills/<name>/SKILL.md ({'; '.join(SKILLS)}). "
            "Use procedures in proportion to the task.")


class Installer:
    def __init__(self, home: Path, mode: str, cli: bool = True):
        self.home, self.mode, self.cli = home, mode, cli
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
        if current is not None:
            shutil.copy2(path, path.with_name(f"{path.name}.kafstyler-bak-{self.stamp}"))
        if content is None:
            path.unlink(missing_ok=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8", newline="\n")
        return True

    def owned(self, path: Path, content: str) -> bool:
        return self.put(path, None if self.mode == "uninstall" else content)

    def merge_hook(self, path: Path, event: str, entry: dict | None, extra: dict | None = None) -> bool:
        """Keep every foreign hook on `event`; replace only entries mentioning MARK."""
        data = json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else dict(extra or {})
        before = json.dumps(data, sort_keys=True)
        hooks = data.setdefault("hooks", {})
        kept = [e for e in hooks.get(event, []) if MARK not in json.dumps(e)]
        if self.mode != "uninstall" and entry:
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
            if (link / "SKILL.md").is_file():
                continue
            if self.mode == "check":
                ok = False
                continue
            target.mkdir(parents=True, exist_ok=True)
            if WINDOWS:
                subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(source)],
                               check=True, capture_output=True)
            else:
                os.symlink(source, link)
        return ok

    def claude(self, directory: Path) -> None:
        """Plugin from a local-path marketplace: Claude loads it in place, so no copy drifts."""
        path = directory / "settings.json"
        cleaned = self.merge_hook(path, "UserPromptSubmit", None)  # plugin ships the hook

        def installed() -> bool:
            settings = json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
            known = directory / "plugins/known_marketplaces.json"
            source = json.loads(known.read_text(encoding="utf-8-sig")).get("kafstyler", {}) if known.is_file() else {}
            location = source.get("source", {}).get("path")
            return (settings.get("enabledPlugins", {}).get("kafstyler@kafstyler") is True
                    and bool(location) and Path(location).resolve() == ROOT)

        wanted = self.mode != "uninstall"
        detail = ""
        if self.cli and self.mode != "check" and installed() != wanted:
            env = dict(os.environ)
            env.pop("CLAUDE_CONFIG_DIR", None)
            if directory != self.home / ".claude":
                env["CLAUDE_CONFIG_DIR"] = str(directory)
            steps = ([["plugin", "marketplace", "add", str(ROOT)], ["plugin", "install", "kafstyler@kafstyler"]]
                     if wanted else [["plugin", "uninstall", "kafstyler@kafstyler"]])
            for step in steps:
                code, output = execute("claude", step, env=env, timeout=180)
                if code:
                    detail = output[-200:]
        self.row("claude", directory, cleaned and installed() == wanted, detail=detail)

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
        return f"py -3 {self.base / name}" if WINDOWS else f"python3 '{self.base / name}'"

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
                       "print(json.dumps(step if json.load(sys.stdin).get('invocationNum', 0) == 0 else {}))\n"),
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
            ok = self.merge_hook(path, "UserPromptSubmit", entry) and payload_ok
            detail = ""
            if self.cli and self.mode != "uninstall":
                try:
                    ok = codex_trust(directory, write=self.mode == "install") and ok
                except (RuntimeError, OSError) as error:  # a codex that cannot start stays a warning
                    ok, detail = False, f"codex app-server unusable: {error}"
            self.row("codex", path, ok, detail=detail)

        if (home / ".gemini/antigravity-cli").is_dir():
            path = home / ".gemini/config/hooks.json"
            data = json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
            before = dict(data)
            data.pop("kafstyler-route", None)
            if self.mode != "uninstall":
                data["kafstyler-route"] = {"PreInvocation": [
                    {"type": "command", "command": self.python("agy.py"), "timeout": 10}]}
            ok = data == before or self.put(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
            self.row("antigravity", path, ok and payload_ok)

        path = home / ".gemini/settings.json"
        if path.is_file() and (not self.cli or shutil.which("gemini")):
            entry = {"hooks": [{"type": "command", "command": self.show("gemini.json", shell="cmd"), "timeout": 10000}]}
            self.row("gemini-cli", path, self.merge_hook(path, "BeforeAgent", entry) and payload_ok)

        if (home / ".pi/agent").is_dir():
            path = home / ".pi/agent/extensions/kafstyler-route.ts"
            source = ("// .kafstyler managed: appends the routing line to each run's system prompt\n"
                      "export default function (pi: any) {\n"
                      "  pi.on('before_agent_start', async (event: any) => ({\n"
                      f"    systemPrompt: event.systemPrompt + '\\n\\n' + {json.dumps(text)},\n"
                      "  }))\n}\n")
            self.row("pi", path, self.owned(path, source))

        if (home / ".config/opencode").is_dir() and (not self.cli or shutil.which("opencode")):
            path = home / ".config/opencode/plugins/kafstyler-route.js"
            source = ("// .kafstyler managed (OpenCode 2 plugin API)\n"
                      "export default {\n  id: 'kafstyler-route',\n  setup: async (ctx) => {\n"
                      "    await ctx.session.hook('context', (event) => {\n"
                      f"      event.system.push({{ type: 'text', text: {json.dumps(text)} }})\n"
                      "    })\n  },\n}\n")
            self.row("opencode", path, self.owned(path, source))

        if (home / ".hermes/config.yaml").is_file():
            self.hermes()

        cursor = home / ".cursor"
        if cursor.is_dir() or (home / "AppData/Local/Programs/cursor").is_dir():
            path = cursor / "hooks.json"
            entry = {"command": self.show("cursor.json", shell="cmd")}
            ok = self.merge_hook(path, "sessionStart", entry, {"version": 1}) and payload_ok
            self.row("cursor", path, ok, "session context")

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
                shutil.copy2(config_path, config_path.with_name(f"config.yaml.kafstyler-bak-{self.stamp}"))
                action = "enable" if self.mode == "install" else "disable"
                executable = shutil.which("hermes") or str(self.home / ".local/bin/hermes")
                done = subprocess.run([executable, "plugins", action, "kafstyler-route"],
                                      stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
                if done.returncode:
                    print(f"hermes plugins {action} failed: {done.stderr or done.stdout}", file=sys.stderr)
                    ok = False
        self.row("hermes", plugin, ok)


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
                    if MARK in (h.get("command") or "") and h["eventName"] == "userPromptSubmit"]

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
    for path in [*sorted(ROOT.glob("skills/*/SKILL.md")), *sorted(ROOT.glob(".claude-plugin/*"))]:
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:16]


def tool_calls(value):
    """Yield serialized tool invocations only; prose or skill catalogs do not count as a load."""
    if isinstance(value, dict):
        kind = str(value.get("type", "")).lower()
        if kind.startswith(("tool", "command_execution")) or "toolName" in value or "tool_calls" in value:
            yield json.dumps(value)
            return
        value = list(value.values())
    if isinstance(value, list):
        for item in value:
            yield from tool_calls(item)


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
                execute("hermes", ["sessions", "export", str(export)], timeout=120)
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("install", "check", "verify", "uninstall"))
    parser.add_argument("--home", type=Path, help="alternate home; file state only, no CLI or WSL calls")
    parser.add_argument("--no-wsl", action="store_true")
    parser.add_argument("--only", help="verify only this agent")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    real = args.home is None
    home = args.home or Path.home()
    mode = "check" if args.mode == "verify" else args.mode
    rows = Installer(home, mode, cli=real).run()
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
