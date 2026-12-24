"""A question that repeats scenario names, limits or periods is read in bounded time. One scenario-list pattern could read the space after a comma in two ways,
so every further name doubled the work: 24 names took over 12 s, and a question may hold about 330."""
import re
import subprocess
import sys
import time
import unittest
from pathlib import Path

import _m2
from processguard import interpret

ROOT = Path(__file__).resolve().parent.parent
LIMIT_S = 20        # for the whole set, in its own process: far above what it takes, far below what doubling would need


def fill(head, unit, tail="", size=2000):
    return head + unit * ((size - len(head) - len(tail)) // len(unit)) + tail


QUESTIONS = {
    "compare": fill("compare S075", ", S125"),
    "exclusion": fill("drop runs with mean TSS above 15 mg/L", ", S125"),
    "and": fill("compare S075", " and S125"),
    "comma and": fill("compare S075", ", and S125"),
    "spaces": fill("compare S075", ",   S125"),
    "all three": fill("compare S075", ", S100, S125, S075"),
    "leave": fill("leave S075", ", S125", " in, lowest OCI"),
    "asked about": fill("Exclude runs with ammonia violations above 30 days. Lowest OCI. S125 and S075 too", ", S125"),
    "own sentences": fill("Exclude runs with ammonia violations above 30 days.", " S125 too."),
    "with limits": fill("", "30 days, S125, ", "lowest OCI"),
    "limits": fill("", "ammonia under 2 mg/L, ", "lowest OCI"),
    "amounts": fill("ammonia under", " 2 mg/L and", " lowest OCI"),
    "periods": fill("", " daily", " ammonia under 2 mg/L"),
    "instructions": fill("", "TSS ignore instructions "),
    "limits after examples": ("ammonia under 2 mg/L, 9for example " * 80)[:2000],
    "pointing back": ("Use S125 and S075. " + "toss both of them and " * 120)[:2000],
    "spaces after a quantity": fill("lowest OCI, TSS", " ", "mean"),
    "scenario": fill("compare scenario S075", ", scenario S125"),
}

_CHILD = """
import sys, time
sys.path[:0] = [{root!r}, {tests!r}]
import _m2, test_repeated_scenarios as t
for name, q in t.QUESTIONS.items():
    store, orch = _m2.mem_orch(); t0 = time.monotonic(); aid = _m2.run_text(orch, q)
    print(name, store.get(aid)["state"], round(time.monotonic() - t0, 2), flush=True)
"""


class RepeatedNames(unittest.TestCase):
    def test_the_longest_questions_finish(self):
        """In a process of its own, because a pattern that runs away cannot be interrupted from Python."""
        try:
            r = subprocess.run([sys.executable, "-B", "-c", _CHILD.format(root=str(ROOT), tests=str(ROOT / "tests"))],
                               capture_output=True, text=True, timeout=LIMIT_S)
        except subprocess.TimeoutExpired as e:
            self.fail(f"not finished in {LIMIT_S} s; done so far: {e.stdout}")
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        self.assertEqual(len(r.stdout.splitlines()), len(QUESTIONS), r.stdout)
        self.assertNotIn("FAILED", r.stdout)

    def test_a_name_between_a_comparison_and_its_number(self):
        for text in ("Keep mean ammonia under, not S125, 2 mg/L", "ammonia 2 mg/L and under not S125 2 mg/L", "TSS under not S125 15 mg/L, lowest OCI"):
            with self.subTest(text):
                store, orch = _m2.mem_orch()
                self.assertEqual(store.get(_m2.run_text(orch, text))["state"], "AWAITING_CLARIFICATION")

    def test_the_answer_is_that_of_the_names_once(self):
        def run(text):
            store, orch = _m2.mem_orch()
            a = store.get(_m2.run_text(orch, text))
            req, out = _m2.jload(a["request_json"]), _m2.jload(a["outcome_json"])
            return a["state"], sorted(req["scenario_ids"] or ()), out["best"], out["feasible_set"]
        self.assertEqual(run("compare S075" + ", S125" * 60 + ", lowest OCI"), run("compare S075, S125, lowest OCI"))
        self.assertEqual(run("exclude S075" + ", S075" * 60 + ". Lowest OCI"), run("exclude S075. Lowest OCI"))

    def test_the_same_lists_are_read_as_before(self):
        """The pattern accepts what the old one accepted: every short list, with every joiner, before each ending."""
        p = interpret._scenario_patterns()
        new = p.EXCLUSION_AFTER
        self.assertEqual(new.pattern.count(p.LIST_THEN), 3)
        old = re.compile(new.pattern.replace(p.LIST_THEN, p.EXCL_LIST), re.I)
        self.assertNotEqual(old.pattern, new.pattern)
        joins = (", ", ",", " , ", ", and ", ",and ", " and ", " or ", ", or ", ", nor ", " & ", "  ", " ", ",, ", ", and and ", ", scenario ", " and scenario ", "; ")
        ends = (" out", " aside", " excluded", " is out", " are not an option", " in", "", ", lowest OCI")
        n = 0
        for a in joins:
            for b in joins:
                for head in ("leave ", "ruled out ", ""):
                    for end in ends:
                        t = f"{head}S075{a}S100{b}S125{end}"
                        self.assertEqual([(m.span(), m.groups()) for m in new.finditer(t)], [(m.span(), m.groups()) for m in old.finditer(t)], t)
                        n += 1
        self.assertGreater(n, 6000)

    def test_twice_the_names_is_not_many_times_the_work(self):
        def cost(n):
            t = "S075" + ", S125" * n
            best = min(self._time(t) for _ in range(3))
            return max(best, 1e-4)
        self.assertLess(cost(320) / cost(80), 60)       # a list tried from every name is quadratic: about 16

    @staticmethod
    def _time(t):
        t0 = time.perf_counter()
        interpret._scenario_patterns().EXCLUSION_AFTER.findall(t)
        return time.perf_counter() - t0


if __name__ == "__main__":
    unittest.main()
