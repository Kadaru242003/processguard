#!/usr/bin/env python3
"""Every statement the explanation verifier was attacked with, what was expected and what it does.

    python3 tools/verifier_statement_table.py            print the totals
    python3 tools/verifier_statement_table.py --write    write docs/verifier_statements_table.json
    python3 tools/verifier_statement_table.py --check    exit 1 if the stored table is not what this code gives

One row is one statement tried on one question. A statement may be tried on several questions, and may stand in two sets, so the
totals give rows and different statements separately; "different" ignores case and punctuation. No model is called.

The statements were written by the implementation agent that also wrote the checks. They are regression tests and no independent
validation: they show that known gaps are closed, and not how often a new sentence would get through.
"""
from __future__ import annotations

import copy
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from processguard.analysis import run_analysis  # noqa: E402
from processguard.catalog import Catalog  # noqa: E402
from processguard.explain import explain_payload, template_explanation  # noqa: E402
from processguard.interpret import grammar_interpret  # noqa: E402
from processguard.validator import validate  # noqa: E402
from processguard.verifier import verify  # noqa: E402

FIXTURE = ROOT / "tests/fixtures/verifier_statements.json"
TABLE = ROOT / "docs/verifier_statements_table.json"
D = "ammonia (SNH) violation duration"
QUESTIONS = {
    "limit_30": "Which scenario uses the least blower power while keeping ammonia violations under 30 days?",
    "limit_35": "Keep ammonia violations under 35 days with the lowest aeration energy.",
    "limit_35_no_goal": "Which scenarios keep ammonia violations under 35 days?",
    "no_limit_goal": "Which scenario has the lowest aeration energy?",
    "no_limit_compare": "Compare S075, S100 and S125.",
    "no_limit_bod5": "Which scenario has the lowest BOD5 violation duration?",
}
WITH, WITHOUT = tuple(QUESTIONS)[:3], tuple(QUESTIONS)[3:]
SETS = {  # name: (statements are true?, what they are)
    "false_first_22": (False, "first round: sameness and change across configurations"),
    "false_second_34": (False, "second round, same subject"),
    "false_third_118": (False, "third round, same subject"),
    "false_best": (False, "a scenario called best that is not the answer: 21 patterns with different scenarios"),
    "false_best_reason": (False, "the answer called best, for a false reason or in configurations in which it fails"),
    "false_no_limit": (False, "a pass, a fail or a limit, although the question set none"),
    "false_with_limit": (False, "a wrong pass or fail where a limit exists, mostly in unusual verbs"),
    "true": (True, "true statements with the words stable, consistent, same, all, change"),
    "true_best": (True, "the answer called best, same patterns"),
    "true_no_limit": (True, "that no limit was set, and other true statements for such a question"),
    "true_with_limit": (True, "a right pass or fail where a limit exists"),
}


class Verifier:
    def __init__(self):
        self.cat, self.ctx = Catalog.load(), {}
        for k, q in QUESTIONS.items():
            r = validate(self.cat, grammar_interpret(q), q).request
            a = run_analysis(self.cat, r)
            rows = [c.claim_id for c in a.claims if c.type in ("constraint_result", "sensitivity")] or [c.claim_id for c in a.claims]
            self.ctx[k] = (r, a, template_explanation(explain_payload(self.cat, r, a.outcome, a.claims, 1, [])), rows,
                           next((c.claim_id for c in a.claims if c.type == "sensitivity"), None))

    def codes(self, key, text):
        """The fixed explanation with this statement added to the robustness section: the reasons it is refused, or [] when it is
        accepted with every pass and fail row cited or with none. None: the statement uses a value this question does not have."""
        r, a, base, rows, x = self.ctx[key]
        if "{{X" in text and not x:
            return None
        text = text.replace("{D}", D).replace("{{X", "{{" + str(x))
        first = None
        for refs in (rows, []):
            e = copy.deepcopy(base)
            sec = next((s for s in e["sections"] if s["id"] == "robustness"), None)
            if sec is None:
                sec = {"id": "robustness", "segments": []}
                e["sections"].append(sec)
            sec["segments"].append({"text": text, "claim_refs": refs})
            got = sorted(set(verify(e, a.claims, a.outcome, r, self.cat).codes))
            if not got:
                return []
            first = first or got
        return first


def questions_for(name, x):
    if name.endswith("no_limit"):
        return WITHOUT[:1] if isinstance(x, dict) and x.get("needs_goal") else WITHOUT
    if isinstance(x, str):
        return WITH
    keys = [f"limit_{k}" for k in x["limits"]]
    return keys + ["limit_35_no_goal"] * bool(x.get("also_without_goal"))


def same(text):
    return " ".join(re.findall(r"\w+", text.replace("{D}", D).lower()))


def build():
    v, data, rows, seen = Verifier(), json.loads(FIXTURE.read_text()), [], {}
    for name, (truth, _) in SETS.items():
        for n, x in enumerate(data[name], 1):
            text = x if isinstance(x, str) else x["text"]
            first = seen.setdefault(same(text), f"{name}/{n}")
            for key in questions_for(name, x):
                codes = v.codes(key, text)
                if codes is None:
                    continue
                want, got = "accepted" if truth else "refused", "refused" if codes else "accepted"
                rows.append({"id": f"{name}/{n}/{key}", "set": name, "statement": text.replace("{D}", D), "question": key,
                             "classification": "true" if truth else "false", "expected": want, "actual": got, "as_expected": want == got,
                             "reasons": codes, "same_statement_as": first if first != f"{name}/{n}" else None})
    per = {}
    for name, (truth, what) in SETS.items():
        mine = [r for r in rows if r["set"] == name]
        others = {same(r["statement"]) for r in rows if r["set"] != name and r["classification"] == ("true" if truth else "false")}
        texts = {same(r["statement"]) for r in mine}
        per[name] = {"what": what, "classification": "true" if truth else "false", "listed": len(data[name]), "different_statements": len(texts),
                     "also_in_another_set_of_this_kind": len(texts & others), "checks": len(mine), "not_as_expected": sum(not r["as_expected"] for r in mine),
                     "statements_not_as_expected": sorted({r["statement"] for r in mine if not r["as_expected"]})}
    total = {}
    for kind in ("false", "true"):
        mine = [r for r in rows if r["classification"] == kind]
        total[kind] = {"different_statements": len({same(r["statement"]) for r in mine}),
                       "different_statement_and_question": len({(same(r["statement"]), r["question"]) for r in mine}),
                       "checks": len(mine), "not_as_expected": sum(not r["as_expected"] for r in mine)}
    return {"about": "Written by the implementation agent that also wrote the checks. Regression tests, not independent validation. No model was "
                     "called. Made by tools/verifier_statement_table.py.",
            "questions": QUESTIONS, "sets": per, "totals": total, "rows": rows}


def dumped(t):
    head = json.dumps({k: v for k, v in t.items() if k != "rows"}, indent=1, ensure_ascii=False)[:-2]
    return head + ',\n "rows": [\n' + ",\n".join("  " + json.dumps(r, ensure_ascii=False) for r in t["rows"]) + "\n ]\n}\n"


def main(argv):
    t = build()
    if "--write" in argv:
        TABLE.write_text(dumped(t))
    for name, s in t["sets"].items():
        print(f"{name:18} {s['different_statements']:4} statements ({s['also_in_another_set_of_this_kind']} in another set) {s['checks']:4} checks "
              f"{s['not_as_expected']:3} not as expected")
        for x in s["statements_not_as_expected"]:
            print("     ", x)
    for kind, s in t["totals"].items():
        print(f"all {kind:5}: {s['different_statements']} different statements, {s['checks']} checks, {s['not_as_expected']} not as expected")
    if "--check" in argv and TABLE.read_text() != dumped(t):
        print("the stored table is not what this code gives")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
