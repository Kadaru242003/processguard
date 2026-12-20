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
SCHEMA = HERE.parents[1] / "docs" / "import_format.schema.json"   # the metric registry's ids and units, as data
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
    matrix = {s: ["PASS" if OPS[op](cell(s)[m], float(t)) else "FAIL" for m, op, t in spec["constraints"]]
              for s in scen}
    passing = [s for s in scen if all(OPS[op](cell(s)[m], float(t)) for m, op, t in spec["constraints"])]
    other = "B" if key == "A" else "A"
    unstable = sorted({s for s in scen for m, op, t in spec["constraints"]
                       if OPS[op](cell(s)[m], float(t)) != OPS[op](data["values"][f"{s}/{other}"][m], float(t))})
    if not passing:
        return {"cls": "INFEASIBLE", "feasible_set": [], "best": None, "tied": [], "changes_with_timestep": unstable, "matrix": matrix}
    if len(passing) == 1:
        return {"cls": "FEASIBLE_UNIQUE", "feasible_set": passing, "best": passing[0], "tied": [],
                "changes_with_timestep": unstable, "matrix": matrix}
    if not obj:
        return {"cls": "FEASIBLE_NO_OBJECTIVE", "feasible_set": passing, "best": None, "tied": [],
                "changes_with_timestep": unstable, "matrix": matrix}
    win, tied = rank({s: cell(s)[obj] for s in passing}, obj, passing)
    return {"cls": "FEASIBLE_BEST" if win else "FEASIBLE_TIE", "feasible_set": passing, "best": win, "tied": tied,
            "changes_with_timestep": unstable, "matrix": matrix}


def facts() -> list[tuple[str, str, bool]]:
    """Facts the declines and questions-back rest on, read from the files and the registry's data, never from
    ProcessGuard's answer code. Each is (item, statement, holds)."""
    reg = json.loads(SCHEMA.read_text())["properties"]["units"]["properties"]
    reg_units = {m: v["const"] for m, v in reg.items()}
    up = {k: json.loads((HERE / "uploads" / f).read_text()) for k, f in
          (("four", "sweep_four_levels.json"), ("five", "sweep_five_levels.json"))}
    ids = {k: [s["id"] for s in d["scenarios"]] for k, d in up.items()}
    units = {k: set(d["units"]) for k, d in up.items()}
    energy = sorted(m for m, u in reg_units.items() if u == "kWh/d")
    return [
        ("C26", "the four-level file holds no viol_days_BOD5", "viol_days_BOD5" not in units["four"]),
        ("C34", "S075 and S125 are not ids in the five-level file", not {"S075", "S125"} & set(ids["five"])),
        ("C38", "S075, S100 and S125 are not ids in the four-level file", not {"S075", "S100", "S125"} & set(ids["four"])),
        ("C41/C42", "p95_SNH is a registered metric (g/m3) distinct from fw_mean_SNH",
         reg_units.get("p95_SNH") == "g/m3" and "fw_mean_SNH" in reg_units),
        ("C41/C42", "neither file holds any 95th percentile metric",
         not any(m.startswith("p95_") for k in units for m in units[k])),
        ("C43", "R95 is not an id in the four-level file (R095 is)", "R95" not in ids["four"] and "R095" in ids["four"]),
        ("C44", f"the registry has more than one energy quantity in kWh/d: {', '.join(energy)}", len(energy) > 1),
        ("C45", "no registered unit is money; OCI is 'dimensionless'",
         reg_units.get("OCI") == "dimensionless" and not any(t in u for u in reg_units.values()
                                                             for t in ("USD", "$", "EUR", "currency"))),
        ("C47", "no level between R095 and R110 is in the four-level file",
         not any(95 < int(i[1:]) < 110 for i in ids["four"])),
        ("C48", "no registered metric uses kg/m3, and fw_mean_SNH uses g/m3",
         "kg/m3" not in reg_units.values() and reg_units.get("fw_mean_SNH") == "g/m3"),
        ("C49", "no registered metric is nitrous oxide",
         not any(t in m.lower() for m in reg_units for t in ("n2o", "nitrous"))),
    ]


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
    fs = facts()
    bad = [f for f in fs if not f[2]]
    if bad:
        raise SystemExit(f"a fact an expectation rests on does not hold: {bad}")
    out["_facts"] = [{"item": i, "fact": t} for i, t, _ in fs]
    (HERE / "expected.json").write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
    for i, t, _ in fs:
        print(f"fact {i}: {t}")
    for it in qs["items"]:
        e = out[it["id"]].get("0")
        if e:
            print(f"{it['id']}  {e['cls']:22} pass={','.join(e['feasible_set']) or '-':18} best={e['best'] or '-':5} "
                  f"tied={','.join(e['tied']) or '-':10} timestep-changes={','.join(e.get('changes_with_timestep', [])) or '-'}")
        else:
            print(f"{it['id']}  {it['accept'][0]['state']}")
        if e and e.get("matrix") and it.get("checks", {}).get("constraint_matrix"):
            print(f"      verdicts {e['matrix']}")
        if e and e.get("order"):
            chain = " < ".join(f"{s} {e['values'][s]:.3f}" for s in e["order"])
            print(f"      order {chain}  adjacent gaps material: {e['gaps_material']}")


if __name__ == "__main__":
    main()
