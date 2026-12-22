"""Validated analysis request (M1: structured input only; the natural-language interpreter is M2)."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .catalog import DEFAULT_CONFIG, Catalog
from .metrics import METRICS, UnsupportedMetricError

OPERATORS = ("<=", "<", ">=", ">")
UNSUPPORTED_CODES = ("UNSIMULATED_SETTING", "CLOSED_LOOP", "REAL_PLANT_SAFETY", "COMPLIANCE",
                     "OTHER_PLANT_OR_INFLUENT", "SENSOR_DIAGNOSIS", "OPTIMIZATION", "OUT_OF_DOMAIN")


class RequestValidationError(ValueError):
    pass


@dataclass(frozen=True)
class Constraint:
    metric: str
    operator: str
    value: float

    def text(self) -> str:
        m = METRICS[self.metric]
        unit = f" {m.unit}" if m.unit else ""
        return f"{self.metric} {self.operator} {self.value:g}{unit}"


@dataclass(frozen=True)
class Objective:
    metric: str
    direction: str = "minimize"


@dataclass(frozen=True)
class Unsupported:
    code: str
    source_span: str


@dataclass(frozen=True)
class ClauseNote:
    """One part of the question that was settled with the user instead of being read straight from the words
    (processguard/clauses.py). status "excluded": left out by the user's decision, so the answer is partial."""
    text: str
    status: str          # settled | excluded
    how: str
    detail: str = ""


CLAUSE_STATUSES = ("settled", "excluded", "unused")
CONFIG_ORIGINS = ("default", "request_text", "form", "unrecorded")
DISPLAY_ORDERS = ("", "lowest_first", "highest_first", "both", "highest")


@dataclass(frozen=True)
class AnalysisRequest:
    constraints: tuple[Constraint, ...] = ()
    objective: Objective | None = None
    scenario_ids: tuple[str, ...] | None = None
    config_id: str = DEFAULT_CONFIG
    priority_order: tuple[str, ...] = ()
    unsupported: tuple[Unsupported, ...] = ()
    text: str = ""
    extra_metrics: tuple[str, ...] = field(default_factory=tuple)
    comparison_requested: bool = False
    # M4 review P1-A: where the configuration came from. "default" = the application default because the request
    # did not specify one; "request_text" = written in the request; "form" = chosen in the structured builder;
    # "unrecorded" = constructed directly (tests, stored requests from before this field existed).
    config_origin: str = "unrecorded"
    # Sprint Dec 21: how the question asked for a ranking to be listed. Rankings are always lower-is-better; this only
    # sets the order the report states ("lowest_first", "highest_first", "both", "highest"; "" = not stated)
    display_order: str = ""
    # Dec 21 (clause ledger): the parts settled with the user, in question order; empty for a question read as written
    clauses: tuple[ClauseNote, ...] = ()

    def validated(self, cat: Catalog) -> "AnalysisRequest":
        cat.config(self.config_id)
        if self.config_origin not in CONFIG_ORIGINS:
            raise RequestValidationError(f"config_origin {self.config_origin!r}")
        sids = tuple(self.scenario_ids) if self.scenario_ids else tuple(cat.scenarios)
        for s in sids:
            cat.scenario(s)  # raises UnsupportedScenarioError for anything not precomputed
        if len(set(sids)) != len(sids):
            raise RequestValidationError("duplicate scenario ids")
        span = cat.evaluation_window["span_d"]
        bounds: dict[str, list[float]] = {}
        for c in self.constraints:
            if c.metric not in METRICS:
                raise UnsupportedMetricError(c.metric)
            m = METRICS[c.metric]
            if m.direction is None:
                raise RequestValidationError(f"{c.metric} cannot be used as a constraint")
            if c.operator not in OPERATORS:
                raise RequestValidationError(f"operator {c.operator!r}")
            if not isinstance(c.value, (int, float)) or isinstance(c.value, bool) or not math.isfinite(c.value):
                raise RequestValidationError("constraint value must be a finite number")
            if m.kind == "violation_days" and not (0 <= c.value <= span):
                raise RequestValidationError(f"violation days must be within [0, {span}]")
            if m.kind == "violation_pct" and not (0 <= c.value <= 100):
                raise RequestValidationError("percentage must be within [0, 100]")
            if m.kind not in ("violation_days", "violation_pct", "violation_events") and c.value <= 0:
                raise RequestValidationError(f"{c.metric} threshold must be > 0")
            lo, hi = bounds.setdefault(c.metric, [-math.inf, math.inf])
            if c.operator in ("<=", "<"):
                bounds[c.metric][1] = min(hi, c.value)
            else:
                bounds[c.metric][0] = max(lo, c.value)
        for mid, (lo, hi) in bounds.items():
            if lo > hi:
                raise RequestValidationError(f"contradictory constraints on {mid}")
        if self.objective is not None:
            if self.objective.metric not in METRICS:
                raise UnsupportedMetricError(self.objective.metric)
            if METRICS[self.objective.metric].direction is None:
                raise RequestValidationError(f"{self.objective.metric} cannot be an objective")
            if self.objective.direction != "minimize":
                raise RequestValidationError("only minimize objectives are supported for lower-is-better metrics")
        for p in self.priority_order:
            if p not in METRICS:
                raise UnsupportedMetricError(p)
        for u in self.unsupported:
            if u.code not in UNSUPPORTED_CODES:
                raise RequestValidationError(f"unknown unsupported code {u.code}")
        for x in self.extra_metrics:
            if x not in METRICS:
                raise UnsupportedMetricError(x)
        if self.display_order not in DISPLAY_ORDERS:
            raise RequestValidationError(f"display_order {self.display_order!r}")
        for n in self.clauses:
            if n.status not in CLAUSE_STATUSES:
                raise RequestValidationError(f"clause status {n.status!r}")
        return AnalysisRequest(tuple(self.constraints), self.objective, sids, self.config_id,
                               tuple(self.priority_order), tuple(self.unsupported), self.text,
                               tuple(self.extra_metrics), self.comparison_requested, self.config_origin,
                               self.display_order, tuple(self.clauses))

    @property
    def excluded_clauses(self) -> tuple[ClauseNote, ...]:
        """Parts of the question the user chose to leave out: when there are any, the answer is partial."""
        return tuple(n for n in self.clauses if n.status == "excluded")

    @property
    def only_unsupported(self) -> bool:
        return bool(self.unsupported) and not self.constraints and self.objective is None and not self.extra_metrics \
            and not self.comparison_requested
