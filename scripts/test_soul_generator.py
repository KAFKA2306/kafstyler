import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import soul_generator


class SoulGeneratorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.bots = self.root / "bots"
        self.bots.mkdir()
        for name in ("alpha", "beta"):
            (self.bots / name).mkdir()
            (self.bots / name / "SOUL.md").write_text(f"# {name}\n", encoding="utf-8")
        self.policy = soul_generator.load_policy(soul_generator.ROOT / "config" / "soul_policy.json")

    def tearDown(self):
        self.temp.cleanup()

    def invoke(self, *args):
        with patch.object(soul_generator, "DEFAULT_BOTS", self.bots):
            with contextlib.redirect_stdout(io.StringIO()):
                return soul_generator.main(list(args))

    def test_single_bot_isolation(self):
        output = self.root / "out"
        self.invoke("--bot", "alpha", "--output-dir", str(output))
        self.assertTrue((output / "alpha" / "SOUL.md").is_file())
        self.assertFalse((output / "beta" / "SOUL.md").exists())

    def test_policy_injection_is_idempotent_and_has_five_sections(self):
        source = "# Example\n"
        first, _ = soul_generator.render(source, self.policy)
        second, _ = soul_generator.render(first, self.policy)
        self.assertEqual(hashlib.sha256(first.encode()).hexdigest(), hashlib.sha256(second.encode()).hexdigest())
        self.assertEqual(first.count("[writing_structure]"), 1)
        self.assertEqual(sum(1 for item in self.policy["policy"] if f"[{item['id']}]" in first), 5)

    def test_rewrite_count_and_boundary_preservation(self):
        source = "秘密を漏らさない。許可なく送信しない。秘密を漏らさない。"
        result, edits = soul_generator.render(source, self.policy)
        self.assertTrue(result.startswith("秘密を保護する。許可を得てから送信する。秘密を保護する。"))
        self.assertEqual(sum(edit[2] for edit in edits), 3)
        self.assertIn("秘密情報の非開示を維持する", " ".join(edit[3] for edit in edits))

    def test_missing_input_fails_loudly(self):
        with self.assertRaises(FileNotFoundError):
            self.invoke("--bot", "alpha", "--input-soul", str(self.root / "missing.md"), "--output-dir", str(self.root / "out"))

    def test_unknown_bot_fails_loudly(self):
        with self.assertRaises(SystemExit):
            self.invoke("--bot", "unknown", "--output-dir", str(self.root / "out"))

    def test_live_bot_output_requires_apply_and_not_dry_run(self):
        with self.assertRaises(SystemExit):
            self.invoke("--bot", "alpha", "--output-dir", str(self.bots / "alpha"))
        with self.assertRaises(SystemExit):
            self.invoke("--bot", "alpha", "--output-dir", str(self.bots / "alpha"), "--apply", "--dry-run")


if __name__ == "__main__":
    unittest.main()
