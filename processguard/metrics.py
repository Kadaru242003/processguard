"""Metric registry: exact definitions for every metric in the evidence catalog.

Definitions follow phase3a_design/SCOPE_AND_CLAIMS.md §2 (rev. 2). Display decimals and
directions are product choices; values are never rounded in storage or comparison.
"""
from __future__ import annotations

from dataclasses import dataclass

VIOLATION_COMPONENTS = ("SNH", "Ntot", "TSS", "COD", "BOD5")
THRESHOLDS_G_M3 = {"SNH": 4.0, "Ntot": 18.0, "COD": 100.0, "TSS": 30.0, "BOD5": 10.0}

DERIVED_ENERGY_SUBTOTAL = "energy_subtotal_AE_PE_ME"


@dataclass(frozen=True)
class Metric:
    id: str
    label: str
    unit: str
    decimals: int
    direction: str | None  # "lower" = lower is better; None = not rankable / not an objective
    kind: str  # "index" | "energy" | "mass_flow" | "violation_days" | "violation_events" | "violation_pct" | "concentration"
    definition: str
    not_to_be_read_as: str
    derived: bool = False
    formula: str | None = None


def _viol_metrics() -> list[Metric]:
    out = []
    for c in VIOLATION_COMPONENTS:
        thr = THRESHOLDS_G_M3[c]
        out.append(Metric(
            f"viol_days_{c}", f"{c} violation duration (modeled)", "d", 2, "lower", "violation_days",
            f"Total modeled time in the evaluation window with effluent {c} strictly above the configured "
            f"BSM2 benchmark threshold of {thr:g} g/m3.",
            "Not evidence of regulatory compliance or real-world safety; the threshold is a benchmark limit, not a permit."))
        out.append(Metric(
            f"viol_events_{c}", f"{c} violation events (modeled)", "events", 0, "lower", "violation_events",
            f"Number of separate periods with effluent {c} strictly above {thr:g} g/m3.",
            "Not a regulatory exceedance count."))
        out.append(Metric(
            f"viol_pct_{c}", f"{c} violation time share (modeled)", "%", 2, "lower", "violation_pct",
            f"Percentage of the evaluation window with effluent {c} strictly above {thr:g} g/m3.",
            "Not regulatory compliance."))
    return out


def _conc_metrics() -> list[Metric]:
    out = []
    for c in ("SNH", "SNO", "TKN", "Ntot", "COD", "BOD5", "TSS"):
        out.append(Metric(f"fw_mean_{c}", f"Effluent {c}, flow-weighted mean", "g/m3", 2, "lower", "concentration",
                          f"Flow-weighted mean effluent {c} concentration over the evaluation window.",
                          "Not a measured plant concentration."))
    for c in ("SNH", "Ntot", "TSS"):
        out.append(Metric(f"p95_{c}", f"Effluent {c}, 95th percentile", "g/m3", 2, "lower", "concentration",
                          f"95th percentile of the effluent {c} concentration over the evaluation window.",
                          "Ranking robustness not assessed."))
    return out


METRICS: dict[str, Metric] = {m.id: m for m in [
    Metric("EQI", "Effluent Quality Index", "kg PU/d", 1, "lower", "index",
           "BSM2 weighted pollution load (weights TSS 2, COD 1, TKN 30, NO 10, BOD5 2; BOD5 factor 0.25 treated, "
           "0.65 bypassed raw flow).", "Not a regulatory metric."),
    Metric("OCI", "Operating Cost Index", "", 1, "lower", "index",
           "Dimensionless BSM2 index: AE + PE + 3*SP + 3*EC + ME - 6*MP + max(0, HE - 7*MP).",
           "Not a monetary amount; OCI differences are never currency or savings."),
    Metric("AE", "Aeration energy (modeled)", "kWh/d", 0, "lower", "energy",
           "BSM2 aeration energy term AE = 8/1800 * sum(V*KLa), per day over the evaluation window.",
           "Not metered electricity."),
    Metric("PE", "Pumping energy (modeled)", "kWh/d", 2, "lower", "energy",
           "BSM2 pumping energy term (sum of factor*Q over recycle, return, waste and underflows).",
           "Not metered electricity."),
    Metric("ME", "Mixing energy (modeled)", "kWh/d", 0, "lower", "energy",
           "BSM2 mixing energy term 24*0.005*(sum V of reactors with KLa < 20 + V_AD).",
           "Not metered electricity."),
    Metric("SP", "OCI sludge term SP", "kg TSS/d", 1, None, "mass_flow",
           "Mean dewatering-cake TSS flow + (TSS inventory change)/evaluation span, as used in OCI.",
           "Not the package's sludge_production output (inconsistency IC-01)."),
    Metric("EC", "OCI external carbon term EC", "kg COD/d", 1, None, "mass_flow",
           "External carbon dosing term used in OCI.", "Not a cost."),
    Metric("MP", "OCI methane production term MP", "kg CH4/d", 1, None, "mass_flow",
           "Methane production term used in OCI.", "Not a measured gas yield."),
    Metric("HE", "OCI heating energy term HE", "kWh/d", 1, None, "energy",
           "Heating energy term used in OCI.", "Not metered energy."),
    *_viol_metrics(),
    *_conc_metrics(),
    Metric(DERIVED_ENERGY_SUBTOTAL, "Modeled energy subtotal AE + PE + ME (derived)", "kWh/d", 1, "lower", "energy",
           "Arithmetic sum of the modeled aeration, pumping and mixing energy terms, computed at tool time.",
           "Not total plant electricity and not a BSM2-defined KPI.", derived=True, formula="AE + PE + ME"),
]}

CATALOG_METRIC_IDS: tuple[str, ...] = tuple(m.id for m in METRICS.values() if not m.derived)
DERIVED_INPUTS = {DERIVED_ENERGY_SUBTOTAL: ("AE", "PE", "ME")}


def metric(metric_id: str) -> Metric:
    try:
        return METRICS[metric_id]
    except KeyError as e:
        raise UnsupportedMetricError(metric_id) from e


class UnsupportedMetricError(KeyError):
    """Raised for any metric outside the registry."""
