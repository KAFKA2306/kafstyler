import json
import importlib.util
from pathlib import Path
import sqlite3
import tempfile
import unittest

MODULE = Path(__file__).with_name("orca_usage_audit.py")
spec = importlib.util.spec_from_file_location("orca_usage_audit", MODULE)
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


class UsageAuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def codex_file(self, name, session, timestamp, usage):
        path = self.root / name
        records = [
            {"type": "session_meta", "payload": {"id": session}},
            {"type": "event_msg", "timestamp": timestamp, "payload": {"type": "token_count", "info": {"total_token_usage": usage}}},
        ]
        path.write_text("\n".join(json.dumps(row) for row in records), encoding="utf-8")
        return path

    def test_codex_uses_final_cumulative_and_jst_day(self):
        first = self.codex_file("a.jsonl", "run-1", "2026-12-19T15:10:00Z", {"input_tokens": 100, "cached_input_tokens": 40, "output_tokens": 10, "reasoning_output_tokens": 2, "total_tokens": 112})
        repeated = self.codex_file("copy.jsonl", "run-1", "2026-12-19T15:09:00Z", {"input_tokens": 90, "cached_input_tokens": 30, "output_tokens": 8, "reasoning_output_tokens": 2, "total_tokens": 100})
        next_day = self.codex_file("b.jsonl", "run-2", "2026-12-19T15:30:00Z", {"input_tokens": 200, "cached_input_tokens": 80, "output_tokens": 20, "reasoning_output_tokens": 4, "total_tokens": 224})
        daily, missing = audit.codex_usage([first, repeated, next_day])
        self.assertEqual(daily["2026-12-20"]["runs"], 2)
        self.assertEqual(daily["2026-12-20"]["total_tokens"], 336)
        self.assertEqual(missing["sessions_without_token_count"], 0)
        self.assertEqual(missing["duplicate_session_files"], 1)

    def test_orca_totals_detect_formula_and_candidates(self):
        usage = self.root / "usage.json"
        usage.write_text(json.dumps({"dailyAggregates": [
            {"day": "2026-12-20", "model": "provider/model", "projectLabel": "project", "eventCount": 1, "inputTokens": 100, "cachedInputTokens": 50, "outputTokens": 10, "reasoningOutputTokens": 2, "totalTokens": 112, "estimatedCostUsd": 0.1},
            {"day": "2026-12-20", "model": "provider/model", "projectLabel": "project", "eventCount": 1, "inputTokens": 80, "cachedInputTokens": 40, "outputTokens": 8, "reasoningOutputTokens": 2, "totalTokens": 90, "estimatedCostUsd": 0.1},
        ]}), encoding="utf-8")
        daily, check = audit.orca_usage(usage)
        self.assertEqual(daily["2026-12-20"]["input_tokens"], 180)
        self.assertEqual(daily["2026-12-20"]["total_tokens"], 202)
        self.assertEqual(len(daily["2026-12-20"]["duplicate_candidates"]), 1)
        self.assertEqual(check["total_equals_input_plus_output_plus_reasoning"], 2)
        self.assertEqual(daily["2026-12-20"]["providers"]["provider"]["total_tokens"], 202)

    def test_quota_readings_are_daily_percentages_not_tokens(self):
        path = self.root / "quota.json"
        path.write_text(json.dumps({"series": {"local|antigravity|private-id|gemini-weekly": {"points": [[1797771600, 20, None], [1797773400, 35, None]]}}}), encoding="utf-8")
        daily, metadata = audit.quota_readings(path)
        self.assertEqual(daily["2026-12-20"]["antigravity"]["gemini-weekly"]["latest_percent"], 35)
        self.assertEqual(metadata["metric"], "quota percentage, not token count")

    def test_claude_cache_and_event_id_deduplication(self):
        path = self.root / "claude.jsonl"
        row = {"type": "assistant", "timestamp": "2026-12-19T15:30:00Z", "sessionId": "session-a", "uuid": "event-a", "message": {"usage": {"input_tokens": 2, "cache_read_input_tokens": 5, "cache_creation_input_tokens": 3, "output_tokens": 4}}}
        path.write_text("\n".join(json.dumps(value) for value in (row, row)), encoding="utf-8")
        daily, checks = audit.claude_usage([path])
        self.assertEqual(daily["2026-12-20"]["events"], 1)
        self.assertEqual(daily["2026-12-20"]["input_tokens"], 10)
        self.assertEqual(daily["2026-12-20"]["cache_write_input_tokens"], 3)
        self.assertEqual(daily["2026-12-20"]["total_tokens"], 14)
        self.assertEqual(checks["duplicate_event_ids"], 1)

    def test_before_after_comparison_does_not_zero_fill_missing(self):
        before = {"daily": {"2026-12-20": {"codex": {"total_tokens": 100}, "orca": {"providers": {"vercel": {"total_tokens": 200}, "openrouter": {"total_tokens": 50}}}}}}
        after = {"daily": {"2026-12-20": {"codex": {"total_tokens": 75}, "orca": {"providers": {"vercel": {"total_tokens": 250}}}}}}
        result = audit.compare_reports(before, after)["2026-12-20"]
        self.assertEqual(result["codex"]["reduction_percent"], 25)
        self.assertEqual(result["vercel"]["status"], "increase")
        self.assertEqual(result["openrouter"]["status"], "missing")
        self.assertIsNone(result["openrouter"]["reduction_percent"])

    def test_before_after_partial_metric_is_missing_not_zero(self):
        before = {"daily": {"2026-12-20": {"codex": {"total_tokens": 100, "missing_metrics": []}}}}
        after = {"daily": {"2026-12-20": {"codex": {"total_tokens": 0, "missing_metrics": ["total_tokens"]}}}}
        result = audit.compare_reports(before, after)["2026-12-20"]["codex"]
        self.assertEqual(result["status"], "missing")
        self.assertIsNone(result.get("change_tokens"))

    def test_bot_work_has_counts_but_missing_tokens(self):
        db = self.root / "bot-work.sqlite"
        connection = sqlite3.connect(db)
        connection.execute("CREATE TABLE bot_work (bot_id TEXT, created_at INTEGER)")
        connection.execute("INSERT INTO bot_work VALUES (?, ?)", ("bot-a", int(1797771600 * 1000)))
        connection.commit()
        connection.close()
        daily, check = audit.bot_work(db)
        self.assertEqual(sum(row["work_items"] for row in daily.values()), 1)
        self.assertEqual(sum(sum(row["by_bot_id"].values()) for row in daily.values()), 1)
        self.assertEqual(check["tokens"], "missing from schema")

    def test_compact_keeps_missingness_and_duplicate_anomaly_and_is_smaller(self):
        fixture = {"timezone": "Asia/Tokyo", "unavailable_metrics": ["communication bytes"], "daily": {
            "2026-12-20": {
                "codex": {"tokens": "missing"},
                "orca": {"rows": 2, "events": 2, "input_tokens": 5, "total_tokens": 6, "duplicate_candidates": [{"project": "project", "rows": 2, "reason": "unverified"}]},
                "bot_work": {"work_items": 1, "tokens": "missing"},
            }
        }, "source_checks": {"codex": {"malformed_lines": 0, "sessions_without_token_count": 0}, "claude": {"malformed_lines": 0, "duplicate_event_ids": 0, "events_without_usage": 0}, "orca_total_formula": {"available": True, "rows": 2, "total_equals_input_plus_output_plus_reasoning": 1}}}
        compact = audit.compact_report(fixture)
        full_bytes = len(json.dumps(fixture, ensure_ascii=False, indent=2).encode("utf-8"))
        compact_bytes = len(json.dumps(compact, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        day = compact["daily"]["2026-12-20"]
        self.assertLess(compact_bytes, full_bytes)
        self.assertIn("communication bytes", day["missing"])
        self.assertIn("Codex token_count", day["missing"])
        self.assertIn("bot-work token usage", day["missing"])
        self.assertIn("duplicate_candidate", [item["kind"] for item in day["anomalies"]])
        self.assertIn("orca_total_formula_mismatch", [item["kind"] for item in day["anomalies"]])


if __name__ == "__main__":
    unittest.main()
