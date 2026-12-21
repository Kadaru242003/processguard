"""Evidence bundles made before and after the Phase 2A report change both re-check offline (Dec 21, 2026).

Code up to commit 9db056b listed every ranking the engine computed in the deterministic report ("all-rankings"). The
current report shows only the requested ranking and carries an invisible marker naming its format. tools/verify_bundle.py
reads the format from the stored report and re-renders it in that format; the two must match byte for byte, and the
check says which format it used. tests/data/bundles_made_by_9db056b.json.gz holds nine bundles made by the 9db056b code
(rules-only reader), so this test checks the old format against real output of that code, not a copy of the new one.
"""
import copy
import gzip
import json
import sys
import unittest

import _m2
from _support import ROOT, catalog

from processguard.analysis import run_analysis
from processguard.explain import render_explanation
from processguard.report import FORMAT_MARKER, LEGACY_FORMAT, REPORT_FORMAT, render_report, report_format_of
from processguard.server.orchestrator import req_from_dict

sys.path.insert(0, str(ROOT / "tools"))
import verify_bundle  # noqa: E402

OLD = json.loads(gzip.decompress((ROOT / "tests" / "data" / "bundles_made_by_9db056b.json.gz").read_bytes()))


def failed(rows):
    return [r["name"] for r in rows if r["ok"] is False]


def report_row(rows):
    return next(r for r in rows if r["name"] == "Report")


class OldBundles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cat = catalog()

    def test_fixture_is_the_old_code_output(self):
        self.assertEqual(OLD["made_by"], "9db056bb902a813d719d5cec3f57cff43b686e88")
        self.assertEqual(len(OLD["bundles"]), 9)
        for k, b in OLD["bundles"].items():
            self.assertNotIn(FORMAT_MARKER, b["deterministic_report_md"], k)
            self.assertEqual(report_format_of(b["deterministic_report_md"]), LEGACY_FORMAT, k)
        self.assertIn("## Rankings among tested scenarios", OLD["bundles"]["lookup"]["deterministic_report_md"])

    def test_every_old_bundle_passes_and_says_which_format(self):
        for k, b in OLD["bundles"].items():
            rows = verify_bundle.check(b, cat=self.cat)
            self.assertEqual(failed(rows), [], k)
            self.assertIn("report format all-rankings", report_row(rows)["detail"], k)

    def test_the_old_format_is_rendered_exactly(self):
        for k, b in OLD["bundles"].items():
            res = run_analysis(self.cat, req_from_dict(b["request"]))
            self.assertEqual(render_report(self.cat, res, LEGACY_FORMAT), b["deterministic_report_md"], k)
            self.assertNotEqual(render_report(self.cat, res), b["deterministic_report_md"], k)

    def test_an_edited_old_report_still_fails(self):
        b = copy.deepcopy(OLD["bundles"]["lookup"])
        b["deterministic_report_md"] = b["deterministic_report_md"].replace("lowest S125", "lowest S075", 1)
        rows = verify_bundle.check(b, cat=self.cat)
        self.assertIn("Report", failed(rows))
        self.assertIn("deterministic report differs", report_row(rows)["detail"])

    def test_an_old_explanation_that_ranks_unasked_is_named_not_passed(self):
        b = copy.deepcopy(OLD["bundles"]["lookup"])
        res = run_analysis(self.cat, req_from_dict(b["request"]))
        seg = b["explanation"]["sections"][-1]["segments"]
        seg.append({"text": "The robustness check could not settle which scenario ranks best on TSS violation duration.",
                    "claim_refs": []})
        b["final_report_md"] = b["deterministic_report_md"] + "\n" + render_explanation(
            b["explanation"], {c.claim_id: c for c in res.claims}, res.outcome.headline, self.cat.raw["catalog_version"])
        rows = verify_bundle.check(b, cat=self.cat)
        self.assertNotIn("Report", failed(rows))
        expl = next(r for r in rows if r["name"] == "Explanation")
        self.assertIs(expl["ok"], False)
        self.assertIn("RANKING_NOT_REQUESTED", expl["detail"])
        self.assertIn("added on Dec 21", expl["detail"])


class NewBundles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cat = catalog()
        store, orch = _m2.mem_orch()
        cls.bundles = {}
        for k in ("lookup", "ranking", "tie", "declined"):
            aid = _m2.run_text(orch, OLD["bundles"][k]["request"]["text"] if OLD["bundles"][k]["request"] else "")
            cls.bundles[k] = orch.bundle(aid)

    def test_new_bundles_carry_the_marker_and_pass_without_a_legacy_note(self):
        for k, b in self.bundles.items():
            self.assertIn(FORMAT_MARKER, b["deterministic_report_md"], k)
            self.assertEqual(report_format_of(b["deterministic_report_md"]), REPORT_FORMAT, k)
            rows = verify_bundle.check(b, cat=self.cat)
            self.assertEqual(failed(rows), [], k)
            self.assertNotIn("all-rankings", report_row(rows)["detail"], k)

    def test_removing_the_marker_does_not_pass_as_the_old_format(self):
        for k in ("lookup", "ranking", "tie"):
            b = copy.deepcopy(self.bundles[k])
            b["deterministic_report_md"] = b["deterministic_report_md"].replace(FORMAT_MARKER + "\n", "")
            rows = verify_bundle.check(b, cat=self.cat)
            self.assertIn("Report", failed(rows), k)

    def test_unknown_format_is_refused(self):
        with self.assertRaises(ValueError):
            render_report(self.cat, run_analysis(self.cat, req_from_dict(self.bundles["ranking"]["request"])), "other")


if __name__ == "__main__":
    unittest.main()
