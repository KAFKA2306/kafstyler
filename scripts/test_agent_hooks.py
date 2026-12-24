import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

import agent_hooks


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
        self.assertEqual(len(list(self.hooks.parent.glob("hooks.json.kafstyler-bak-*"))), 1)

    def test_hook_payload_contains_canonical_skill_not_just_a_catalogue(self):
        self.run_mode("install")
        body = (agent_hooks.ROOT / "skills/reconceptualize/SKILL.md").read_text(encoding="utf-8")
        route = (self.home / ".kafstyler/route.txt").read_text(encoding="utf-8")
        self.assertIn(body, route)
        ext = (self.home / ".pi/agent/extensions/kafstyler-route.ts").read_text(encoding="utf-8")
        self.assertIn(json.dumps(route.rstrip()), ext)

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


if __name__ == "__main__":
    unittest.main()
