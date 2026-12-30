from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import owner_intent_audit as oia  # noqa: E402


class OwnerIntentAuditTests(unittest.TestCase):
    def test_extracts_dedupes_and_detects_conflict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            a = Path(tmp) / "a.md"
            b = Path(tmp) / "b.md"
            a.write_text(
                "\n".join(
                    [
                        "# Decisions",
                        "- 2026-12-25 オーナー許可: 自動公開を実行する",
                        "- 2026-12-25 オーナー許可: 自動公開を実行する",
                        "普通のメモ行（日付なし）",
                    ]
                ),
                encoding="utf-8",
            )
            b.write_text(
                "\n".join(
                    [
                        "- 2026-12-25 オーナー許可: 自動公開を実行する",
                        "- 2026-12-29 方針: 自動公開を禁止する",
                    ]
                ),
                encoding="utf-8",
            )
            res = oia.audit_paths([tmp], fail_on_conflict=True)
            self.assertEqual(res["files_scanned"], 2)
            self.assertEqual(res["raw_count"], 4)
            self.assertEqual(res["deduped_count"], 2)
            self.assertEqual(len(res["conflicts"]), 1)
            self.assertEqual(res["exit_code"], 2)
            self.assertFalse(res["ok"])

            # Verify deduplicated entry keeps all 3 citations.
            allow_entry = next(e for e in res["entries"] if e["polarity"] == "allow")
            self.assertEqual(len(allow_entry["sources"]), 3)

    def test_missing_path_fails_closed(self) -> None:
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            rc = oia.main(["--path", "does-not-exist-xyz.md", "--json"])
        self.assertEqual(rc, 2)
        self.assertFalse(json.loads(buf.getvalue())["ok"])


if __name__ == "__main__":
    unittest.main()
