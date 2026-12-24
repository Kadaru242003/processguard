"""tools/verify_bundle.py: anyone can re-check a downloaded answer offline, and any edit to it is caught."""
import copy
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import _m2
from _support import ROOT, catalog
from test_m2_faults import run as run_faulty

sys.path.insert(0, str(ROOT / "tools"))
import verify_bundle  # noqa: E402

QUESTIONS = {
    "feasible": "Which scenario uses the least blower power while keeping ammonia violations under 30 days?",
    "infeasible": "Keep ammonia violations under 1 day and minimize aeration electricity.",
    "declined": "What happens at 1.10x aeration?",
    "partly_unsupported": "Which scenario keeps phosphorus under 1 mg/L?",
}


def failed(rows):
    return [r["name"] for r in rows if r["ok"] is False]


class VerifyBundle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cat = catalog()
        store, orch = _m2.mem_orch()
        cls.bundles = {}
        for k, q in QUESTIONS.items():
            aid = _m2.run_text(orch, q)
            cls.bundles[k] = (orch.bundle(aid), store.get(aid)["bundle_sha256"])
        fstore, faid, forch = run_faulty({"explain": ["free_number"]})
        cls.fallback = forch.bundle(faid)

    def check(self, b, **kw):
        return verify_bundle.check(b, cat=self.cat, **kw)

    def test_untouched_bundles_pass_every_check(self):
        for k, (b, _) in self.bundles.items():
            rows = self.check(b)
            self.assertEqual(failed(rows), [], k)
            self.assertIn("Recompute", [r["name"] for r in rows], k)
        states = {k: b["state"] for k, (b, _) in self.bundles.items()}
        self.assertEqual(states["declined"], "REJECTED_UNSUPPORTED")
        self.assertEqual(self.bundles["feasible"][0]["outcome"]["cls"], "FEASIBLE_UNIQUE")

    def test_withheld_explanation_passes_as_withheld(self):
        self.assertEqual(self.fallback["state"], "COMPLETED_FALLBACK")
        rows = self.check(self.fallback)
        self.assertEqual(failed(rows), [])
        self.assertIn("withheld", next(r for r in rows if r["name"] == "Explanation")["detail"])

    def test_hash_prefix_matches_the_server_and_rejects_others(self):
        b, stored = self.bundles["feasible"]
        h = verify_bundle.bundle_sha256(b)
        self.assertEqual(h, stored)
        self.assertEqual(failed(self.check(b, expect=h[:8])), [])
        self.assertEqual(failed(self.check(b, expect="deadbeef")), ["Bundle hash"])

    def tampered(self, mutate, key="feasible"):
        b = copy.deepcopy(self.bundles[key][0])
        mutate(b)
        return failed(self.check(b))

    def test_every_kind_of_edit_is_caught(self):
        def claim_value(b):
            c = next(c for c in b["claims"] if c["type"] == "metric_value")
            c["value"] += 1
        self.assertIn("Source values", self.tampered(claim_value))
        self.assertIn("Recompute", self.tampered(claim_value))

        self.assertEqual(self.tampered(lambda b: b["outcome"].__setitem__("best", "S075")), ["Recompute"])
        self.assertEqual(self.tampered(lambda b: b["claims"].pop()), ["Recompute"])
        self.assertEqual(self.tampered(lambda b: b.__setitem__("deterministic_report_md",
                                                                b["deterministic_report_md"] + " ")), ["Report"])
        self.assertEqual(self.tampered(lambda b: b.__setitem__("final_report_md",
                                                                b["final_report_md"].replace("S125", "S075", 1))),
                         ["Explanation"])
        self.assertEqual(self.tampered(lambda b: b.__setitem__("catalog_sha256", "0" * 64)), ["Evidence"])

        def free_number(b):
            seg = b["explanation"]["sections"][0]["segments"][-1]
            seg["text"] = seg["text"] + " It saves 37% of the energy."
        self.assertEqual(self.tampered(free_number), ["Explanation"])

        def answer_swap(b):  # a different answer with a consistent report still fails recompute
            b["request"]["constraints"][0]["value"] = 0.5
        self.assertIn("Recompute", self.tampered(answer_swap))

    def test_missing_fields_fail_cleanly(self):
        b = copy.deepcopy(self.bundles["feasible"][0])
        del b["claims"]
        self.assertEqual(failed(self.check(b)), ["Bundle shape"])

    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as d:
            good = Path(d, "good.json")
            good.write_text(json.dumps(self.bundles["feasible"][0]))
            bad = Path(d, "bad.json")
            t = copy.deepcopy(self.bundles["feasible"][0])
            t["outcome"]["best"] = "S075"
            bad.write_text(json.dumps(t))
            junk = Path(d, "junk.json")
            junk.write_text("not json")
            out = io.StringIO()
            with redirect_stdout(out), redirect_stderr(io.StringIO()):
                # Dec 24 (audit): 0 now needs the hash too; without one a consistent file is "not authenticated", never a success
                self.assertEqual(verify_bundle.main([str(good), "--expect", self.bundles["feasible"][1][:8]]), 0)
                self.assertEqual(verify_bundle.main([str(good), "--expect", self.bundles["feasible"][1]]), 0)
                self.assertEqual(verify_bundle.main([str(bad), "--json"]), 1)
                self.assertEqual(verify_bundle.main([str(junk)]), 2)
            self.assertIn("Every check passed", out.getvalue())
            self.assertIn('"ok": false', out.getvalue())
            for args, code in (([], 3), (["--expect", "deadbeef"], 1), (["--expect", "8b7"], 2), (["--expect", ""], 2), (["--expect", "not a hash"], 2)):
                out = io.StringIO()
                with redirect_stdout(out), redirect_stderr(io.StringIO()):
                    self.assertEqual(verify_bundle.main([str(good), *args]), code, args)
                self.assertNotIn("Every check passed", out.getvalue())
            out = io.StringIO()
            with redirect_stdout(out):
                verify_bundle.main([str(good), "--json"])
            j = json.loads(out.getvalue())
            self.assertEqual((j["ok"], j["internally_consistent"], j["authenticity"]), (False, True, "not_verified"))
            out = io.StringIO()
            with redirect_stdout(out):
                verify_bundle.main([str(good)])
            self.assertIn("NOT AUTHENTICATED", out.getvalue())

    def test_a_consistent_forgery_is_told_from_the_original_only_by_the_hash(self):
        """A whole other answer made with this same code, put under the first one's id, is consistent. It must not be called authentic."""
        first, h = self.bundles["feasible"]
        forged = {**copy.deepcopy(self.bundles["infeasible"][0]), "analysis_id": first["analysis_id"]}
        for b in (forged, {**copy.deepcopy(first), "model": "another-model", "provider": "another"}):
            rows = self.check(b)
            self.assertEqual((failed(rows), verify_bundle.authenticity(rows)), ([], "not_verified"))
            rows = self.check(b, expect=h[:8])
            self.assertEqual((failed(rows), verify_bundle.authenticity(rows)), (["Bundle hash"], "mismatch"))
        self.assertEqual(verify_bundle.authenticity(self.check(first, expect=h)), "verified")

    def test_every_missing_field_and_wrong_kind_fails_without_a_traceback(self):
        for field in verify_bundle.REQUIRED:
            with self.subTest(field):
                b = copy.deepcopy(self.bundles["feasible"][0])
                del b[field]
                self.assertEqual(failed(self.check(b)), ["Bundle shape"])
            if field == "analysis_id":
                continue
            for wrong in (17, [], "x", {"a": 1}, None):
                with self.subTest(field, wrong=wrong):
                    b = copy.deepcopy(self.bundles["feasible"][0])
                    b[field] = wrong
                    self.assertTrue([r for r in self.check(b) if r["ok"] is False])
        for whole in ([], 3, "x", None):
            self.assertEqual(failed(self.check(whole)), ["Bundle shape"])

    def test_words_added_to_a_withheld_explanation_are_caught(self):
        b = copy.deepcopy(self.fallback)
        self.assertTrue(all(r["ok"] is not False for r in self.check(b)))
        for more in ("S075 is approved as safe for your real plant.", "\n\nThe model explanation was withheld. S075 is best.\n"):
            for parts in (b.get("explanation_parts"), None):
                self.assertIn(False, [r["ok"] for r in self.check({**b, "explanation_parts": parts, "final_report_md": b["final_report_md"] + more})])
        self.assertIn(False, [r["ok"] for r in self.check({**b, "explanation_parts": None, "final_report_md": b["deterministic_report_md"] + "The model explanation was withheld. S075 is safe."})])

    def test_a_finished_state_without_a_request_fails(self):
        empty = {**self.fallback, **{k: None for k in ("request", "outcome", "explanation", "final_report_md", "deterministic_report_md", "explanation_parts")}, "claims": [], "state": "COMPLETED"}
        self.assertIn(False, [r["ok"] for r in self.check(empty)])

    def test_a_forged_manifest_is_caught(self):
        b = copy.deepcopy(self.bundles["feasible"][0])
        for c in b["claims"]:
            if c.get("source_sha256"):
                c["source_sha256"] = "0" * 64
        self.assertIn("Source values", failed(self.check(b)))


if __name__ == "__main__":
    unittest.main()
