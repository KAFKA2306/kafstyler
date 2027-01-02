import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import unittest

import agent_hooks


def argv_of(command: str) -> list[str]:
    """The words the shell hands to the program. POSIX quoting applies off Windows; on Windows the generator never quotes, so whitespace words are the argv."""
    if agent_hooks.WINDOWS:
        return [word.strip("\"'") for word in shlex.split(command, posix=False)]
    return shlex.split(command)


def gate_call_matches(argv: list[str], tail: list[str]) -> bool:
    """True when a word ending in gate.py is directly followed by `tail`, in that order, e.g. stop --agent claude."""
    return any(word.endswith("gate.py") and argv[index + 1:index + 1 + len(tail)] == tail
               for index, word in enumerate(argv))


def stop_argvs(entries: list) -> list[list[str]]:
    """The argv of every command hook in a Stop block: {"hooks": [{"type": "command", "command": ...}]}."""
    return [argv_of(hook["command"]) for entry in entries for hook in entry.get("hooks", []) if "command" in hook]


def assert_gate_call(test: unittest.TestCase, argvs: list[list[str]], tail: list[str]) -> None:
    if not any(gate_call_matches(argv, tail) for argv in argvs):
        test.fail(f"expected a gate.py call followed by {' '.join(tail)}; argv seen: {argvs!r}")


class AgentHooksTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.home = Path(self.temp.name)
        (self.home / ".codex").mkdir()
        self.hooks = self.home / ".codex/hooks.json"
        self.foreign = {"hooks": [{"type": "command", "command": "other-tool"}]}
        self.hooks.write_text(json.dumps({"hooks": {"UserPromptSubmit": [self.foreign]}}), encoding="utf-8")
        (self.home / ".pi/agent").mkdir(parents=True)

    def tearDown(self):
        self.run_mode("uninstall")  # removes skill links before the temp tree is deleted
        self.temp.cleanup()

    def run_mode(self, mode):
        return {row["agent"]: row for row in agent_hooks.Installer(self.home, mode, cli=False).run()}

    def entries(self):
        return json.loads(self.hooks.read_text(encoding="utf-8"))["hooks"]["UserPromptSubmit"]

    def runtime_update_calls(self, runtime_updates):
        calls = []

        def run_tool(argv, **kwargs):
            calls.append(argv)
            return 0, "v1.0.0"

        agent_hooks.Installer(self.home, "install", cli=True,
                              runtime_updates=runtime_updates).runtimes(
                                  which=lambda name: f"/fake/{name}", tool_runner=run_tool)
        return calls

    def test_runtime_updates_are_skipped_by_default_and_explicitly_opted_in(self):
        calls = self.runtime_update_calls(False)
        self.assertNotIn(["hermes", "update", "--yes"], calls)
        for update in (["mise", "up", "--yes", "node"], ["mise", "up", "--yes", "uv"],
                       ["claude", "update"], ["npm", "install", "-g", "@openai/codex@latest"],
                       ["npm", "install", "-g", "@earendil-works/pi-coding-agent@latest"],
                       ["opencode", "upgrade"]):
            self.assertNotIn(update, calls)

        calls = self.runtime_update_calls(True)
        self.assertIn(["hermes", "update", "--yes"], calls)
        self.assertIn(["mise", "up", "--yes", "node"], calls)
        self.assertIn(["mise", "up", "--yes", "uv"], calls)
        self.assertIn(["claude", "update"], calls)
        self.assertIn(["npm", "install", "-g", "@openai/codex@latest"], calls)
        self.assertIn(["npm", "install", "-g", "@earendil-works/pi-coding-agent@latest"], calls)
        self.assertIn(["opencode", "upgrade"], calls)

    def test_main_passes_runtime_updates_flag_to_installer(self):
        received = []

        class InstallerResult:
            def run(self):
                return []

        def installer_factory(home, mode, *, cli, runtime_updates):
            received.append((home, mode, cli, runtime_updates))
            return InstallerResult()

        self.assertEqual(agent_hooks.main(
            ["install", "--home", str(self.home), "--no-wsl", "--runtime-updates"],
            installer_factory=installer_factory), 0)
        self.assertEqual(received, [(self.home, "install", False, True)])

    def test_version_of_preserves_empty_and_nonzero_results(self):
        self.assertEqual(agent_hooks.version_of(["tool", "--version"],
                                                  tool_runner=lambda *args, **kwargs: (0, "")), "exit=0")
        self.assertEqual(agent_hooks.version_of(["tool", "--version"],
                                                  tool_runner=lambda *args, **kwargs: (7, "error text")), "exit=7")

    def test_missing_mechanism_never_passes(self):
        rows = self.run_mode("check")
        self.assertFalse(rows["codex"]["ok"])
        self.assertFalse(rows["pi"]["ok"])

    def test_install_is_idempotent_and_keeps_foreign_hooks(self):
        self.run_mode("install")
        first = self.hooks.read_bytes()
        self.run_mode("install")
        self.assertEqual(first, self.hooks.read_bytes())
        self.assertEqual(len(self.entries()), 2)
        self.assertEqual(self.entries()[0], self.foreign)
        self.assertTrue(all(row["ok"] for row in self.run_mode("check").values()))
        self.assertTrue((self.home / ".agents/skills/disprove/SKILL.md").is_file())
        self.assertEqual(list(self.hooks.parent.glob("hooks.json*.bak*")) + list(self.hooks.parent.glob("hooks.json.kafstyler-bak-*")), [])
        self.assertEqual(len(list((self.home / ".kafstyler" / "backup").rglob("*hooks.json"))), 1)

    def test_stop_gate_is_wired_for_claude_codex_and_pi(self):
        (self.home / ".claude").mkdir()
        self.run_mode("install")
        claude = json.loads((self.home / ".claude/settings.json").read_text(encoding="utf-8"))["hooks"]
        assert_gate_call(self, stop_argvs(claude["Stop"]), ["stop", "--agent", "claude"])
        self.assertIn("route.txt", json.dumps(claude["UserPromptSubmit"]))
        codex = json.loads(self.hooks.read_text(encoding="utf-8"))["hooks"]
        assert_gate_call(self, stop_argvs(codex["Stop"]), ["stop", "--agent", "codex"])
        pi = (self.home / ".pi/agent/extensions/kafstyler-route.ts").read_text(encoding="utf-8")
        self.assertIn("agent_before_settle", pi)
        self.assertIn("windowsHide: true", pi)
        # pi has no stop command: agent_before_settle runs GATE with `check --agent pi` appended (see pi_extension).
        self.assertIn(f"refused >= {agent_hooks.MAX_REFUSALS} ? ['--stop-active']", pi)
        gate = json.loads(re.search(r"^const GATE = (.+);$", pi, re.MULTILINE).group(1))
        assert_gate_call(self, [gate + ["check", "--agent", "pi"]], ["check", "--agent", "pi"])
        self.assertIn("gate.py", (self.home / ".kafstyler/gate.py").read_text(encoding="utf-8"))
        self.run_mode("uninstall")
        self.assertNotIn("Stop", json.loads(self.hooks.read_text(encoding="utf-8"))["hooks"])
        self.assertNotIn("Stop", json.loads((self.home / ".claude/settings.json").read_text(encoding="utf-8")).get("hooks", {}))

    def test_antigravity_gets_the_routing_and_the_stop_gate(self):
        (self.home / ".gemini/antigravity-cli").mkdir(parents=True)
        path = self.home / ".gemini/config/hooks.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"orca-status": {"Stop": [{"type": "command", "command": "other"}]}}),
                        encoding="utf-8")
        row = self.run_mode("install")["antigravity"]
        self.assertEqual((row["ok"], row["level"]), (True, "gated"))
        hooks = json.loads(path.read_text(encoding="utf-8"))
        self.assertIn("orca-status", hooks)
        assert_gate_call(self, [argv_of(h["command"]) for h in hooks["kafstyler-route"]["Stop"]],
                         ["stop", "--agent", "antigravity"])
        # the routing script reads Antigravity's UTF-8 input on a cp932 console
        payload = json.dumps({"invocationNum": 0, "lastUserInput": "答\"ぁ\""}, ensure_ascii=False).encode("utf-8")
        done = subprocess.run([sys.executable, str(self.home / ".kafstyler/agy.py")], input=payload, capture_output=True,
                              env={**os.environ, "PYTHONIOENCODING": "cp932:surrogateescape"}, timeout=60)
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        self.assertIn("injectSteps", json.loads(done.stdout))
        self.run_mode("uninstall")
        self.assertEqual(list(json.loads(path.read_text(encoding="utf-8"))), ["orca-status"])

    def test_gate_call_matcher_checks_argv_order_and_agent(self):
        tail = ["stop", "--agent", "claude"]
        self.assertTrue(gate_call_matches(["python3", "/tmp/a b/.kafstyler/gate.py", *tail], tail))
        self.assertFalse(gate_call_matches(["python3", "/x/gate.py", "stop", "--agent", "codex"], tail))
        self.assertFalse(gate_call_matches(["python3", "/x/gate.py", "--agent", "claude", "stop"], tail))
        self.assertFalse(gate_call_matches(["python3", "/x/gate.py.bak", *tail], tail))
        self.assertFalse(gate_call_matches(["python3", "'/x/gate.py'", *tail], tail))

    def test_hook_payload_is_compact_route_index_with_turn_read_instruction(self):
        self.run_mode("install")
        body = (agent_hooks.ROOT / "skills/reconceptualize/SKILL.md").read_text(encoding="utf-8")
        route = (self.home / ".kafstyler/route.txt").read_text(encoding="utf-8")
        self.assertIn("read 1 skill/turn", route)
        self.assertIn("/skills/<name>/SKILL.md", route)
        for name in agent_hooks.NAMES:
            self.assertIn(name, route)
        self.assertNotIn(body, route)
        self.assertLessEqual(len(route.rstrip().encode("utf-8")), 400)
        ext = (self.home / ".pi/agent/extensions/kafstyler-route.ts").read_text(encoding="utf-8")
        self.assertIn(json.dumps(route.rstrip(), ensure_ascii=False), ext)

    def test_skill_context_rejects_catalogue_only_or_missing_body(self):
        path = self.home / "skills/disprove/SKILL.md"
        path.parent.mkdir(parents=True)
        with self.assertRaises(FileNotFoundError):
            agent_hooks.skill_context("disprove", self.home)
        path.write_text("---\nname: disprove\n---\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "invalid Kafstyler skill document"):
            agent_hooks.skill_context("disprove", self.home)

    def test_uninstall_removes_only_ours(self):
        self.run_mode("install")
        self.run_mode("uninstall")
        self.assertEqual(self.entries(), [self.foreign])
        self.assertFalse((self.home / ".agents/skills/disprove").exists())
        self.assertTrue((agent_hooks.ROOT / "skills/disprove/SKILL.md").is_file())

    def test_skill_catalog_text_is_not_a_load(self):
        catalog = json.dumps({"type": "text", "text": "kafstyler:disprove skills/disprove/SKILL.md"})
        self.assertFalse(agent_hooks.judge(catalog)[0])
        call = json.dumps({"type": "tool_use", "name": "Skill", "input": {"skill": "kafstyler:disprove"}})
        self.assertTrue(agent_hooks.judge(call, " ".join(agent_hooks.NAMES))[0])

    def test_harness_skill_catalog_is_not_the_models_listing(self):
        # pi echoes its system prompt (with every skill name) before the model answers.
        catalog = json.dumps({"type": "message_start", "message": {"role": "system", "content": " ".join(agent_hooks.NAMES)}})
        load = json.dumps({"type": "tool_execution_start", "toolName": "read",
                           "args": {"path": "skills/adjudicate/SKILL.md"}})
        ok, detail = agent_hooks.judge("\n".join([catalog, load]))
        self.assertFalse(ok)
        self.assertEqual(detail, "listed=0/8 loaded=adjudicate")
        answer = json.dumps({"type": "message_end", "message": {"role": "assistant", "content": " ".join(agent_hooks.NAMES)}})
        self.assertTrue(agent_hooks.judge("\n".join([catalog, load, answer]))[0])

    def test_run_past_its_limit_is_reported_as_timeout(self):
        code, _ = agent_hooks.execute(sys.executable, ["-c", "import time; time.sleep(60)"], timeout=1)
        self.assertEqual(code, 124)

    def test_codex_closing_at_startup_reports_its_stderr(self):
        # Stand-in app-server: a script named "app-server" reads the first request, writes a reason
        # to stderr, and exits without a reply, the way a broken codex runtime does.
        with tempfile.TemporaryDirectory() as work:
            Path(work, "app-server").write_text(
                "import sys\nsys.stdin.readline()\nsys.stderr.write('node: SyntaxError boom')\nsys.exit(3)\n",
                encoding="utf-8")
            cwd = os.getcwd()
            os.chdir(work)
            try:
                with self.assertRaises(RuntimeError) as caught:
                    agent_hooks.codex_trust(self.home / ".codex", write=False, executable=sys.executable)
            finally:
                os.chdir(cwd)
        self.assertIn("closed during initialize: node: SyntaxError boom", str(caught.exception))


    def test_node_below_pi_minimum_is_reported(self):
        self.assertTrue(agent_hooks.node_too_old("v22.14.0"))
        self.assertFalse(agent_hooks.node_too_old("v22.19.0"))
        self.assertFalse(agent_hooks.node_too_old("v26.15.1"))

    def test_our_hook_keeps_its_slot_so_a_reordered_settings_file_is_not_drift(self):
        ours = {"hooks": [{"type": "command", "command": "py -3 C:/x/.kafstyler/gate.py stop --agent claude"}]}
        foreign = {"hooks": [{"type": "command", "command": "other"}]}
        self.hooks.write_text(json.dumps({"hooks": {"Stop": [ours, foreign]}}), encoding="utf-8")
        self.assertTrue(agent_hooks.Installer(self.home, "install", cli=False).merge_hook(self.hooks, "Stop", ours))
        self.assertEqual(json.loads(self.hooks.read_text(encoding="utf-8"))["hooks"]["Stop"], [ours, foreign])

    def test_a_link_into_another_checkout_is_recognised_as_ours_to_repoint(self):
        other = self.home / "old-checkout" / "skills" / "disprove"
        other.mkdir(parents=True)
        link = self.home / "disprove-link"
        if os.name == "nt":
            import subprocess
            subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(other)], check=True, capture_output=True)
        else:
            os.symlink(other, link, target_is_directory=True)
        installer = agent_hooks.Installer(self.home, "check", cli=False)
        self.assertTrue(installer.kafstyler_link(link, "disprove"))
        self.assertFalse(installer.kafstyler_link(link, "adjudicate"))
        os.rmdir(link) if os.name == "nt" else os.unlink(link)


if __name__ == "__main__":
    unittest.main()
