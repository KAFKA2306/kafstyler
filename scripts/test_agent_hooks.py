import json
from pathlib import Path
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


if __name__ == "__main__":
    unittest.main()
