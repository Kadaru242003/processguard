"""Who wrote what is shown (Dec 22, 2026): counts of sections written by the model, verified, rejected and replaced.

The live page said "The AI model wrote 5 of these 5 sections; fixed text replaces the others".
"""
from __future__ import annotations

import copy
import json
import sys
import unittest

from _support import ROOT, catalog

sys.path.insert(0, str(ROOT / "tools"))
from replay_live import FIXTURE, replay  # noqa: E402
from processguard.analysis import run_analysis  # noqa: E402
from processguard.compose import compose  # noqa: E402
from processguard.explain import explain_payload, parts_note, template_explanation  # noqa: E402
from processguard.interpret import grammar_interpret  # noqa: E402
from processguard.validator import validate  # noqa: E402
from processguard.verifier import verify  # noqa: E402
from verify_bundle import check  # noqa: E402

BAD = "The ammonia (SNH) violation duration is stable across the tested configurations."
LIVE = json.loads(FIXTURE.read_text())["scenarios"]


class Counts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cat = catalog()
        q = LIVE["T1"]["question"]
        cls.a = run_analysis(cls.cat, validate(cls.cat, grammar_interpret(q), q).request)
        cls.fixed = template_explanation(explain_payload(cls.cat, cls.a.request, cls.a.outcome, cls.a.claims, 1, []))

    def made(self, change):
        e = copy.deepcopy(self.fixed)
        for s in e["sections"]:
            s["segments"].append({"text": "This is a screening of previously simulated scenarios, not an operating recommendation.", "claim_refs": []})
        change(e)
        out = compose(e, self.cat, self.a.request, self.a.outcome, self.a.claims)
        self.assertEqual(verify(out["explanation"], self.a.claims, self.a.outcome, self.a.request, self.cat).status, "pass")
        p = out["provenance"]
        # the counts always add up, and a rejected section is never counted as verified
        self.assertEqual(p["verified"] + p["rejected"], p["generated"])
        self.assertEqual(p["shown_as_written"] + p["fixed_text"], p["shown"])
        self.assertEqual(p["shown_as_written"], len(out["kept"]))
        return out, parts_note(p)

    def test_one_section_rejected(self):
        out, note = self.made(lambda e: e["sections"][1]["segments"].append({"text": BAD, "claim_refs": []}))
        p = out["provenance"]
        self.assertEqual((p["generated"], p["verified"], p["rejected"], p["replaced"], p["whole_passed"]), (5, 4, 1, 1, False))
        self.assertIn("four passed and one was rejected", note)
        self.assertNotIn(BAD, json.dumps(out["explanation"]))

    def test_all_rejected(self):
        out, note = self.made(lambda e: [s["segments"].append({"text": BAD, "claim_refs": []}) for s in e["sections"]])
        self.assertEqual((out["kept"], out["provenance"]["rejected"], out["provenance"]["fixed_text"]), ([], 5, 5))
        self.assertIn("All of the text below is fixed text", note)

    def test_only_the_statement_list_failed(self):
        out, note = self.made(lambda e: e["assertions"].append(
            {"kind": "sensitive", "scenario_id": "S125", "claim_ref": "C1", "constraint_ref": -1, "by": ""}))
        p = out["provenance"]
        self.assertEqual((p["verified"], p["rejected"], p["fixed_text"], p["only_statements_failed"], p["whole_passed"]), (5, 0, 0, True, False))
        self.assertIn("did not pass verification as a whole", note)
        self.assertNotIn("others", note)            # the contradiction of the live page
        self.assertNotIn("fixed text", note)

    def test_a_section_equal_to_the_fixed_text_is_not_credited_to_the_model(self):
        e = copy.deepcopy(self.fixed)
        e["sections"][1]["segments"].append({"text": BAD, "claim_refs": []})
        p = compose(e, self.cat, self.a.request, self.a.outcome, self.a.claims)["provenance"]
        self.assertEqual((p["generated"], p["verified"], p["shown_as_written"], p["fixed_text"]), (5, 4, 0, 5))

    def test_no_model_explanation(self):
        for nothing in (None, {}, {"sections": "x"}, []):
            out = compose(nothing, self.cat, self.a.request, self.a.outcome, self.a.claims)
            self.assertEqual((out["provenance"]["generated"], out["kept"]), (0, []))
            self.assertIn("no explanation by the AI model", parts_note(out["provenance"]))


class Shown(unittest.TestCase):
    """The recorded replies, through the pipeline, the report and the offline bundle check."""

    def run_one(self, key):
        r = replay(key, LIVE[key], catalog())
        return r["orchestrator"], r["id"], r["orchestrator"].bundle(r["id"])

    def test_report_and_bundle(self):
        for key in ("T1", "T3", "Q4"):
            with self.subTest(key=key):
                orch, aid, b = self.run_one(key)
                p = b["explanation_parts"]["provenance"]
                self.assertEqual((p["generated"], p["verified"], p["rejected"], p["whole_passed"]), (5, p["shown_as_written"], 5 - p["verified"], False))
                self.assertGreater(p["shown_as_written"], 0)
                text = b["final_report_md"]
                self.assertEqual((text.count("(AI model)"), text.count("(fixed text)")), (p["shown_as_written"], p["fixed_text"]))
                self.assertNotRegex(text, r"durations? (?:results? )?(?:are|is) stable")
                self.assertTrue(all(r["ok"] is not False for r in check(json.loads(json.dumps(b)))))

    def test_changing_who_wrote_what_is_noticed(self):
        _, _, b = self.run_one("T1")
        b = json.loads(json.dumps(b))
        sec = next(s for s in b["explanation_parts"]["provenance"]["sections"] if s["status"] == "replaced")
        sec["status"] = "kept"
        self.assertTrue(any(r["ok"] is False for r in check(b)))
        _, _, b = self.run_one("T1")
        b = json.loads(json.dumps(b))
        b["final_report_md"] = b["final_report_md"].replace("(fixed text)", "(AI model)")
        self.assertTrue(any(r["ok"] is False for r in check(b)))


if __name__ == "__main__":
    unittest.main()
