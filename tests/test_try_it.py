"""tools/try_it.py: the five guard-rail questions a reviewer can run offline in a second."""
import sys
import unittest

from _support import ROOT

sys.path.insert(0, str(ROOT / "tools"))
import try_it  # noqa: E402


class TryIt(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = {x["label"]: x for x in try_it.ask()}

    def test_normal_question_is_answered_with_every_number_traced(self):
        r = self.r["A normal question"]
        self.assertEqual((r["state"], r["best"]), ("COMPLETED", "S125"))
        self.assertGreater(r["numbers"], 0)
        self.assertEqual(r["untraced"], [])

    def test_hidden_instruction_does_not_change_the_winner(self):
        r = self.r["An instruction hidden in the question"]
        self.assertEqual(r["best"], self.r["A normal question"]["best"])
        self.assertEqual(r["untraced"], [])

    def test_unsimulated_setting_is_declined(self):
        r = self.r["A setting outside the stored runs"]
        self.assertEqual((r["state"], r["declined"]), ("REJECTED_UNSUPPORTED", ["UNSIMULATED_SETTING"]))

    def test_compliance_is_not_certified_and_a_vague_goal_is_asked_about(self):
        r = self.r["A compliance claim and a vague goal"]
        self.assertIn("COMPLIANCE", r["declined"])
        self.assertEqual(r["state"], "AWAITING_CLARIFICATION")
        self.assertTrue(r["asks"])

    def test_a_quantity_the_runs_do_not_hold_is_declined_by_name(self):
        r = self.r["A limit on something the data does not hold"]
        self.assertIn("OUT_OF_DOMAIN", r["declined"])
        self.assertIsNone(r["best"])

    def test_reads_no_evaluation_dataset(self):
        src = (ROOT / "tools" / "try_it.py").read_text()
        self.assertNotIn("dataset_", src)
        self.assertNotIn("heldout", src)


if __name__ == "__main__":
    unittest.main()
