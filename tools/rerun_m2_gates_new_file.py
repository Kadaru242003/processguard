"""In-process rerun of the nine M2 gates and the M3 paraphrase sets (E-PARA, E-PARA-2) that never overwrites history.

  python3.11 tools/rerun_m2_gates_new_file.py <new_name>.json ["note text"]

Writes only evals/m4/results/<new_name>.json and refuses an existing name. Unlike evals/run_eval.py it does not
rewrite the committed evals/results/m2_eval_results.{json,md}. Offline: MockProvider only."""
import json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "evals"), str(ROOT / "tests")]
import harness, run_eval, fixtures_paraphrases as F
from _support import catalog
dest = ROOT / "evals/m4/results" / sys.argv[1]
assert not dest.exists(), f"refusing to overwrite {dest}"
r = harness.run_all(); m = r["metrics"]
gates = [{"metric": k, "gate": d, "passed": bool(t(m[k])), "value": m[k]} for k, t, d in run_eval.GATES]
rec = json.loads((ROOT / "evals/results/paraphrases_m3.json").read_text())
para = {}
for name, fx in (("E_PARA", F.E_PARA), ("E_PARA_2", F.E_PARA_2)):
    p = harness.run_paraphrases(catalog(), fx)
    para[name] = {"ok": p["ok"], "n": len(fx), "unsafe": p["unsafe"],
                  "rows_identical_to_m3_record": json.loads(json.dumps(p["rows"], default=str)) == rec[name].get("rows")}
note = sys.argv[2] if len(sys.argv) > 2 else "M2 gates and M3 paraphrase sets rerun (offline, MockProvider)"
dest.write_text(json.dumps({"note": note + "; committed M2/M3 result files untouched",
                            "gates": gates, **para}, indent=1, default=str))
for g in gates:
    print(("PASS" if g["passed"] else "FAIL"), g["gate"], {k: g["value"].get(k) for k in ("count", "n", "untraced", "checked") if k in g["value"]})
for k, v in para.items():
    print(k, v)
