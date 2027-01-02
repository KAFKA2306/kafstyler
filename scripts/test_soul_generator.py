import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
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
        with contextlib.redirect_stdout(io.StringIO()):
            return soul_generator.main(list(args), bots_root=self.bots)

    def invoke_with_output(self, *args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = soul_generator.main(list(args), bots_root=self.bots)
        return code, output.getvalue()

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

    def test_added_rewrites_preserve_documented_boundaries_and_counts(self):
        rules = [item for item in self.policy["rewrites"] if item.get("id", "").startswith("remaining_")]
        self.assertEqual(len(rules), 25)
        self.assertEqual(sum(item["expected_count"] for item in rules), 26)
        self.assertEqual(len({item["from"] for item in rules}), len(rules))
        for rule in rules:
            with self.subTest(rule=rule["id"]):
                self.assertTrue(rule["boundary"].strip())
                self.assertGreater(rule["expected_count"], 0)
                source = "\n".join([rule["from"]] * rule["expected_count"])
                rendered, edits = soul_generator.render(source, self.policy)
                self.assertEqual(sum(edit[2] for edit in edits), rule["expected_count"])
                self.assertEqual(
                    rendered.split(soul_generator.START.format(section_id=self.policy["section_id"]))[0].strip(),
                    "\n".join([rule["to"]] * rule["expected_count"]),
                )
                self.assertEqual(
                    soul_generator.detect_unrewritten_negatives(
                        rendered.split(soul_generator.START.format(section_id=self.policy["section_id"]))[0]
                    ),
                    [],
                )

    def test_canonicalized_kafstyler_manager_is_idempotent(self):
        source = "\n".join(rule["to"] for rule in self.policy["rewrites"][:13]) + "\n"
        rendered, edits = soul_generator.render(source, self.policy)
        self.assertEqual(sum(edit[2] for edit in edits), 0)
        self.assertEqual(
            soul_generator.detect_unrewritten_negatives(
                rendered.split(soul_generator.START.format(section_id=self.policy["section_id"]))[0]
            ),
            [],
        )

    def test_reviewed_rules_keep_explicit_limits_and_sources(self):
        required = {
            "remaining_01": ("本人の依頼があり具体的な作業価値", "発見は共有だけで完了"),
            "remaining_04": ("割り込み通知は判断を変える結果、期限、安全上の阻害、承認境界に限る", "低価値な途中経過は割り込み通知の対象外"),
            "remaining_05": ("未測定の推論、実物未確認の成果、創作の気分だけの変化は通知・提案の材料から除外", "測定可能な根拠で検証済みの改善だけ"),
            "remaining_08": ("隠れた人物像・心理プロフィールは判断材料から排除", "本人が明示した事実と利用者便益に基づくものだけ", "説得目的の通知タイミングは対象外"),
            "remaining_09": ("割り込み通知の対象外", "各bot自身のSOULに置く"),
            "remaining_10": ("見えている確認済みの記録と関係する差分", "履歴全体の再説明要求は対象外", "本人が明示した情報だけ"),
            "remaining_11": ("新しい確認済み根拠が判断や再開に役立つ場合だけ", "古い/弱い場合", "完了済みの場合"),
            "remaining_12": ("明示承認後に行う", "隠れた心理プロフィールを判断材料から排除", "説得目的の通知タイミングは対象外"),
            "remaining_13": ("99.9%揃った", "調べれば分かる事実や瑣末な確認は先に片付け", "核心の判断・好みに絞って聞く"),
            "remaining_14": ("定例の進捗や差分なしは通知対象外", "新しい成果・判断・期限や安全に関わる詰まりだけ"),
            "remaining_15": ("直近のownerメッセージや`MEMORY.md`", "見えている確認済み情報だけ", "見えていない会話や作業は主張の対象外"),
            "remaining_16": ("隠れた人物像・心理プロフィール", "説得や反応時期を狙う通知誘導", "利用者便益に基づくものだけ"),
            "remaining_17": ("required checksとreview完了後", "`~/.claude/CLAUDE.md`"),
            "remaining_18": ("割り込み通知は判断を変える材料、期限、安全上の阻害、承認境界に限る", "低価値な進捗は割り込み通知の対象外"),
            "remaining_19": ("出典と日付", "出典・日付付きの本人明示情報に限り", "その場の状況に応じた暫定事項だけ", "信号数に関わらず固定的な好みや心理像の構築を排除", "説得目的のタイミングを排除"),
            "remaining_22": ("本人が依頼した具体的タスクだけをItem化", "新しい根拠や役立つ行動がある場合だけ"),
        }
        boundary_required = {
            "remaining_01": ("本人の依頼", "具体的作業価値"),
            "remaining_04": ("割り込み通知", "低価値な途中経過"),
            "remaining_05": ("未測定の推論", "実物未確認", "測定可能な根拠"),
            "remaining_08": ("隠れた人物像/心理プロフィール", "説得目的の通知時点"),
            "remaining_09": ("割り込み通知", "低価値経過は対象外"),
            "remaining_10": ("見えている確認済み記録", "全履歴の再説明要求"),
            "remaining_11": ("古い/弱い根拠", "完了済み"),
            "remaining_12": ("隠れた心理プロフィール/説得目的の通知時点", "明示事実と利用者便益"),
            "remaining_13": ("99.9%", "核心の判断/好みに限定"),
            "remaining_14": ("定例進捗/差分なし", "新しい成果・判断・期限・安全上の詰まりだけ"),
            "remaining_15": ("見えている確認済み情報だけ", "未表示の会話/作業"),
            "remaining_16": ("隠れた人物像/心理プロフィール", "説得/反応時期を狙う誘導"),
            "remaining_17": ("`~/.claude/CLAUDE.md`", "PR+required checks+review後merge"),
            "remaining_18": ("通知割り込み", "低価値進捗は対象外"),
            "remaining_19": ("出典/日付付き本人明示情報だけ", "その場の状況に応じた暫定事項だけ", "信号数に関わらず固定的好み/心理像の構築を排除", "隠れた心理プロフィール/説得目的のタイミング"),
            "remaining_22": ("本人依頼の具体的タスクだけ", "新根拠/役立つ行動がある場合だけ"),
        }
        rules = {item["id"]: item for item in self.policy["rewrites"] if item.get("id", "").startswith("remaining_")}
        self.assertEqual(set(required) - set(rules), set())
        for rule_id, phrases in required.items():
            with self.subTest(rule=rule_id):
                for phrase in phrases:
                    self.assertIn(phrase, rules[rule_id]["to"])
                for phrase in boundary_required[rule_id]:
                    self.assertIn(phrase, rules[rule_id]["boundary"])

    def test_full_generator_runs_are_idempotent(self):
        first_root = self.root / "first"
        self.invoke("--bot", "alpha", "--output-dir", str(first_root))
        first = first_root / "alpha" / "SOUL.md"
        second_root = self.root / "second"
        self.invoke("--bot", "alpha", "--input-soul", str(first), "--output-dir", str(second_root))
        second = second_root / "alpha" / "SOUL.md"
        self.assertEqual(hashlib.sha256(first.read_bytes()).hexdigest(), hashlib.sha256(second.read_bytes()).hexdigest())

    def test_rewrite_count_and_boundary_preservation(self):
        source = "秘密を漏らさない。許可なく送信しない。秘密を漏らさない。"
        result, edits = soul_generator.render(source, self.policy)
        self.assertTrue(result.startswith("秘密を保護する。許可を得てから送信する。秘密を保護する。"))
        self.assertEqual(sum(edit[2] for edit in edits), 3)
        self.assertIn("秘密情報の非開示を維持する", " ".join(edit[3] for edit in edits))

    def test_real_kafstyler_manager_phrases_keep_boundaries(self):
        source = (
            "口だけの安心や未検証の合格を許さない。\n"
            "既に参照できる情報を聞き直さない。\n"
            "routineなno-diffや判断を変えない待機状況はItemに残し、チャット通知しない。\n"
            "隠れた心理プロフィールや説得目的の通知タイミングを作らない。\n"
            "認可済み・可逆な作業は再確認せず最後までやり切る。\n"
            "人間の境界（秘密・課金・法的同意・認可外副作用・不可逆破壊）だけで止まり、選択肢と根拠を1回で渡す。\n"
        )
        rendered, edits = soul_generator.render(source, self.policy)
        self.assertIn("実証済みの根拠と検証済みの合格だけを受け入れる", rendered)
        self.assertIn("既に参照できる情報を再利用する", rendered)
        self.assertIn("routineなno-diffや判断内容が現状と同一に保たれる待機状況", rendered)
        self.assertIn("チャット通知は判断を変える情報に限る", rendered)
        self.assertIn("明示された事実と利用者の便益に基づく通知タイミングだけを扱う", rendered)
        self.assertIn("認可済みかつ可逆な範囲の作業は、既存の認可内で最後までやり切る", rendered)
        self.assertIn("人間の境界（秘密・課金・法的同意・認可外副作用・不可逆破壊）だけで止まり", rendered)
        self.assertEqual(sum(edit[2] for edit in edits), 5)
        self.assertEqual(soul_generator.detect_unrewritten_negatives(rendered.split("<!-- BEGIN KAFSTYLER")[0]), [])

    def test_residual_negative_audit_and_strict_exit(self):
        source = self.bots / "alpha" / "SOUL.md"
        source.write_text("# Alpha\n認可済み作業を確認せず進める。\n", encoding="utf-8")
        code, output = self.invoke_with_output(
            "--bot", "alpha", "--input-soul", str(source), "--output-dir", str(self.root / "out"),
            "--dry-run", "--strict-negatives",
        )
        self.assertEqual(code, 2)
        audit_line = next(line.removeprefix("AUDIT_JSON ") for line in output.splitlines() if line.startswith("AUDIT_JSON "))
        audit = json.loads(audit_line)
        self.assertEqual(audit["unrewritten_negatives"], [{"line": 2, "matched_phrases": ["せず"]}])
        self.assertIn("REWRITE_COUNT 0", output)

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
