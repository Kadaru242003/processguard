"""Offline replay (no network, $0): the DeepSeek interpret answers recorded on the user's Mac at adb28ed are fed
through the current code. Explanations use the offline mock. An estimate only, not a model run."""
import importlib.util, json, sys
from pathlib import Path
import os; ROOT = Path(os.environ.get("PGROOT", Path(__file__).resolve().parents[2])); sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location("run_fresh", ROOT / "evals/byo2/run_fresh.py")
rf = importlib.util.module_from_spec(spec); spec.loader.exec_module(rf)
spec = importlib.util.spec_from_file_location("dev_check", Path(__file__).resolve().parent / "dev_check.py")
dc = importlib.util.module_from_spec(spec); spec.loader.exec_module(dc)     # confirms the scenarios each item means
from processguard.providers import MockProvider
from processguard.llm_contract import adapt_interpretation, ContractError
from processguard.providers import LLMError
rec = {x["id"]: x for x in json.load(open(sys.argv[1]))["runs"]}

class Replay(MockProvider):
    name, model = "replay", "deepseek-recorded-adb28ed"
    def __init__(self, calls): self.calls, self.i = [c for c in calls if c["stage"] == "interpret" and c["response_text"]], 0
    def generate_structured(self, stage, system, messages, json_schema=None, timeout_s=30, temperature=0):
        if stage == "interpret":
            c = self.calls[min(self.i, len(self.calls) - 1)]; self.i += 1
            return {"raw_text": c["response_text"], "input_tokens": 0, "output_tokens": 0}
        return super().generate_structured(stage, system, messages, json_schema, timeout_s, temperature)
    def adapt(self, stage, obj, payload):
        if stage != "interpret": return obj
        try: return adapt_interpretation(obj, payload["text"], "replay deepseek")
        except ContractError as e: raise LLMError("LLM_SCHEMA_INVALID", str(e)[:300]) from None

items = json.loads((rf.SET / "dev.json").read_text())["items"]
runs, scored = [], []
for it in items:
    r = dc.run_item(it, Replay(rec[it["id"]]["llm_calls"]), {}); s = rf.score(it, r); runs.append(r); scored.append(s)
m = rf.aggregate(scored)
json.dump({"metrics": m, "scored": scored, "runs": runs}, open(sys.argv[2], "w"), indent=1, default=str)
print(json.dumps({k: m[k] for k in ("behavior_correct", "full_correct_auto_only", "false_refusal_on_answer_items", "false_acceptance")}))
print("hard-zero", {k: v for k, v in m["hard_zero"].items() if v})
