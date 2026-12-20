"""ClaimBuilder: every fact a report may state, with complete provenance.

Claims are the only source of numbers in any report. A claim that would lack any provenance field
cannot be created (ProvenanceIncompleteError).
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from . import dataset_context
from .catalog import Catalog
from .metrics import METRICS, VIOLATION_COMPONENTS
from .request import AnalysisRequest

VALUE_TYPES = ("metric_value", "constraint_result", "difference", "unconstrained_concern")
SET_TYPES = ("feasibility", "ranking", "pareto", "sensitivity", "outcome")
HEX64 = re.compile(r"^[0-9a-f]{64}$")


class ProvenanceIncompleteError(RuntimeError):
    pass


def fmt_number(v: float, decimals: int) -> str:
    return f"{v:,.{decimals}f}"


def render(metric_id: str, v: float, decimals: int | None = None) -> str:
    m = METRICS[metric_id]
    s = fmt_number(v, m.decimals if decimals is None else decimals)
    return f"{s} {m.unit}" if m.unit else s


MAX_DISPLAY_DECIMALS = 12


def threshold_decimals(observed: float, threshold: float, base: int) -> int:
    """Display decimals for a value shown next to a user threshold (M3 near-threshold rule).

    Comparisons always use unrounded values. Display precision is raised from the metric's default until the
    displayed value differs from the displayed threshold whenever the unrounded values differ, the displayed values
    order the same way as the unrounded values, and a non-zero margin does not display as zero. So 0.99999 d next to
    a 1 d limit shows as 0.99999 d / 1.00000 d, never 1.00 d / 1.00 d.
    """
    if observed == threshold:
        return base
    for d in range(base, MAX_DISPLAY_DECIMALS + 1):
        ro, rt = float(f"{observed:.{d}f}"), float(f"{threshold:.{d}f}")
        diff = float(f"{abs(observed - threshold):.{d}f}")
        if ro != rt and (ro < rt) == (observed < threshold) and diff != 0.0:
            return d
    return MAX_DISPLAY_DECIMALS


def constraint_display(metric_id: str, observed: float, threshold: float, operator: str, passes: bool) -> dict:
    """Rendered strings and an explicit verdict for one value against one threshold. The verdict comes from the
    unrounded comparison (`passes`), never from the displayed strings."""
    base = METRICS[metric_id].decimals
    d = threshold_decimals(observed, threshold, base)
    return {"decimals": d, "observed": render(metric_id, observed, d), "threshold": render(metric_id, threshold, d),
            "margin": render(metric_id, abs(threshold - observed), d), "operator": operator,
            "verdict": "PASS" if passes else "FAIL", "precision_raised": d > base}


@dataclass
class Claim:
    claim_id: str
    type: str
    value: object
    rendered: str
    config_id: str
    routing: str
    timestep_min: int
    source_file: str
    source_sha256: str
    json_paths: tuple[str, ...]
    run_ids: tuple[str, ...]
    run_artifact_sha256s: tuple[str, ...]
    hash_recorded: tuple[str, ...]
    evaluation_window: dict
    sensitivity: dict
    result_ref: str
    scenario_id: str | None = None
    metric_id: str | None = None
    unit: str | None = None
    display_decimals: int | None = None
    constraint: dict | None = None
    derived_from: dict | None = None
    detail: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = asdict(self)
        for k in ("json_paths", "run_ids", "run_artifact_sha256s", "hash_recorded"):
            d[k] = list(d[k])
        return d


def provenance_problems(c: Claim) -> list[str]:
    """Return the missing or malformed provenance fields of a claim (empty list = complete)."""
    p = []
    for f in ("claim_id", "type", "rendered", "config_id", "routing", "source_file", "result_ref"):
        if not getattr(c, f):
            p.append(f)
    if c.value is None:
        p.append("value")
    if c.timestep_min not in (1, 15):
        p.append("timestep_min")
    if not HEX64.match(c.source_sha256 or ""):
        p.append("source_sha256")
    if not c.json_paths or not all(isinstance(x, str) and x.startswith("/") for x in c.json_paths):
        p.append("json_paths")
    if not c.run_ids:
        p.append("run_ids")
    if len(c.run_artifact_sha256s) != len(c.run_ids) or not all(HEX64.match(h) for h in c.run_artifact_sha256s):
        p.append("run_artifact_sha256s")
    if len(c.hash_recorded) != len(c.run_ids) or not all(h in ("at_run", "post_hoc", "at_upload") for h in c.hash_recorded):
        p.append("hash_recorded")
    w = c.evaluation_window or {}
    if not all(k in w for k in ("start_d", "end_d", "span_d")):
        p.append("evaluation_window")
    s = c.sensitivity or {}
    if "robustness" not in s or "result_stability" not in s:
        p.append("sensitivity")
    if c.type in VALUE_TYPES:
        if not c.scenario_id:
            p.append("scenario_id")
        if not c.metric_id:
            p.append("metric_id")
        if c.unit is None:
            p.append("unit")
        if c.display_decimals is None:
            p.append("display_decimals")
    if c.type not in VALUE_TYPES + SET_TYPES:
        p.append("type")
    return p


class ClaimBuilder:
    def __init__(self, cat: Catalog, req: AnalysisRequest):
        self.cat, self.req = cat, req
        self.cfg = cat.config(req.config_id)
        self.claims: list[Claim] = []
        self._n = 0

    # ------------------------------------------------------------------ helpers
    def _prov(self, scenario_ids, all_configs: bool = False) -> dict:
        rf = self.cat.results_file
        cfgs = list(self.cat.configs) if all_configs else [self.req.config_id]
        runs = [self.cat.provenance(s, c) for s in scenario_ids for c in cfgs]
        return dict(config_id=self.req.config_id, routing=self.cfg["routing"], timestep_min=self.cfg["timestep_min"],
                    source_file=rf["path"], source_sha256=rf["sha256"],
                    run_ids=tuple(r["run_id"] for r in runs),
                    run_artifact_sha256s=tuple(r["run_npz_sha256"] for r in runs),
                    hash_recorded=tuple(r["hash_recorded"] for r in runs),
                    evaluation_window={"start_d": runs[0]["window_start_d"],
                                       "end_d": self.cat.evaluation_window["end_d"],
                                       "span_d_by_run": {r["run_id"]: r["window_span_d"] for r in runs},
                                       "span_d": runs[0]["window_span_d"]})

    def _robustness(self, metric_id: str | None) -> dict:
        if metric_id is None:
            return {"robustness": "NOT_APPLICABLE"}
        hit = self.cat.decision_for_metric(metric_id)
        if hit is None:
            return {"robustness": "NOT_ASSESSED"}
        did, d = hit
        return {"robustness": d["best"]["class"], "robustness_decision": did, "best_at_A": d["best"]["best_at_A"]}

    def _per_config(self, sid: str, metric_id: str) -> dict:
        return {c["results_key"]: self.cat.value(sid, c["id"], metric_id).value for c in self.cat.configs.values()}

    def add(self, **kw) -> Claim:
        self._n += 1
        c = Claim(claim_id=f"C{self._n}", **kw)
        probs = provenance_problems(c)
        if probs:
            raise ProvenanceIncompleteError(f"{c.claim_id} ({c.type}) missing {probs}")
        self.claims.append(c)
        return c

    # ------------------------------------------------------------------ claim kinds
    def metric_value(self, sid: str, metric_id: str, ref: str) -> Claim:
        cv = self.cat.value(sid, self.req.config_id, metric_id)
        m = METRICS[metric_id]
        # A constrained metric is shown with the precision needed next to every threshold on it (near-threshold rule).
        d = max([m.decimals] + [threshold_decimals(cv.value, c.value, m.decimals)
                                for c in self.req.constraints if c.metric == metric_id])
        return self.add(type="metric_value", value=cv.value, rendered=render(metric_id, cv.value, d),
                        scenario_id=sid, metric_id=metric_id, unit=m.unit, display_decimals=d,
                        json_paths=cv.json_paths, result_ref=ref,
                        derived_from={"formula": cv.derived_formula, "inputs": list(cv.json_paths)}
                        if cv.derived_formula else None,
                        sensitivity={**self._robustness(metric_id), "result_stability": "NOT_APPLICABLE",
                                     "per_config_values": self._per_config(sid, metric_id)},
                        **self._prov([sid]))

    def constraint_result(self, row: dict, sens_row: dict, ref: str) -> Claim:
        mid = row["metric"]
        m = METRICS[mid]
        disp = constraint_display(mid, row["observed"], row["threshold"], row["operator"], row["pass"])
        d = disp["decimals"]
        per_cfg = {k: constraint_display(mid, v["value"], row["threshold"], row["operator"], v["pass"])
                   for k, v in sens_row["per_config"].items()}
        return self.add(type="constraint_result", value=row["observed"], rendered=disp["observed"],
                        scenario_id=row["scenario_id"], metric_id=mid, unit=m.unit, display_decimals=d,
                        json_paths=tuple(row["json_paths"]), result_ref=ref,
                        constraint={"index": row["constraint_index"], "operator": row["operator"],
                                    "threshold": row["threshold"], "pass": row["pass"], "margin": row["margin"],
                                    "exceedance": row["exceedance"], "near_threshold": row["near_threshold"],
                                    "verdict": disp["verdict"], "precision_raised": disp["precision_raised"],
                                    "rendered_threshold": disp["threshold"],
                                    "rendered_exceedance": render(mid, row["exceedance"], d),
                                    "rendered_margin": render(mid, row["margin"], d)},
                        sensitivity={**self._robustness(mid), "result_stability": sens_row["stability"],
                                     "per_config_values": {k: v["value"] for k, v in sens_row["per_config"].items()},
                                     "per_config_pass": {k: v["pass"] for k, v in sens_row["per_config"].items()},
                                     "per_config_display": per_cfg},
                        **self._prov([row["scenario_id"]], all_configs=True))

    def difference(self, a: str, b: str, metric_id: str, ref: str) -> Claim:
        va, vb = self.cat.value(a, self.req.config_id, metric_id), self.cat.value(b, self.req.config_id, metric_id)
        m = METRICS[metric_id]
        d = va.value - vb.value
        return self.add(type="difference", value=d, rendered=("+" if d >= 0 else "") + render(metric_id, d),
                        scenario_id=a, metric_id=metric_id, unit=m.unit, display_decimals=m.decimals,
                        json_paths=va.json_paths + vb.json_paths, result_ref=ref, detail={"minus": b},
                        sensitivity={**self._robustness(metric_id), "result_stability": "NOT_APPLICABLE"},
                        **self._prov([a, b]))

    def unconstrained_concern(self, sid: str, metric_id: str, ref: str) -> Claim:
        c = self.metric_value(sid, metric_id, ref)
        c.type = "unconstrained_concern"
        return c

    def set_claim(self, type_: str, value, rendered: str, scenario_ids, json_paths, ref: str,
                  metric_id: str | None = None, stability: str = "NOT_APPLICABLE", detail: dict | None = None,
                  scenario_id: str | None = None, all_configs: bool = False) -> Claim:
        return self.add(type=type_, value=value, rendered=rendered, json_paths=tuple(json_paths), result_ref=ref,
                        metric_id=metric_id, detail=detail or {}, scenario_id=scenario_id,
                        sensitivity={**self._robustness(metric_id), "result_stability": stability},
                        **self._prov(scenario_ids, all_configs))


def concern_metrics() -> tuple[str, ...]:
    # Dec 19: only the violation metrics the dataset holds (all five for the built-in runs)
    return tuple(f"viol_days_{c}" for c in VIOLATION_COMPONENTS if dataset_context.has_metric(f"viol_days_{c}"))
