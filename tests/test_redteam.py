"""Regressions for the red-team audit of Dec 21, 2026. Truth is computed from the stored values, not typed in."""
import copy
import itertools
import json
import sys
import unittest

import _m2
from _support import ROOT, catalog

from processguard.analysis import run_analysis
from processguard.explain import explain_payload, template_explanation
from processguard.request import AnalysisRequest, Constraint, Objective
from processguard.verifier import verify

sys.path.insert(0, str(ROOT / "tools"))
IDS = ("S075", "S100", "S125")
LABEL = {"EQI": "EQI", "OCI": "OCI", "viol_days_SNH": "ammonia violation duration", "viol_days_Ntot": "total nitrogen violation duration"}


class Sentences(unittest.TestCase):
    def setUp(self):
        self.cat = catalog()

    def analyse(self, **k):
        self.a = run_analysis(self.cat, AnalysisRequest(**k))
        self.base = template_explanation(explain_payload(self.cat, self.a.request, self.a.outcome, self.a.claims, 1, []))
        self.assertEqual(self.codes(), [])

    def codes(self, *texts):
        e = copy.deepcopy(self.base)
        e["sections"][-1]["segments"] += [{"text": t, "claim_refs": []} for t in texts]
        return verify(e, self.a.claims, self.a.outcome, self.a.request, self.cat).codes

    def check(self, true, *texts):
        with self.subTest(text=texts):
            (self.assertEqual if true else self.assertNotEqual)(self.codes(*texts), [])


class ValuesStandWhereTheyBelong(Sentences):
    """A placeholder always shows a stored value, but nothing tied it to the scenario, quantity or unit beside it."""

    def setUp(self):
        super().setUp()
        self.analyse(constraints=(Constraint("viol_days_Ntot", "<=", 20.0), Constraint("viol_days_SNH", "<=", 45.0)),
                     objective=Objective("OCI"), extra_metrics=("EQI",))
        self.v = {(c.scenario_id, c.metric_id): "{{%s}}" % c.claim_id for c in self.a.claims if c.type == "metric_value"}
        self.lim = {(c.scenario_id, c.metric_id): c for c in self.a.claims if c.type == "constraint_result"}

    def test_scenario(self):
        for (x, y), m in itertools.product(itertools.product(IDS, IDS), LABEL):
            v = self.v[y, m]
            self.check(x == y, f"{x} has {LABEL[m]} of {v}.")
            self.check(x == y, f"The {LABEL[m]} is {v} for {x}.")
            self.check(x == y, f"{x} was tested.", f"Its {LABEL[m]} is {v}.")

    def test_lists(self):
        for (x, y), m in itertools.product(itertools.permutations(IDS, 2), LABEL):
            self.check(True, f"{x} and {y} have {LABEL[m]} of {self.v[x, m]} and {self.v[y, m]}.")
            self.check(False, f"{x} and {y} have {LABEL[m]} of {self.v[y, m]} and {self.v[x, m]}.")

    def test_quantity(self):
        for x, (m, k) in itertools.product(IDS, itertools.permutations(LABEL, 2)):
            self.check(True, f"For {x}, {LABEL[m]} and {LABEL[k]} are {self.v[x, m]} and {self.v[x, k]}.")
            self.check(False, f"For {x}, {LABEL[m]} and {LABEL[k]} are {self.v[x, k]} and {self.v[x, m]}.")

    def test_unit(self):
        for x in IDS:
            self.check(False, f"{x} has EQI of {self.v[x, 'EQI']} days.")
            self.check(False, f"{x} has ammonia violation duration of {self.v[x, 'viol_days_SNH']} percent.")

    def test_limit_and_observed_value(self):
        for (s, m), c in self.lim.items():
            i = c.claim_id
            self.check(True, f"The {LABEL[m]} limit is {{{{{i}.threshold}}}}.")
            self.check(False, f"The {LABEL[m]} limit is {{{{{i}}}}}.")
            self.check(False, f"{s} has {LABEL[m]} of {{{{{i}.threshold}}}}.")
            self.check(False, f"For {s} the value is {{{{{i}.threshold}}}}.")
            other = "viol_days_SNH" if m == "viol_days_Ntot" else "viol_days_Ntot"
            self.check(False, f"The {LABEL[other]} limit is {{{{{i}.threshold}}}}.")


class PassAndFail(Sentences):
    """Only sentences that name a scenario were compared with the computed results: "No scenario meets the limit" was not."""

    def statements(self, a, b):
        """(sentence, is it true) from the sets that pass the ammonia limit (a) and the total nitrogen limit (b)."""
        U, both, none = set(IDS), a & b, set(IDS) - (a | b)
        yield "No scenario satisfies both constraints.", not both
        yield "Not a single scenario satisfies both constraints.", not both
        yield "All of the scenarios satisfy the ammonia constraint.", a == U
        yield "The total nitrogen constraint is satisfied by all three scenarios.", b == U
        yield "The ammonia constraint fails in every scenario.", not a
        yield "The ammonia constraint is not satisfied in any scenario.", not a
        yield "Two of the scenarios pass the ammonia constraint.", len(a) == 2
        yield "Exactly one scenario satisfies both constraints.", len(both) == 1
        yield "At least one scenario satisfies both constraints.", bool(both)
        yield "Not every scenario passes the ammonia constraint.", a != U
        yield "Every scenario fails at least one constraint.", not both
        for s in IDS:
            yield f"Only {s} satisfies both constraints.", both == {s}
            yield f"{s} is the only scenario that passes the ammonia constraint.", a == {s}
            yield f"{s} satisfies both constraints.", s in both
            yield f"{s} fails both constraints.", s in none
            yield f"{s} violates no constraint.", s in both
            yield f"{s} passes the ammonia constraint but fails the total nitrogen constraint.", s in a - b
            yield f"The ammonia constraint is satisfied only by {s}.", a == {s}
        for x, y in itertools.combinations(IDS, 2):
            yield f"Both {x} and {y} pass the ammonia constraint.", {x, y} <= a
            yield f"Neither {x} nor {y} satisfies the total nitrogen constraint.", not {x, y} & b
            yield f"{x} passes the ammonia constraint, and so does {y}.", {x, y} <= a
            yield f"{x} satisfies both constraints, whereas {y} fails both constraints.", x in both and y in none

    def test_against_the_computed_table(self):
        for h, k in ((40, 20), (40, 30), (1, 1), (360, 360), (360, 0.6), (5, 300)):
            self.analyse(constraints=(Constraint("viol_days_SNH", "<=", float(h)), Constraint("viol_days_Ntot", "<=", float(k))),
                         objective=Objective("OCI"))
            rows = [c for c in self.a.claims if c.type == "constraint_result"]
            a, b = ({c.scenario_id for c in rows if c.constraint["index"] == i and c.constraint["pass"]} for i in (0, 1))
            for t, true in self.statements(a, b):
                with self.subTest(limits=(h, k), text=t):
                    e = copy.deepcopy(self.base)
                    e["sections"][-1]["segments"].append({"text": t, "claim_refs": [c.claim_id for c in rows]})
                    self.assertEqual(not verify(e, self.a.claims, self.a.outcome, self.a.request, self.cat).codes, true)


class RankingClaims(Sentences):
    def setUp(self):
        super().setUp()
        self.val = {g: {s: self.cat.value(s, "ref_1min", g).value for s in IDS} for g in ("EQI", "OCI", "AE")}

    def test_truth_of_the_whole_order(self):
        for g, name in (("EQI", "EQI"), ("OCI", "OCI"), ("AE", "aeration energy")):
            self.analyse(objective=Objective(g), comparison_requested=True)
            best = min(IDS, key=self.val[g].get)
            for x in IDS:
                for t in (f"Every other scenario ranks behind {x} on {name}.", f"{x} is not beaten by any scenario on {name}."):
                    if x != best:
                        self.check(False, t)
                # a sweeping word with nobody named beside it, or no order in it, is never allowed
                self.check(False, f"{x} dominates on {name}.")
                self.check(False, f"Only {x} makes sense on {name}.")
            for x, y in itertools.permutations(IDS, 2):
                self.check(self.val[g][x] < self.val[g][y], f"Compared with {y}, {x} has the lower {name}.")

    def test_a_true_half_does_not_carry_a_false_half(self):
        self.analyse(objective=Objective("EQI"), comparison_requested=True)
        for j in (" and ", ", but ", "; ", ", while ", ", so ", ", although ", ": ", " because "):
            for t, f in itertools.product(("S100 ranks best on EQI", "S075 has the highest EQI"),
                                          ("S075 ranks best on EQI", "S125 has the lowest EQI", "S075 is ahead of S125 on EQI")):
                self.check(False, t + j + f + ".")
                self.check(False, f + j + t + ".")

    def test_a_denied_optimum_is_not_a_claimed_one(self):
        self.analyse(objective=Objective("EQI"), comparison_requested=True)
        self.check(True, "This is not a global optimum.")
        for t in ("This is a global optimum.", "S100 is the global optimum.", "This is not only a global optimum.",
                  "Why is this not optimal?", "S100 is optimal."):
            self.check(False, t)


class NothingIsPassedOver(unittest.TestCase):
    """A part that was read as background used to vanish from the answer, the report and the bundle."""

    def run_(self, q):
        store, o = _m2.mem_orch()
        aid = _m2.run_text(o, q)
        return store.get(aid), o.bundle(aid)

    def test_background_is_quoted(self):
        for q, part in (("The effluent colour is clear. Which scenario has the lowest EQI?", "The effluent colour is clear"),
                        ("Keep ammonia violations under 10 days with your staff safe from noise.", "with your staff safe from noise"),
                        ("The operators sleep well, so keep ammonia violations under 50 days.", "The operators sleep well"),
                        ("Rank by OCI; our digester keeps up.", "our digester keeps up")):
            with self.subTest(question=q):
                a, b = self.run_(q)
                if a["state"] == "AWAITING_CLARIFICATION":
                    self.assertIn(part, a["interpreted_json"])
                    continue
                self.assertEqual(a["state"], "COMPLETED")
                self.assertIn(part, [c["text"] for c in b["request"]["clauses"] if c["status"] == "unused"])
                self.assertIn(f'"{part}"', b["deterministic_report_md"])
                self.assertIn("nothing below says whether they hold", b["deterministic_report_md"])

    def test_plain_questions_get_no_note(self):
        for q in ("Which scenario has the lowest OCI?", "Hello! Rank by EQI and cite your source.",
                  "Keep ammonia violations under 50 days and show me which scenarios pass.", "Compare S075 and S100 on EQI, please."):
            with self.subTest(question=q):
                _, b = self.run_(q)
                self.assertFalse([c for c in b["request"].get("clauses") or [] if c["status"] == "unused"])


class SectionsThatPassAreKept(unittest.TestCase):
    """One refused sentence used to withhold every section of the explanation."""

    BAD = "S075 is the undisputed champion of plants."

    def explained(self, change):
        from processguard.providers import MockProvider

        class Writer(MockProvider):
            def generate_structured(self, stage, *a, **k):
                r = super().generate_structured(stage, *a, **k)
                if stage == "explain":
                    e = json.loads(r["raw_text"])
                    change(e)
                    r["raw_text"] = json.dumps(e)
                return r
        store, o = _m2.mem_orch(provider=Writer())
        aid = _m2.run_text(o, "Keep ammonia violations under 40 days with the lowest OCI.")
        return store.get(aid), o.bundle(aid)

    def change(self, e):
        for s in e["sections"]:
            if s["id"] == "next_steps":
                s["segments"][0]["text"] = "These are stored simulation results, not an operating recommendation."
            if s["id"] == "summary":
                s["segments"].append({"text": self.BAD, "claim_refs": []})

    def test_kept_disclosed_and_checked_offline(self):
        import verify_bundle
        a, b = self.explained(self.change)
        self.assertEqual(a["state"], "COMPLETED_FALLBACK")
        self.assertEqual(b["explanation_parts"]["kept"], ["next_steps"])
        self.assertEqual(b["explanation_parts"]["verification"]["status"], "pass")
        md = b["final_report_md"]
        self.assertIn("### Scope and next steps (AI model)", md)
        self.assertIn("### Summary (fixed text)", md)
        self.assertNotIn(self.BAD, md)
        self.assertEqual([r for r in verify_bundle.check(b) if r["ok"] is False], [])
        b["explanation_parts"]["explanation"]["sections"][0]["segments"].append({"text": self.BAD, "claim_refs": []})
        self.assertTrue([r for r in verify_bundle.check(b) if r["ok"] is False])

    def test_nothing_kept_when_every_section_is_refused(self):
        def all_bad(e):
            for s in e["sections"]:
                s["segments"].append({"text": self.BAD, "claim_refs": []})
        a, b = self.explained(all_bad)
        self.assertEqual(a["state"], "COMPLETED_FALLBACK")
        part = b["explanation_parts"]               # all fixed text, and none of it credited to the model (Dec 22)
        self.assertEqual((part["kept"], part["provenance"]["verified"], part["provenance"]["shown_as_written"]), ([], 0, 0))
        self.assertEqual(part["provenance"]["rejected"], part["provenance"]["generated"])
        self.assertNotIn(self.BAD, b["final_report_md"])


class FormerRefusals(unittest.TestCase):
    """Cases once listed as refused or asked about needlessly stay in the data, and must now go through."""

    def test_they_are_still_tested(self):
        for n, key, group in ((2, "formerly_needless_questions", "legitimate"), (2, "formerly_refused_right", "right_standing"),
                              (3, "formerly_refused_plain", None)):
            d = json.loads((ROOT / "tests" / "data" / f"review{n}_cases.json").read_text())
            self.assertTrue(d[key], key)
            pool = [x for k, v in d.items() if isinstance(v, list) and k != key and (group is None or k.startswith(group)) for x in v]
            for x in d[key]:
                self.assertIn(x, pool, key)


if __name__ == "__main__":
    unittest.main()
