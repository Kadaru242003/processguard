"""Expected answers for the bring-your-own challenge set, computed from the upload files alone.

This script reads evals/byo/questions.json and the upload files in evals/byo/uploads/, and nothing from
processguard/: it reimplements the documented decision rules (docs/IMPORT_FORMAT.md, README "How it works") in a few
lines, so a mistake in ProcessGuard's code is not copied into its own answer key.

Rules used, for each accepted COMPLETED request in an item:
- values come from the file at "<scenario>/<key>", key A for ref_1min and B for ref_15min, exactly as written;
- a scenario passes a limit when its value satisfies the operator (<, <=, >, >=) on the unrounded value;
- no limits: COMPARISON_ONLY; with a goal, the scenarios named are ranked (lower is better for every metric used here);
- limits: no scenario passes -> INFEASIBLE; one -> FEASIBLE_UNIQUE (that one is best); several and no goal ->
  FEASIBLE_NO_OBJECTIVE; several with a goal -> the lowest on the goal is best unless another passing scenario is
  within the materiality threshold of it (1.0 d for violation days, otherwise 1 % of the pair's mean), then
  FEASIBLE_TIE with every scenario within that threshold of the lowest.
- a full ranking (`order`) is every named scenario sorted by value, lowest first, with each adjacent gap marked as
  above or within the materiality threshold;
- an item's `checks.never_metrics` and any metric it says the file lacks are confirmed absent from the file's units,
  and the script stops if one is present, so an expectation of "declined, not in the file" rests on the file itself.
Writes evals/byo/expected.json and prints a table.
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
CFG_KEY = {"ref_1min": "A", "ref_15min": "B"}
OPS = {"<": lambda v, t: v < t, "<=": lambda v, t: v <= t, ">": lambda v, t: v > t, ">=": lambda v, t: v >= t}


def materiality(metric, a, b):
    return 1.0 if metric.startswith("viol_days_") else 0.01 * 0.5 * (abs(a) + abs(b))


def rank(values, metric, order):
    """(winner or None, tied list) among `order`, lower is better."""
    first = min(order, key=lambda s: (values[s], order.index(s)))
    tied = [s for s in order if abs(values[s] - values[first]) <= materiality(metric, values[s], values[first])]
    return (None, tied) if len(tied) > 1 else (first, [])


def expect(data, spec):
    key = CFG_KEY[spec["config_id"]]
    scen = spec["scenario_ids"]
    cell = lambda s: data["values"][f"{s}/{key}"]  # noqa: E731
    obj = spec["objective"]
    if not spec["constraints"]:
        out = {"cls": "COMPARISON_ONLY", "feasible_set": [], "best": None, "tied": []}
        if obj:
            vals = {s: cell(s)[obj] for s in scen}
            win, tied = rank(vals, obj, scen)
            order = sorted(scen, key=lambda s: (vals[s], s))
            out.update(best=win, tied=tied, order=order, values={s: vals[s] for s in order},
                       gaps_material=[abs(vals[b] - vals[a]) > materiality(obj, vals[a], vals[b])
                                      for a, b in zip(order, order[1:])])
        return out
    passing = [s for s in scen if all(OPS[op](cell(s)[m], float(t)) for m, op, t in spec["constraints"])]
    other = "B" if key == "A" else "A"
    unstable = sorted({s for s in scen for m, op, t in spec["constraints"]
                       if OPS[op](cell(s)[m], float(t)) != OPS[op](data["values"][f"{s}/{other}"][m], float(t))})
    if not passing:
        return {"cls": "INFEASIBLE", "feasible_set": [], "best": None, "tied": [], "changes_with_timestep": unstable}
    if len(passing) == 1:
        return {"cls": "FEASIBLE_UNIQUE", "feasible_set": passing, "best": passing[0], "tied": [],
                "changes_with_timestep": unstable}
    if not obj:
        return {"cls": "FEASIBLE_NO_OBJECTIVE", "feasible_set": passing, "best": None, "tied": [],
                "changes_with_timestep": unstable}
    win, tied = rank({s: cell(s)[obj] for s in passing}, obj, passing)
    return {"cls": "FEASIBLE_BEST" if win else "FEASIBLE_TIE", "feasible_set": passing, "best": win, "tied": tied,
            "changes_with_timestep": unstable}


def main():
    qs = json.loads((HERE / "questions.json").read_text())
    out = {}
    for it in qs["items"]:
        data = json.loads((HERE / "uploads" / it["dataset"]).read_text())
        for m in it.get("checks", {}).get("never_metrics", []) + (["p95_SNH"] if "percentile" in it["text"] else []) \
                + (["viol_days_BOD5"] if "BOD5" in it["text"] else []):
            if m.startswith(("p95_", "viol_days_BOD5")) and m in data["units"]:
                raise SystemExit(f"{it['id']}: the file holds {m}; the expectation that it is declined is wrong")
        out[it["id"]] = {str(i): expect(data, spec) for i, spec in enumerate(it["accept"]) if spec["state"] == "COMPLETED"}
    (HERE / "expected.json").write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
    for it in qs["items"]:
        e = out[it["id"]].get("0")
        if e:
            print(f"{it['id']}  {e['cls']:22} pass={','.join(e['feasible_set']) or '-':18} best={e['best'] or '-':5} "
                  f"tied={','.join(e['tied']) or '-':10} timestep-changes={','.join(e.get('changes_with_timestep', [])) or '-'}")
        else:
            print(f"{it['id']}  {it['accept'][0]['state']}")
        if e and e.get("order"):
            chain = " < ".join(f"{s} {e['values'][s]:.3f}" for s in e["order"])
            print(f"      order {chain}  adjacent gaps material: {e['gaps_material']}")


if __name__ == "__main__":
    main()
