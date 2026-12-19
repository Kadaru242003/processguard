"""Post-freeze (Dec 18): the last repair also hears about the failures of attempts before the one it repairs.

Each explanation attempt is written from scratch. A live check 1 failed OUTCOME_NOT_STANDALONE on attempt 1, fixed it
on attempt 2 (which failed a different check), and made the attempt 1 mistake again on attempt 3, because attempt 3
was told only about attempt 2's failure. The verifier, prompts and model are unchanged."""
import json
import unittest

import _m2  # noqa: F401
from test_m4_hf_provider import Base, FakeRouter, ok_explain

from processguard.explain import EARLIER_PREFIX


def unknown_placeholder(e):
    e["sections"][0]["segments"].append({"text": "These results use the {{config_phrase}}.", "claim_refs": []})


def free_number(e):
    e["sections"][-1]["segments"].append({"text": "S125 is about 21 days over.", "claim_refs": []})


def explain_calls(router):
    return [json.loads(c["body"]["messages"][1]["content"]) for c in router.calls if c["stage"] == "explain"]


class RepairMemory(Base):
    def test_third_attempt_hears_about_the_first_attempts_failure(self):
        router = FakeRouter(explain=[ok_explain(unknown_placeholder), ok_explain(free_number), ok_explain()])
        store, orch, _ = self.make(router)
        aid = self.run_text(orch)
        self.assertEqual(store.get(aid)["state"], "COMPLETED")
        calls = explain_calls(router)
        self.assertEqual(len(calls), 3)
        second, third = calls[1]["verifier_errors"], calls[2]["verifier_errors"]
        self.assertEqual({e["code"] for e in second}, {"UNKNOWN_CLAIM"})
        self.assertTrue(all("earlier_attempt" not in e for e in second))
        latest = [e for e in third if "earlier_attempt" not in e]
        earlier = [e for e in third if "earlier_attempt" in e]
        self.assertEqual({e["code"] for e in latest}, {"UNSUPPORTED_NUMBER"})
        self.assertEqual([(e["code"], e["earlier_attempt"]) for e in earlier], [("UNKNOWN_CLAIM", 1)])
        self.assertTrue(earlier[0]["fix"].startswith(EARLIER_PREFIX))
        self.assertFalse(latest[0]["fix"].startswith(EARLIER_PREFIX))
        self.assertEqual(third[0]["code"], "UNSUPPORTED_NUMBER", "the latest failures come first")

    def test_same_failure_twice_is_sent_once(self):
        router = FakeRouter(explain=[ok_explain(free_number), ok_explain(free_number), ok_explain()])
        store, orch, _ = self.make(router)
        self.run_text(orch)
        third = explain_calls(router)[2]["verifier_errors"]
        self.assertEqual([e["code"] for e in third], ["UNSUPPORTED_NUMBER"])
        self.assertTrue(all("earlier_attempt" not in e for e in third))

    def test_first_repair_is_unchanged(self):
        router = FakeRouter(explain=[ok_explain(free_number), ok_explain()])
        store, orch, _ = self.make(router)
        self.assertEqual(store.get(self.run_text(orch))["state"], "COMPLETED")
        second = explain_calls(router)[1]["verifier_errors"]
        self.assertTrue(second and all("earlier_attempt" not in e for e in second))

    def test_three_failures_still_fall_back(self):
        router = FakeRouter(explain=[ok_explain(unknown_placeholder), ok_explain(free_number),
                                     ok_explain(unknown_placeholder)])
        store, orch, _ = self.make(router)
        self.assertEqual(store.get(self.run_text(orch))["state"], "COMPLETED_FALLBACK")


if __name__ == "__main__":
    unittest.main()
