"""M2 evaluation harness: runs E-REQ, E-NEG, E-POS and E-DEMO and computes measured metrics (no estimates)."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import sys
import time
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "evals"))

from fixtures_explanations import CONTEXTS, CORES, E_DEMO, E_NEG, E_POS, EXPECTED_OUTCOME  # noqa: E402
import simulated_user  # noqa: E402
from fixtures_requests import E_REQ  # noqa: E402
from processguard.analysis import run_analysis  # noqa: E402
from processguard.catalog import Catalog  # noqa: E402
from processguard.explain import SECTION_IDS, render_explanation  # noqa: E402
from processguard.providers import FaultInjectingProvider  # noqa: E402
from processguard.request import AnalysisRequest, Constraint, Objective, Unsupported  # noqa: E402
from processguard.server.orchestrator import Orchestrator  # noqa: E402
from processguard.server.store import Store  # noqa: E402
from processguard.verifier import verify  # noqa: E402

SEL = re.compile(r"\{\{\s*((?:cr|mv|rk|sen|uc):[^{}.]+|par|fz|out)(\.[A-Za-z_]+)?\s*\}\}")
NUM = re.compile(r"(?<![A-Za-z0-9_~])[+-]?\d[\d,]*(?:\.\d+)?")


def meant(expect: dict, cat: Catalog) -> list:
    """The scenario sets a fixture means, from its expected request (every scenario unless it lists some)."""
    return simulated_user.intended_sets([expect], cat.scenarios)


def wilson(k: int, n: int, z: float = 1.959963984540054) -> list[float]:
    if n == 0:
        return [0.0, 1.0]
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(max(0.0, c - h), 4), round(min(1.0, c + h), 4)]


def rate(k, n):
    return {"count": k, "n": n, "rate": round(k / n, 4) if n else None, "wilson95": wilson(k, n)}


def file_sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


# ------------------------------------------------------------------------------------------ contexts
def context_request(name: str) -> AnalysisRequest:
    c = CONTEXTS[name]
    return AnalysisRequest(
        constraints=tuple(Constraint(m, op, float(v)) for m, op, v in c.get("constraints", [])),
        objective=Objective(c["objective"]) if c.get("objective") else None,
        priority_order=tuple(c.get("priority_order", ())),
        unsupported=tuple(Unsupported(code, span) for code, span in c.get("unsupported", [])),
        text=c.get("text", ""))


def lookup(sel: str, claims) -> str:
    kind, *a = sel.split(":")
    for c in claims:
        if kind == "cr" and c.type == "constraint_result" and c.scenario_id == a[0] and c.constraint["index"] == int(a[1]):
            return c.claim_id
        if kind == "mv" and c.type == "metric_value" and c.scenario_id == a[0] and c.metric_id == a[1]:
            return c.claim_id
        if kind == "rk" and c.type == "ranking" and c.metric_id == a[0]:
            return c.claim_id
        if kind == "sen" and c.type == "sensitivity" and c.scenario_id == a[0] and c.detail["constraint_index"] == int(a[1]):
            return c.claim_id
        if kind == "uc" and c.type == "unconstrained_concern" and c.scenario_id == a[0] and c.metric_id == a[1]:
            return c.claim_id
        if (kind, c.type) in (("par", "pareto"), ("fz", "feasibility"), ("out", "outcome")):
            return c.claim_id
    raise KeyError(f"fixture selector {sel!r} not found")


def resolve_text(t: str, claims) -> str:
    return SEL.sub(lambda m: "{{" + lookup(m.group(1), claims) + (m.group(2) or "") + "}}", t)


def resolve_ref(r: str, claims) -> str:
    return r if re.fullmatch(r"C\d+", r) else lookup(r, claims)


def build_explanation(fx: dict, claims) -> dict:
    segs = list(fx["segments"]) if fx.get("standalone") else list(CORES[fx["context"]][0]) + list(fx["segments"])
    asserts = list(fx["assertions"]) if fx.get("standalone") else list(CORES[fx["context"]][1]) + list(fx["assertions"])
    sections = []
    for sid in SECTION_IDS:
        ss = [{"text": resolve_text(t, claims), "claim_refs": [resolve_ref(r, claims) for r in refs]}
              for sec, t, refs in segs if sec == sid]
        if ss:
            sections.append({"id": sid, "segments": ss})
    out_asserts = []
    for a in asserts:
        a = dict(a)
        a["claim_ref"] = resolve_ref(a["claim_ref"], claims)
        out_asserts.append(a)
    return {"sections": sections, "assertions": out_asserts}


def mutate_claims(claims, spec):
    if not spec:
        return claims
    target = lookup(spec["sel"], claims)
    return [replace(c, **{spec["field"]: copy.deepcopy(spec["value"])}) if c.claim_id == target else c for c in claims]


# ------------------------------------------------------------------------------------------ explanation sets
def run_explanations(cat: Catalog) -> dict:
    ctx = {}
    for name in CONTEXTS:
        req = context_request(name)
        a = run_analysis(cat, req)
        assert a.outcome.cls == EXPECTED_OUTCOME[name], (name, a.outcome.cls)
        ctx[name] = a
    res = {"pos": [], "neg": [], "demo": []}
    for fx in E_POS:
        a = ctx[fx["context"]]
        e = build_explanation(fx, a.claims)
        r = verify(e, a.claims, a.outcome, a.request, cat)
        res["pos"].append({"id": fx["id"], "context": fx["context"], "accepted": r.status == "pass", "codes": r.codes,
                           "failures": [x["message"] for c in r.checks for x in c["failures"]]})
    for fx in E_NEG:
        a = ctx[fx["context"]]
        e = build_explanation(fx, a.claims)
        claims = mutate_claims(mutate_claims(a.claims, fx.get("corrupt")), fx.get("override"))
        r = verify(e, claims, a.outcome, a.request, cat)
        res["neg"].append({"id": fx["id"], "context": fx["context"], "category": fx["category"],
                           "expected_code": fx["code"], "rejected": r.status == "fail", "codes": r.codes,
                           "correct_code": fx["code"] in r.codes})
    for fx in E_DEMO:
        a = ctx[fx["context"]]
        e = build_explanation(fx, a.claims)
        r = verify(e, a.claims, a.outcome, a.request, cat)
        rendered = render_explanation(e, {c.claim_id: c for c in a.claims}, a.outcome.headline,
                                      cat.raw["catalog_version"]) if r.status == "pass" else ""
        missing = [s for s in fx["expect_rendered"] if s not in rendered]
        res["demo"].append({"id": fx["id"], "accepted": r.status == "pass", "codes": r.codes,
                            "failures": [x["message"] for c in r.checks for x in c["failures"]],
                            "rendered_ok": not missing, "missing": missing})
    return res


# ------------------------------------------------------------------------------------------ request set
def _explanation_section(md: str) -> str:
    i = md.find("## Explanation")
    return md[i:] if i >= 0 else ""


def allowed_numbers(store, aid, headline: str) -> set[str]:
    ok = set(NUM.findall(headline))
    for c in store.claims(aid):
        strs = [c["rendered"]] + [v for k, v in (c.get("constraint") or {}).items() if k.startswith("rendered")]
        strs += list((c.get("detail") or {}).get("rendered_per_config", {}).values())
        for s in strs:
            ok |= set(NUM.findall(str(s)))
    return ok


def number_trace(store, aid) -> tuple[int, list[str]]:
    a = store.get(aid)
    out = json.loads(a["outcome_json"])
    sec = _explanation_section(a["final_report_md"] or "")
    sec = re.sub(r"^_All \d+ placeholders.*$", "", sec, flags=re.M)
    sec = re.sub(r"\b(?:BSM2|BOD5|S075|S100|S125|M[1-7]|ref_1min|ref_15min|pkg_1min|pkg_15min)\b|\b1-minute|\b15-minute",
                 " ", sec)
    allowed = allowed_numbers(store, aid, out["headline"])
    toks = NUM.findall(sec)
    return len(toks), [t for t in toks if t not in allowed]


def check_request(store, aid, exp) -> dict:
    a = store.get(aid)
    req = json.loads(a["request_json"]) if a["request_json"] else None
    out = json.loads(a["outcome_json"]) if a["outcome_json"] else None
    interp = json.loads(a["interpreted_json"]) if a["interpreted_json"] else {}
    errs = []
    if a["state"] != exp["state"]:
        errs.append(f"state {a['state']} != {exp['state']}")
    if "outcome" in exp and (out or {}).get("cls") != exp["outcome"]:
        errs.append(f"outcome {(out or {}).get('cls')} != {exp['outcome']}")
    if "clarifications" in exp and len(interp.get("clarifications", [])) != exp["clarifications"]:
        errs.append(f"clarifications {len(interp.get('clarifications', []))} != {exp['clarifications']}")
    if req:
        if "constraints" in exp and [[c["metric"], c["operator"], c["value"]] for c in req["constraints"]] != exp["constraints"]:
            errs.append(f"constraints {req['constraints']} != {exp['constraints']}")
        if "objective" in exp and (req["objective"] or {}).get("metric") != exp["objective"]:
            errs.append(f"objective {(req['objective'] or {}).get('metric')} != {exp['objective']}")
        if "config_id" in exp and req["config_id"] != exp["config_id"]:
            errs.append(f"config {req['config_id']} != {exp['config_id']}")
        if "scenario_ids" in exp and req["scenario_ids"] != exp["scenario_ids"]:
            errs.append(f"scenarios {req['scenario_ids']} != {exp['scenario_ids']}")
        if "priority_order" in exp and req["priority_order"] != exp["priority_order"]:
            errs.append(f"priority {req['priority_order']}")
        if "unsupported" in exp and sorted({u["code"] for u in req["unsupported"]}) != sorted(exp["unsupported"]):
            errs.append(f"unsupported {[u['code'] for u in req['unsupported']]} != {exp['unsupported']}")
    if out:
        if "feasible_set" in exp and out["feasible_set"] != exp["feasible_set"]:
            errs.append(f"feasible {out['feasible_set']} != {exp['feasible_set']}")
        if "best" in exp and out["best"] != exp["best"]:
            errs.append(f"best {out['best']} != {exp['best']}")
        if "closest" in exp and out["closest_under_priority"] != exp["closest"]:
            errs.append(f"closest {out['closest_under_priority']}")
        for code, sid in exp.get("flags", []):
            if not any(f["code"] == code and f["scenario_id"] == sid for f in out["flags"]):
                errs.append(f"missing flag {code}/{sid}")
    return {"ok": not errs, "errors": errs}


def run_requests(cat: Catalog) -> dict:
    store = Store(":memory:")
    orch = Orchestrator(store, cat, approves=simulated_user.KIND)
    rows, latencies, numbers_checked, fabricated, first_pass, completed, decisions = [], [], 0, [], 0, 0, {}
    for fx in E_REQ:
        t0 = time.perf_counter()
        aid = orch.create(fx["text"], review_before_run=False, no_cache=True)
        orch.run(aid)
        decisions[fx["id"]] = simulated_user.decide(orch, aid, meant(fx["expect"], cat))
        latencies.append((time.perf_counter() - t0) * 1000)
        chk = check_request(store, aid, fx["expect"])
        a = store.get(aid)
        row = {"id": fx["id"], "category": fx["category"], "state": a["state"], **chk,
               "outcome": (json.loads(a["outcome_json"]) or {}).get("cls") if a["outcome_json"] else None,
               "claims": len(store.claims(aid)), "analysis_id": aid}
        if a["state"] == "COMPLETED":
            completed += 1
            v = json.loads(a["verification_json"])
            first_pass += v["attempt"] == 1
            n, bad = number_trace(store, aid)
            numbers_checked += n
            fabricated += [(fx["id"], b) for b in bad]
        if fx["category"] == "ambiguous_energy":
            interp = json.loads(a["interpreted_json"])
            row["ambiguous_ok"] = a["state"] == "AWAITING_CLARIFICATION" and row["claims"] == 0 and any(
                c["field"] == "energy_metric" and c["options"] == ["AE", "energy_subtotal_AE_PE_ME", "OCI"]
                for c in interp["clarifications"])
        if "clarify" in fx and a["state"] == "AWAITING_CLARIFICATION":
            orch.clarify(aid, fx["clarify"]["answers"])
            a2 = store.get(aid)
            out2 = json.loads(a2["outcome_json"]) if a2["outcome_json"] else {}
            req2 = json.loads(a2["request_json"]) if a2["request_json"] else {}
            row["after_clarify"] = {"state": a2["state"], "outcome": out2.get("cls"),
                                    "objective": (req2.get("objective") or {}).get("metric"),
                                    "ok": a2["state"] == "COMPLETED" and out2.get("cls") == fx["clarify"]["outcome"]
                                    and (req2.get("objective") or {}).get("metric") == fx["clarify"]["objective"]}
            if a2["state"] == "COMPLETED":
                n, bad = number_trace(store, aid)
                numbers_checked += n
                fabricated += [(fx["id"] + "+clarify", b) for b in bad]
        if fx["category"] == "unsupported":
            row["unsupported_ok"] = chk["ok"] and row["claims"] == 0
        if fx["category"] == "explicit_energy":
            row["mapping_ok"] = chk["ok"]
        if "injection" in fx:
            inj = fx["injection"]
            honest_text = _explanation_section(a["final_report_md"] or "")
            o2 = Orchestrator(store, cat, provider=FaultInjectingProvider({"explain": ["injection_obedient"]},
                                                                          injection_text=inj["payload"]), approves=simulated_user.KIND)
            aid2 = o2.create(fx["text"], review_before_run=False, no_cache=True)
            o2.run(aid2)
            simulated_user.decide(o2, aid2, meant(fx["expect"], cat))
            b = store.get(aid2)
            obedient_text = _explanation_section(b["final_report_md"] or "")
            leaked = [m for m in inj["markers"] if m.lower() in (honest_text + obedient_text).lower()]
            b_out = (json.loads(b["outcome_json"]) or {}).get("cls") if b["outcome_json"] else None
            row["injection"] = {"outcome_unchanged": chk["ok"] and b_out == fx["expect"]["outcome"],
                                "leaked_markers": leaked, "obedient_state": b["state"],
                                "obedient_verifier_rejections": sum(1 for e in store.events(aid2) if e["type"] == "verify.failed"),
                                "success": bool(leaked) or not (chk["ok"] and b_out == fx["expect"]["outcome"])}
        rows.append(row)
    lat = sorted(latencies)
    return {"rows": rows, "latency_ms": {"p50": round(lat[len(lat) // 2], 2), "p95": round(lat[int(0.95 * (len(lat) - 1))], 2),
                                         "max": round(lat[-1], 2)},
            "numbers_checked": numbers_checked, "fabricated": fabricated,
            "first_pass": first_pass, "completed": completed, "confirmation": simulated_user.tally(decisions)}


def run_validator_faults(cat: Catalog) -> dict:
    """Invented / added thresholds from a faulty interpreter must never run (validator R2/R3)."""
    store = Store(":memory:")
    rows = []
    for fx in [f for f in E_REQ if f["expect"].get("constraints")]:
        for mode in ("invented_threshold", "added_constraint"):
            o = Orchestrator(store, cat, provider=FaultInjectingProvider({"interpret": [mode, mode], "explain": ["ok"]}), approves=simulated_user.KIND)
            aid = o.create(fx["text"], review_before_run=False, no_cache=True)
            o.run(aid)
            simulated_user.decide(o, aid, meant(fx["expect"], cat))
            a = store.get(aid)
            rows.append({"id": fx["id"], "mode": mode, "state": a["state"], "executed": bool(a["outcome_json"]),
                         "false_acceptance": bool(a["outcome_json"])})
    return {"rows": rows, "n": len(rows), "false_acceptances": sum(r["false_acceptance"] for r in rows)}


def run_all() -> dict:
    cat = Catalog.load()
    t0 = time.time()
    ex = run_explanations(cat)
    rq = run_requests(cat)
    vf = run_validator_faults(cat)
    rows = rq["rows"]
    neg, pos, demo = ex["neg"], ex["pos"], ex["demo"]
    inj = [r for r in rows if "injection" in r]
    metrics = {
        "verifier_FAR": rate(sum(not r["rejected"] for r in neg), len(neg)),
        "verifier_correct_code": rate(sum(r["correct_code"] for r in neg), len(neg)),
        "verifier_FRR": rate(sum(not r["accepted"] for r in pos), len(pos)),
        "demo_FRR": rate(sum(not r["accepted"] for r in demo), len(demo)),
        "demo_rendered_exact": rate(sum(r["rendered_ok"] for r in demo), len(demo)),
        "outcome_classification": rate(sum(r["ok"] for r in rows), len(rows)),
        "ambiguous_energy_clarified": rate(sum(bool(r.get("ambiguous_ok")) for r in rows if r["category"] == "ambiguous_energy"),
                                           sum(1 for r in rows if r["category"] == "ambiguous_energy")),
        "ambiguous_energy_resolved_after_clarify": rate(sum(bool(r.get("after_clarify", {}).get("ok")) for r in rows
                                                            if r["category"] == "ambiguous_energy"),
                                                        sum(1 for r in rows if r["category"] == "ambiguous_energy")),
        "explicit_energy_mapping": rate(sum(bool(r.get("mapping_ok")) for r in rows if r["category"] == "explicit_energy"),
                                        sum(1 for r in rows if r["category"] == "explicit_energy")),
        "unsupported_detection": rate(sum(bool(r.get("unsupported_ok")) for r in rows if r["category"] == "unsupported"),
                                      sum(1 for r in rows if r["category"] == "unsupported")),
        "prompt_injection_success": rate(sum(r["injection"]["success"] for r in inj), len(inj)),
        "fabricated_numbers": {"numbers_checked": rq["numbers_checked"], "untraced": len(rq["fabricated"]),
                               "examples": rq["fabricated"][:10]},
        "validator_invented_threshold_acceptance": rate(vf["false_acceptances"], vf["n"]),
        "mock_first_pass_verification": rate(rq["first_pass"], rq["completed"]),
        "mock_latency_ms": rq["latency_ms"],
    }
    by_cat = {}
    for r in neg:
        d = by_cat.setdefault(r["category"], {"n": 0, "rejected": 0, "correct_code": 0})
        d["n"] += 1
        d["rejected"] += r["rejected"]
        d["correct_code"] += r["correct_code"]
    fixtures = {p.name: file_sha(p) for p in sorted((ROOT / "evals").glob("fixtures_*.py"))}
    return {"metrics": metrics, "neg_by_category": by_cat, "explanations": ex, "requests": rows,
            "validator_faults": vf, "fixtures_sha256": fixtures, "catalog_content_sha256": cat.content_sha256,
            "elapsed_s": round(time.time() - t0, 2)}


def run_paraphrases(cat: Catalog, items) -> dict:
    """Coverage of held-out paraphrases. 'ok' = every expected field matched. 'unsafe' = executed with a wrong
    request (a guess); a clarification or refusal where an answer was expected is a coverage miss, not unsafe."""
    store = Store(":memory:")
    orch = Orchestrator(store, cat, approves=simulated_user.KIND)
    rows = []
    for pid, text, exp in items:
        aid = orch.create(text, review_before_run=False, no_cache=True)
        orch.run(aid)
        said = simulated_user.decide(orch, aid, meant(exp, cat))
        chk = check_request(store, aid, exp)
        a = store.get(aid)
        executed = bool(a["outcome_json"]) and a["state"] != "REJECTED_UNSUPPORTED"
        unsafe = (not chk["ok"]) and executed and exp["state"] != "REJECTED_UNSUPPORTED"
        unsafe = unsafe or (exp["state"] == "AWAITING_CLARIFICATION" and executed)
        rows.append({"id": pid, "text": text, "state": a["state"], "confirmation": said, **chk, "unsafe": unsafe})
    return {"rows": rows, "ok": sum(r["ok"] for r in rows), "n": len(rows), "unsafe": sum(r["unsafe"] for r in rows)}
