"""The scenario ids come from the evidence catalogue, not from typed lists in the grammar, contract and verifier."""
import json
import subprocess
import sys
import unittest

from _support import ROOT

from processguard import interpret, llm_contract, verifier
from processguard.scenario_ids import IDS, ScenarioIds, load


class CurrentCatalogue(unittest.TestCase):
    def test_ids_are_the_catalogue_ids(self):
        data = json.loads((ROOT / "evidence" / "catalog.v1.json").read_text())
        self.assertEqual(IDS.ids, tuple(s["id"] for s in data["scenarios"]))
        self.assertEqual(load().ids, IDS.ids)

    def test_patterns_match_the_hand_written_ones_they_replace(self):
        # The patterns that were typed by hand before Dec 18, character for character, so no answer changes.
        self.assertEqual(IDS.alternation, "S075|S100|S125")
        self.assertEqual(IDS.loose_words, r"\bS0?75\b|\bS100\b|\bS125\b")
        self.assertEqual(IDS.exact_words, r"\bS075\b|\bS100\b|\bS125\b")
        self.assertEqual(IDS.unknown_id, r"\bS(?!075\b|100\b|125\b|75\b)\d{2,3}\b")
        self.assertEqual(IDS.listed, "S075, S100, S125")
        self.assertEqual(IDS.count_word, "three")
        self.assertEqual(llm_contract.SCENARIOS, ["S075", "S100", "S125"])
        self.assertEqual(llm_contract.SCEN_RX.pattern, r"\bS0?75\b|\bS100\b|\bS125\b")
        self.assertEqual(interpret.SCENARIO_TOKEN.pattern, r"\bS0?75\b|\bS100\b|\bS125\b")
        self.assertEqual(verifier.SCEN.pattern, r"\b(S075|S100|S125)\b")
        self.assertIn(r"\bonly the three\b", verifier.NONSIM.pattern)
        self.assertEqual(interpret.UNSUPPORTED_EXPLANATION["UNSIMULATED_SETTING"],
                         "Not one of the precomputed configurations (S075, S100, S125). No interpolation is performed.")

    def test_canon(self):
        for tok, want in [("S75", "S075"), ("s75", "S075"), ("S075", "S075"), ("s100", "S100"), ("S0125", "S125"),
                          ("S150", "S150")]:
            self.assertEqual(IDS.canon(tok), want, tok)


class AnotherPlant(unittest.TestCase):
    """A catalogue with four scenarios and another prefix needs no code change."""

    def test_patterns_for_other_ids(self):
        ids = ScenarioIds(["P050", "P100", "P150", "P200"])
        self.assertEqual(ids.count_word, "four")
        self.assertEqual(ids.canon("p50"), "P050")
        import re
        loose = re.compile(ids.loose_words, re.I)
        self.assertEqual([m.group(0) for m in loose.finditer("Compare P50, P150 and p200 but not S100")],
                         ["P50", "P150", "p200"])
        unknown = re.compile(ids.unknown_id)
        self.assertTrue(unknown.search("What about P175?"))
        self.assertFalse(unknown.search("What about P150?"))
        self.assertFalse(unknown.search("What about P50?"))

    def test_bad_ids_are_refused(self):
        for bad in ([], ["S100", "S100"], ["100"], ["S-100"]):
            with self.assertRaises(ValueError):
                ScenarioIds(bad)

    def test_stages_pick_up_other_ids(self):
        # A fresh interpreter whose catalogue holds other ids: the grammar, the model contract and the verifier
        # read them, and the old ids are no longer known.
        code = r'''
import json, sys
sys.path.insert(0, sys.argv[1])
import processguard.scenario_ids as s
s.IDS = s.ScenarioIds(["P050", "P100", "P150", "P200"])
from processguard import interpret, llm_contract, verifier
g = interpret.grammar_interpret("Compare only P150 and P200 on aeration energy.")
print(json.dumps({
    "scope": g.get("scenario_ids"),
    "short": interpret.grammar_interpret("Compare P50 and P100 on aeration energy.").get("scenario_ids"),
    "declined": [u["code"] for u in interpret.deterministic_unsupported("What about P175?")],
    "old_declined": [u["code"] for u in interpret.deterministic_unsupported("What about S100?")],
    "enum": llm_contract.SCENARIOS,
    "verifier": [m.group(1) for m in verifier.SCEN.finditer("P150 beats S100 and P200")],
    "nonsim": bool(verifier.NONSIM.search("only the four tested settings")),
}))
'''
        out = subprocess.run([sys.executable, "-c", code, str(ROOT)], capture_output=True, text=True, check=True)
        got = json.loads(out.stdout)
        self.assertEqual(got["scope"], ["P150", "P200"])
        self.assertEqual(got["short"], ["P050", "P100"])
        self.assertEqual(got["declined"], ["UNSIMULATED_SETTING"])
        self.assertEqual(got["old_declined"], [])
        self.assertEqual(got["enum"], ["P050", "P100", "P150", "P200"])
        self.assertEqual(got["verifier"], ["P150", "P200"])
        self.assertTrue(got["nonsim"])


if __name__ == "__main__":
    unittest.main()
