from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path


SCRIPT = Path(__file__).with_name("wait_dependency_lint.py")
SPEC = importlib.util.spec_from_file_location("wait_dependency_lint", SCRIPT)
assert SPEC and SPEC.loader
lint = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(lint)


class WaitDependencyLintTests(unittest.TestCase):
    def item(self, number: int, links: list[dict], wait_text: str = "") -> dict:
        return {"number": number, "title": f"Waiting item {number}", "status": "waiting",
                "wait": {"text": wait_text}, "links": links}

    def test_healthy_waiting_item_with_live_automation(self) -> None:
        row = self.item(1, [{"kind": "automation", "ref": "123e4567-e89b-42d3-a456-426614174000"}])
        result = lint.evaluate([row], {"123e4567-e89b-42d3-a456-426614174000"}, {})
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(result["items"][0]["severity"], "ok")

    def test_canceled_dependency_is_review_required_never_success(self) -> None:
        row = self.item(568, [{"kind": "item", "ref": "item:390"}])
        result = lint.evaluate([row], set(), {"390": ("canceled", "dependency status is Canceled")})
        self.assertEqual(result["exit_code"], 2)
        self.assertEqual(result["items"][0]["issues"][0]["kind"], "canceled_dependency")
        self.assertEqual(result["items"][0]["severity"], "review_required")

    def test_missing_automation_is_review_required(self) -> None:
        ref = "443588e6-96df-444f-affa-802a6a94caa0"
        row = self.item(743, [], f"Waiting for automation {ref}")
        result = lint.evaluate([row], set(), {})
        self.assertEqual(result["exit_code"], 2)
        self.assertEqual(result["items"][0]["issues"][0]["kind"], "missing_automation")

    def test_inactive_missing_automation_is_ignored_beside_active_live_wake(self) -> None:
        missing_ref = "5dd7c7b9-28db-4a79-994b-af9f3c71aa92"
        live_ref = "8cf3c16c-861d-42c3-9f47-cad65ff51eec"
        row = self.item(356, [
            {"kind": "automation", "ref": missing_ref, "active": False},
            {"kind": "automation", "ref": live_ref, "active": True},
        ])
        result = lint.evaluate([row], {live_ref}, {})
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(result["items"][0]["severity"], "ok")

    def test_active_missing_automation_still_fails_loud(self) -> None:
        missing_ref = "5dd7c7b9-28db-4a79-994b-af9f3c71aa92"
        row = self.item(356, [{"kind": "automation", "ref": missing_ref, "active": True}])
        result = lint.evaluate([row], set(), {})
        self.assertEqual(result["exit_code"], 2)
        self.assertEqual(result["items"][0]["issues"][0]["kind"], "missing_automation")

    def test_unreadable_dependency_is_never_safe(self) -> None:
        row = self.item(2, [{"kind": "item", "ref": "item:9"}])
        result = lint.evaluate([row], set(), {"9": ("unreadable", "permission denied")})
        self.assertEqual(result["exit_code"], 2)
        self.assertEqual(result["items"][0]["issues"][0]["kind"], "unreadable_dependency")

    def test_no_linked_wake_is_review_required(self) -> None:
        result = lint.evaluate([self.item(3, [])], set(), {})
        self.assertEqual(result["exit_code"], 2)
        self.assertEqual(result["items"][0]["issues"][0]["kind"], "no_linked_wake")


if __name__ == "__main__":
    unittest.main()
