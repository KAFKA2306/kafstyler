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
        self.assertEqual(daily["2026-12-20"]["antigravity"]["gemini-weekly"]["percent_semantics"], "unverified")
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

    def test_opencode_db_multiday_casefold_and_readonly(self):
        db = self.root / "opencode.db"
        con = sqlite3.connect(db)
        con.execute("CREATE TABLE session_v2 (id TEXT, directory TEXT, model TEXT, idle_outcome TEXT)")
        con.execute("CREATE TABLE session_message (session_id TEXT, time_created INTEGER, data TEXT)")
        con.execute("CREATE TABLE session_part (type TEXT, time_created INTEGER, data TEXT)")
        con.execute("INSERT INTO session_v2 VALUES (?, ?, ?, ?)", ("s1", "C:/Dev/KaihenFactory", None, "failed"))
        con.execute("INSERT INTO session_v2 VALUES (?, ?, ?, ?)", ("s2", "c:\\dev\\kaihenfactory", "opencode/m1", "completed"))
        # 2026-12-19 14:00Z = 2026-12-19 23:00 JST; 2026-12-19 16:00Z = 2026-12-20 01:00 JST
        ts1 = 1797688800000
        ts2 = 1797696000000
        con.execute("INSERT INTO session_message VALUES (?, ?, ?)", ("s1", ts1, json.dumps({
            "model": {"providerID": "opencode", "id": "m1"},
            "tokens": {"input": 10, "output": 5, "reasoning": 2, "cache": {"read": 40, "write": 3}},
        })))
        con.execute("INSERT INTO session_message VALUES (?, ?, ?)", ("s1", ts2, json.dumps({
            "tokens": {"input": 20, "output": 10, "reasoning": 0, "cache": {"read": 80, "write": 0}},
        })))
        con.execute("INSERT INTO session_part VALUES (?, ?, ?)", ("tool", ts2, json.dumps({
            "name": "shell", "state": {"status": "error", "input": "SECRET_PROMPT"}
        })))
        con.commit()
        con.close()
        before_bytes = db.read_bytes()
        daily, meta, check = audit.opencode_db_usage(db)
        self.assertEqual(db.read_bytes(), before_bytes)
        self.assertEqual(check["messages"], 2)
        self.assertEqual(check["tool_calls"], 1)
        self.assertEqual(check["tool_errors"], 1)
        self.assertEqual(daily["2026-12-19"]["total_tokens"], 60)
        self.assertEqual(daily["2026-12-20"]["total_tokens"], 110)
        self.assertAlmostEqual(daily["2026-12-20"]["cache_hit_ratio"], 0.8)
        dirs = {s["directory"] for s in meta["sessions"]}
        self.assertEqual(dirs, {"c:\\dev\\kaihenfactory"})
        self.assertEqual([s["outcome"] for s in meta["sessions"] if s["session_id"] == "s1"], ["failed"])
        self.assertNotIn("SECRET_PROMPT", json.dumps(daily))

    def test_opencode_log_tool_output_and_html_escape(self):
        log = self.root / "opencode.log"
        log.write_text("\n".join([
            "2026-12-20T01:00:00Z ERROR No audited ZDR providers available secret=XYZ",
            "2026-12-20T01:01:00Z ERROR Pending SSE event exceeded limit",
            "2026-12-20T01:02:00Z WARN C:/Program Files/Git/v1/chat",
            "2026-12-20T01:03:00Z INFO ignored",
        ]), encoding="utf-8")
        res = audit.opencode_log_errors(log)
        self.assertEqual(res["total"], 3)
        self.assertEqual(res["buckets"]["zdr_unavailable"], 1)
        self.assertEqual(res["buckets"]["sse_event_too_large"], 1)
        self.assertEqual(res["buckets"]["cli_path_or_usage_error"], 1)
        self.assertNotIn("XYZ", json.dumps(res))

        out_dir = self.root / "tool-output"
        out_dir.mkdir()
        (out_dir / "small.txt").write_bytes(b"a" * 100)
        (out_dir / "big.txt").write_bytes(b"b" * (60 * 1024))
        stats = audit.tool_output_stats(out_dir)
        self.assertEqual(stats["file_count"], 2)
        self.assertEqual(stats["over_50kb_count"], 1)

        html_text = audit.render_html_snapshot({
            "timezone": "<script>alert(1)</script>",
            "daily": {"2026-12-20": {"opencode_db": {"total_tokens": 100, "cache_hit_ratio": 0.5, "tool_calls": 2, "tool_errors": 1}, "orca": {"total_tokens": 120}}},
            "opencode_log": res,
            "opencode_tool_output": stats,
            "pi_agent": {"available": False, "schema": "unsupported"},
            "unavailable_metrics": ["<b>none</b>"],
        })
        self.assertNotIn("<script>alert(1)</script>", html_text)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html_text)

    def test_opencode_log_exact_zdr_format(self):
        log = self.root / "opencode-zdr.log"
        log.write_text(
            'timestamp=2026-12-19T15:06:05.269Z level=ERROR run=abc message="Failed to drain Session" '
            'cause="AI.Error: No audited ZDR (Zero Data Retention) providers are available for model: deepseek/deepseek-v4.1-flash-1214."\n',
            encoding="utf-8",
        )
        res = audit.opencode_log_errors(log)
        self.assertEqual(res["total"], 1)
        self.assertEqual(res["buckets"]["zdr_unavailable"], 1)

    def test_pi_usage_jsonl_tokens_and_error_buckets(self):
        pi_root = self.root / "pi"
        sess_dir = pi_root / "sessions" / "proj-a"
        sess_dir.mkdir(parents=True)
        (pi_root / "auth.json").write_text('{"secret":"NEVER_READ"}', encoding="utf-8")
        lines = [
            json.dumps({"type": "session", "id": "s1"}),
            json.dumps({
                "type": "message",
                "message": {
                    "timestamp": 1797696000000,
                    "provider": "local-bonsai",
                    "model": "m1",
                    "role": "assistant",
                    "usage": {"input": 100, "output": 20, "cacheRead": 300, "cacheWrite": 0, "reasoning": 5, "totalTokens": 425, "cost": {"total": 0.0}},
                },
            }),
            json.dumps({
                "type": "message",
                "message": {
                    "timestamp": 1797696001000,
                    "isError": True,
                    "errorMessage": "queue_saturated SECRET_BODY",
                },
            }),
            json.dumps({
                "type": "message",
                "message": {
                    "timestamp": 1797696002000,
                    "stopReason": "error",
                    "errorMessage": "gpu_vram_busy",
                },
            }),
            "{malformed",
        ]
        (sess_dir / "s1.jsonl").write_text("\n".join(lines), encoding="utf-8")
        # Duplicate the entire session file to verify cross-file dedup
        (sess_dir / "s1-copy.jsonl").write_text("\n".join(lines), encoding="utf-8")
        daily, meta = audit.pi_usage(pi_root)
        self.assertEqual(meta["schema"], "jsonl_v1")
        self.assertEqual(meta["messages"], 1)
        self.assertEqual(meta["errors"], 2)
        self.assertEqual(meta["duplicate_records"], 3)
        self.assertEqual(meta["malformed_lines"], 2)
        self.assertEqual(daily["2026-12-20"]["total_tokens"], 425)
        self.assertAlmostEqual(daily["2026-12-20"]["cache_hit_ratio"], 0.75)
        self.assertEqual(meta["error_buckets"]["local_queue_saturated"], 1)
        self.assertEqual(meta["error_buckets"]["local_gpu_vram_busy"], 1)
        self.assertNotIn("NEVER_READ", json.dumps(meta))
        self.assertNotIn("SECRET_BODY", json.dumps(daily))


    def test_stale_giant_sessions_detection_and_html_escape(self):
        oc_sessions = [
            {
                "session_id": "ses_giant_1234567890",
                "directory": "C:/repos/evil<script>",
                "model": "openai/gpt-5",
                "total_tokens": 25_000_000,
                "cache_hit_ratio": 0.9,
                "first_ts_ms": 1_765_000_000_000,
                "last_ts_ms": 1_765_108_000_000,  # 30 hours
            },
            {
                "session_id": "ses_small_fresh",
                "directory": "C:/repos/small",
                "model": "openai/gpt-5",
                "total_tokens": 100_000,
                "cache_hit_ratio": 0.5,
                "first_ts_ms": 1_765_000_000_000,
                "last_ts_ms": 1_765_003_600_000,  # 1 hour
            },
        ]
        codex_sessions = [
            {
                "session_id": "codex_old_999999",
                "label": "codex",
                "total_tokens": 5_000_000,
                "cache_hit_ratio": 0.8,
                "first_timestamp": "2026-12-18T00:00:00Z",
                "last_timestamp": "2026-12-20T00:00:00Z",  # 48 hours
            },
        ]
        pi_sessions = [
            {
                "session_id": "pi_giant_777777",
                "label": "workspace/local/muse",
                "total_tokens": 30_000_000,
                "cache_hit_ratio": 0.4,
                "first_ts_ms": 1_765_000_000_000,
                "last_ts_ms": 1_765_007_200_000,  # 2 hours
            },
        ]
        flagged = audit.detect_stale_giant_sessions(
            oc_sessions, codex_sessions, pi_sessions,
            max_session_tokens=20_000_000, max_session_hours=24.0,
        )
        self.assertEqual([r["source"] for r in flagged], ["pi", "opencode", "codex"])
        self.assertEqual(flagged[0]["reason"], ["over_token_budget"])
        self.assertEqual(flagged[1]["reason"], ["over_token_budget", "over_age_hours"])
        self.assertEqual(flagged[2]["reason"], ["over_age_hours"])
        self.assertEqual(flagged[1]["recommendation"], "start_fresh_with_summary")

        report = {
            "timezone": "Asia/Tokyo",
            "unavailable_metrics": [],
            "daily": {"2026-12-20": {"codex": {"tokens": "missing"}, "claude": {"tokens": "missing"}, "opencode_db": {"tokens": "missing"}, "pi": {"tokens": "missing"}, "orca": {"tokens": "missing"}, "bot_work": {"work_items": 0, "tokens": "missing"}, "quota_readings": {}}},
            "stale_giant_sessions": flagged,
            "source_checks": {"codex": {"malformed_lines": 0, "sessions_without_token_count": 0}, "claude": {"malformed_lines": 0, "duplicate_event_ids": 0, "events_without_usage": 0}, "orca_total_formula": {"available": False, "rows": 0, "total_equals_input_plus_output_plus_reasoning": 0}},
        }
        compact = audit.compact_report(report)
        anoms = compact["daily"]["2026-12-20"]["anomalies"]
        self.assertTrue(any(a["kind"] == "stale_giant_session" and a["count"] == 3 for a in anoms))
        html_out = audit.render_html_snapshot(report)
        self.assertIn("長大・長期セッション（切替候補）", html_out)
        self.assertNotIn("evil<script>", html_out)
        self.assertIn("evil&lt;script&gt;", html_out)

    def test_pareto_frontier_cost_group_separation_and_min_samples(self):
        rows = [
            {
                "source": "opencode_db", "provider": "openrouter", "model": "fast-cheap",
                "cost_group": "cloud_priced", "records": 12, "total_tokens": 100000,
                "input_tokens": 20000, "cached_input_tokens": 80000, "output_tokens": 1000,
                "cache_hit_ratio": 0.8, "estimated_cost_usd": 0.2, "cost_per_1m_tokens": 2.0,
                "actionable_errors": 0, "actionable_error_rate": 0.0, "timeout_count": 0,
            },
            {
                "source": "opencode_db", "provider": "openrouter", "model": "slower-worse",
                "cost_group": "cloud_priced", "records": 12, "total_tokens": 100000,
                "input_tokens": 50000, "cached_input_tokens": 50000, "output_tokens": 1000,
                "cache_hit_ratio": 0.5, "estimated_cost_usd": 0.5, "cost_per_1m_tokens": 5.0,
                "actionable_errors": 2, "actionable_error_rate": 0.1667, "timeout_count": 1,
            },
            {
                "source": "pi", "provider": "local-bonsai", "model": "tiny-local",
                "cost_group": "local_zero_cost", "records": 20, "total_tokens": 50000,
                "input_tokens": 5000, "cached_input_tokens": 45000, "output_tokens": 500,
                "cache_hit_ratio": 0.9, "estimated_cost_usd": 0.0, "cost_per_1m_tokens": 0.0,
                "actionable_errors": 0, "actionable_error_rate": 0.0, "timeout_count": 0,
            },
            {
                "source": "codex", "provider": "openai", "model": "sub-model",
                "cost_group": "subscription_or_unpriced", "records": 15, "total_tokens": 80000,
                "input_tokens": 20000, "cached_input_tokens": 60000, "output_tokens": 2000,
                "cache_hit_ratio": 0.75, "estimated_cost_usd": None, "cost_per_1m_tokens": None,
                "actionable_errors": 0, "actionable_error_rate": 0.0, "timeout_count": 0,
            },
            {
                "source": "opencode_db", "provider": "openrouter", "model": "tiny-sample",
                "cost_group": "cloud_priced", "records": 3, "total_tokens": 10000,
                "input_tokens": 1000, "cached_input_tokens": 9000, "output_tokens": 100,
                "cache_hit_ratio": 0.9, "estimated_cost_usd": 0.01, "cost_per_1m_tokens": 1.0,
                "actionable_errors": 0, "actionable_error_rate": 0.0, "timeout_count": 0,
            },
        ]
        result = audit.compute_pareto_frontier(rows, min_samples=10)
        by_model = {r["model"]: r for r in result}
        self.assertEqual(by_model["fast-cheap"]["dominates_status"], "frontier")
        self.assertEqual(by_model["slower-worse"]["dominates_status"], "dominated")
        self.assertEqual(by_model["slower-worse"]["dominated_by"], ["opencode_db:openrouter/fast-cheap"])
        # local_zero_cost and subscription_or_unpriced must NEVER cross-dominate cloud_priced
        self.assertEqual(by_model["tiny-local"]["dominates_status"], "frontier")
        self.assertEqual(by_model["sub-model"]["dominates_status"], "frontier")
        # small sample flagged
        self.assertEqual(by_model["tiny-sample"]["dominates_status"], "insufficient_samples")
        self.assertEqual(by_model["fast-cheap"]["unmeasured_axes"], ["task_quality", "wall_latency_p95"])

    def test_pareto_exclude_window_pi_empty_error_noise_and_html_escape(self):
        pi_root = self.root / "pi-pareto"
        sess_dir = pi_root / "sessions" / "proj-b"
        sess_dir.mkdir(parents=True)
        # 2026-12-20T05:00:00+09:00 is inside outage window 00:00..10:05 JST
        ts_excluded = int(audit._iso_to_ms("2026-12-20T05:00:00+09:00"))
        ts_ok = int(audit._iso_to_ms("2026-12-20T10:30:00+09:00"))
        lines = [
            # Inside excluded window
            json.dumps({
                "type": "message",
                "message": {
                    "timestamp": ts_excluded, "provider": "local-muse", "model": "bad<img src=x>",
                    "usage": {"input": 100, "output": 10, "cacheRead": 0, "totalTokens": 110, "cost": {"total": 0.0}},
                    "errorMessage": "server down",
                },
            }),
            # Empty errorMessage noise (must NOT count as actionable_error)
            json.dumps({
                "type": "message",
                "message": {
                    "timestamp": ts_ok, "provider": "local-muse", "model": "ok<script>",
                    "usage": {"input": 100, "output": 20, "cacheRead": 100, "totalTokens": 220, "cost": {"total": 0.0}},
                    "isError": True,
                    "errorMessage": "",
                },
            }),
            # Real actionable timeout error
            json.dumps({
                "type": "message",
                "message": {
                    "timestamp": ts_ok + 1000, "provider": "local-muse", "model": "ok<script>",
                    "usage": {"input": 50, "output": 10, "cacheRead": 50, "totalTokens": 110, "cost": {"total": 0.0}},
                    "errorMessage": "Request timed out",
                },
            }),
        ]
        (sess_dir / "s1.jsonl").write_text("\n".join(lines), encoding="utf-8")
        pareto = audit.collect_pareto_metrics(
            [], None, pi_root,
            exclude_windows=["2026-12-20T00:00:00+09:00..2026-12-20T10:05:00+09:00"],
            min_samples=2,
        )
        self.assertEqual(pareto["excluded_windows"][0]["excluded_records"], 1)
        self.assertEqual(len(pareto["models"]), 1)
        m = pareto["models"][0]
        self.assertEqual(m["model"], "ok<script>")
        self.assertEqual(m["records"], 2)
        self.assertEqual(m["actionable_errors"], 1)
        self.assertAlmostEqual(m["actionable_error_rate"], 0.5)
        self.assertEqual(m["timeout_count"], 1)

        report = {
            "timezone": "Asia/Tokyo", "unavailable_metrics": [], "daily": {},
            "opencode_log": {}, "opencode_tool_output": {}, "pi_agent": {},
            "stale_giant_sessions": [], "pareto": pareto,
        }
        html_out = audit.render_html_snapshot(report)
        self.assertIn("実測モデル配分（パレート比較）", html_out)
        self.assertNotIn("ok<script>", html_out)
        self.assertIn("ok&lt;script&gt;", html_out)

    def test_pareto_codex_inclusive_input_denominator_and_no_cumulative_double_count(self):
        codex_path = self.root / "codex-session.jsonl"
        records = [
            {"type": "session_meta", "payload": {"id": "sess-1", "model_provider": "openai", "model": "gpt-6-luna"}},
            # Earlier cumulative snapshot (must NOT be summed with the final snapshot)
            {
                "type": "event_msg",
                "timestamp": "2026-12-20T01:00:00Z",
                "payload": {
                    "type": "token_count",
                    "info": {
                        "total_token_usage": {
                            "input_tokens": 500,
                            "cached_input_tokens": 480,
                            "output_tokens": 20,
                            "total_tokens": 520,
                        }
                    },
                },
            },
            # Final cumulative snapshot for sess-1: 960 / 1000 = 0.96 (NOT 960 / 1960 = 0.4898)
            {
                "type": "event_msg",
                "timestamp": "2026-12-20T02:00:00Z",
                "payload": {
                    "type": "token_count",
                    "info": {
                        "total_token_usage": {
                            "input_tokens": 1000,
                            "cached_input_tokens": 960,
                            "output_tokens": 40,
                            "total_tokens": 1040,
                        }
                    },
                },
            },
        ]
        codex_path.write_text("\n".join(json.dumps(r) for r in records), encoding="utf-8")

        db = self.root / "oc-pareto.db"
        con = sqlite3.connect(db)
        con.execute("CREATE TABLE session_v2 (id TEXT, directory TEXT, model TEXT, idle_outcome TEXT)")
        con.execute("CREATE TABLE session_message (session_id TEXT, time_created INTEGER, data TEXT)")
        con.execute("INSERT INTO session_v2 VALUES (?, ?, ?, ?)", ("s1", "C:/repo", "openrouter/m1", "completed"))
        con.execute("INSERT INTO session_message VALUES (?, ?, ?)", ("s1", int(audit._iso_to_ms("2026-12-20T02:00:00Z")), json.dumps({
            "tokens": {"input": 40, "output": 10, "reasoning": 0, "cache": {"read": 960, "write": 0}},
        })))
        con.commit()
        con.close()

        pi_root = self.root / "pi-pareto-denom"
        sess_dir = pi_root / "sessions" / "proj"
        sess_dir.mkdir(parents=True)
        (sess_dir / "p1.jsonl").write_text(json.dumps({
            "type": "message",
            "message": {
                "timestamp": int(audit._iso_to_ms("2026-12-20T02:00:00Z")),
                "provider": "local-bonsai",
                "model": "m2",
                "usage": {"input": 40, "output": 10, "cacheRead": 960, "totalTokens": 1010, "cost": {"total": 0.0}},
            },
        }), encoding="utf-8")

        pareto = audit.collect_pareto_metrics([codex_path], db, pi_root, min_samples=1)
        by_source = {m["source"]: m for m in pareto["models"]}
        self.assertEqual(by_source["codex"]["records"], 1)
        self.assertEqual(by_source["codex"]["total_tokens"], 1040)
        self.assertAlmostEqual(by_source["codex"]["cache_hit_ratio"], 0.96)
        self.assertAlmostEqual(by_source["opencode_db"]["cache_hit_ratio"], 0.96)
        self.assertAlmostEqual(by_source["pi"]["cache_hit_ratio"], 0.96)


if __name__ == "__main__":
    unittest.main()
