from __future__ import annotations

import http.server
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("item_resume_gate.py")


class HealthHandler(http.server.BaseHTTPRequestHandler):
    payload: bytes = b"{}"
    status = 200

    def do_GET(self) -> None:
        if self.path != "/health":
            self.send_error(404)
            return
        self.send_response(self.status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(self.payload)

    def log_message(self, format: str, *args: object) -> None:
        return


class ItemResumeGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.marker_dir = self.root / "hermes"
        self.marker_dir.mkdir()
        (self.marker_dir / "gateway_state.json").write_text(
            json.dumps({"gateway_state": "running", "restart_requested": False}), encoding="utf-8"
        )
        self.fixture = self.root / "item.json"
        self.write_item()
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), HealthHandler)
        self.server_thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.server_thread.start()
        HealthHandler.status = 200
        HealthHandler.payload = json.dumps({"active_requests": 0, "queued_requests": 0}).encode()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.server_thread.join()
        self.temp.cleanup()

    @property
    def endpoint(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}"

    def write_item(self, include_condition: bool = True) -> None:
        item = {"item_id": "696", "wait": {"text": "health has recovered"} if include_condition else {}}
        self.fixture = self.root / "item.json"
        self.fixture.write_text(json.dumps({"result": {"item": item}}), encoding="utf-8")

    def run_gate(self, endpoint: str | None = None) -> tuple[int, dict[str, object]]:
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                str(SCRIPT),
                "--item-fixture",
                str(self.fixture),
                "--endpoint",
                endpoint or self.endpoint,
                "--max-active",
                "2",
                "--max-queued",
                "0",
                "--timeout-seconds",
                "5",
                "--marker-dir",
                str(self.marker_dir),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        return proc.returncode, json.loads(proc.stdout)

    def test_ready(self) -> None:
        code, result = self.run_gate()
        self.assertEqual(code, 0)
        self.assertEqual(result["decision"], "ready")
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(set(result["checks"]), {"resume_condition", "health", "markers"})
        self.assertEqual({check["status"] for check in result["checks"].values()}, {"OK"})

    def test_busy_active_requests(self) -> None:
        HealthHandler.payload = json.dumps({"active_requests": 3, "queued_requests": 0}).encode()
        code, result = self.run_gate()
        self.assertEqual(code, 2)
        self.assertEqual(result["decision"], "busy")

    def test_busy_queued_requests(self) -> None:
        HealthHandler.payload = json.dumps({"active_requests": 0, "queued_requests": 1}).encode()
        code, result = self.run_gate()
        self.assertEqual(code, 2)
        self.assertEqual(result["decision"], "busy")

    def test_active_update_marker(self) -> None:
        (self.marker_dir / ".hermes-update-in-progress").touch()
        code, result = self.run_gate()
        self.assertEqual(code, 2)
        self.assertEqual(result["decision"], "blocked")

    def test_ignores_lock_and_retired_markers(self) -> None:
        (self.marker_dir / ".hermes-update-paused-gateways-a.json.lock").touch()
        (self.marker_dir / ".hermes-update-paused-gateways-b.json.retired").touch()
        code, result = self.run_gate()
        self.assertEqual(code, 0)
        self.assertEqual(result["decision"], "ready")

    def test_gateway_stopped(self) -> None:
        (self.marker_dir / "gateway_state.json").write_text(
            json.dumps({"gateway_state": "stopped", "restart_requested": False}), encoding="utf-8"
        )
        code, result = self.run_gate()
        self.assertEqual(code, 2)
        self.assertEqual(result["decision"], "blocked")

    def test_non_running_gateway_state(self) -> None:
        (self.marker_dir / "gateway_state.json").write_text(
            json.dumps({"gateway_state": "starting", "restart_requested": False}), encoding="utf-8"
        )
        code, result = self.run_gate()
        self.assertEqual(code, 2)
        self.assertEqual(result["decision"], "blocked")

    def test_restart_requested(self) -> None:
        (self.marker_dir / "gateway_state.json").write_text(
            json.dumps({"gateway_state": "running", "restart_requested": True}), encoding="utf-8"
        )
        code, result = self.run_gate()
        self.assertEqual(code, 2)
        self.assertEqual(result["decision"], "blocked")

    def test_unreachable_endpoint(self) -> None:
        code, result = self.run_gate("http://127.0.0.1:1")
        self.assertEqual(code, 3)
        self.assertEqual(result["decision"], "unverified")

    def test_malformed_health_json(self) -> None:
        HealthHandler.payload = b"not-json"
        code, result = self.run_gate()
        self.assertEqual(code, 3)
        self.assertEqual(result["decision"], "unverified")

    def test_http_error(self) -> None:
        HealthHandler.status = 503
        code, result = self.run_gate()
        self.assertEqual(code, 3)
        self.assertEqual(result["decision"], "unverified")

    def test_missing_health_fields(self) -> None:
        for payload in ({"queued_requests": 0}, {"active_requests": 0}):
            with self.subTest(payload=payload):
                HealthHandler.payload = json.dumps(payload).encode()
                code, result = self.run_gate()
                self.assertEqual(code, 3)
                self.assertEqual(result["decision"], "unverified")

    def test_active_paused_gateway_marker(self) -> None:
        (self.marker_dir / ".hermes-update-paused-gateways.foo.json").touch()
        code, result = self.run_gate()
        self.assertEqual(code, 2)
        self.assertEqual(result["decision"], "blocked")

    def test_restart_pending_marker(self) -> None:
        (self.marker_dir / ".restart_pending.json").touch()
        code, result = self.run_gate()
        self.assertEqual(code, 2)
        self.assertEqual(result["decision"], "blocked")

    def test_missing_resume_condition(self) -> None:
        self.write_item(include_condition=False)
        code, result = self.run_gate()
        self.assertEqual(code, 3)
        self.assertEqual(result["decision"], "unverified")

    def test_invalid_timeout_seconds(self) -> None:
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                str(SCRIPT),
                "--item-fixture",
                str(self.fixture),
                "--endpoint",
                self.endpoint,
                "--max-active",
                "2",
                "--max-queued",
                "0",
                "--timeout-seconds",
                "0",
                "--marker-dir",
                str(self.marker_dir),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("positive integer", proc.stderr)

    def test_zero_queue_max_is_unknown_not_idle(self) -> None:
        HealthHandler.payload = json.dumps(
            {"active_requests": 0, "queued_requests": 1, "queue_max_depth": 0}
        ).encode()
        code, result = self.run_gate()
        self.assertEqual(code, 2)
        self.assertEqual(result["health_state"]["queue_max_depth_meaning"], "unknown")
        self.assertEqual(result["decision"], "busy")


if __name__ == "__main__":
    unittest.main()
