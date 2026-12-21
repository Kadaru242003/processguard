"""Which dataset an analysis runs on: the built-in catalogue (the default) or one visitor's uploaded results.

Dec 19 (bring your own runs). The pipeline reads the active dataset from a context variable, set for the duration of
one analysis by `use()`. Nothing is set for the built-in catalogue, and every function here then returns the value
that keeps today's behaviour (None, True, the full metric list), so built-in answers do not change.

Only facts that code checked are kept here: the dataset id and hash, the metric ids it carries, how its effluent
limits compare with the BSM2 benchmark limits, and how many configurations it has. No uploaded free text (labels,
the simulator note) is kept here, and nothing here is ever placed in a model prompt.
"""
from __future__ import annotations

import contextvars
from contextlib import contextmanager
from dataclasses import dataclass

from . import scenario_ids


@dataclass(frozen=True)
class UploadInfo:
    dataset_id: str
    sha256: str
    metric_ids: frozenset
    #: "bsm2": the file declares the BSM2 protocol and limits equal to the BSM2 benchmark limits;
    #: "declared": other limits, named in every answer and never called BSM2 limits
    limits_basis: str
    limits: tuple            # ((component, g/m3), ...) as declared, sorted
    config_keys: tuple       # ("A",) or ("A", "B")


_DS: contextvars.ContextVar[UploadInfo | None] = contextvars.ContextVar("pg_dataset", default=None)


def current() -> UploadInfo | None:
    """The uploaded dataset being analysed in this thread, or None for the built-in catalogue."""
    return _DS.get()


def is_upload() -> bool:
    return _DS.get() is not None


@contextmanager
def use(info: UploadInfo, ids: scenario_ids.ScenarioIds):
    tok = _DS.set(info)
    try:
        with scenario_ids.use(ids):
            yield info
    finally:
        _DS.reset(tok)


def limits_text() -> str | None:
    """How the violation results of the active upload were defined, in plain words; None for the built-in runs."""
    info = _DS.get()
    if info is None:
        return None
    lim = ", ".join(f"{c} {v:g} g/m3" for c, v in info.limits)
    if info.limits_basis == "bsm2":
        return f"Violation results in this upload use the BSM2 benchmark limits ({lim}), as the file declares."
    return (f"Violation results in this upload use the limits the file declares ({lim}). These are not the BSM2 "
            "benchmark limits, so they cannot be compared with the built-in runs.")


def unsupported_explanation(code: str) -> str | None:
    """Wording for an unsupported part of a question about an upload; None for the built-in runs (use the default)."""
    if _DS.get() is None:
        return None
    ids = scenario_ids.current()
    return {
        "UNSIMULATED_SETTING": f"Not one of the uploaded scenarios ({ids.listed}). Nothing is estimated between them.",
        "OPTIMIZATION": f"Only the {ids.count_word} uploaded scenarios can be screened; nothing searches beyond them.",
        "CLOSED_LOOP": "Controller design cannot be assessed from stored results; only the uploaded results can be "
                       "screened.",
        "REAL_PLANT_SAFETY": "Real-world safety cannot be assessed from simulation results.",
        "COMPLIANCE": "Limits in a simulation upload are not permits; compliance cannot be assessed.",
        "OTHER_PLANT_OR_INFLUENT": "Only the uploaded simulation results are available; they say nothing about "
                                   "another plant or influent.",
        "SENSOR_DIAGNOSIS": "Sensor diagnosis is not supported.",
        "OUT_OF_DOMAIN": "Outside the scope of this tool or of the uploaded results, which hold only the metrics "
                         "listed with the upload. OCI is a dimensionless index, not a monetary amount.",
    }.get(code)


def missing_metric_explanation(metric_id: str) -> str:
    from .metrics import METRICS
    label = METRICS[metric_id].label if metric_id in METRICS else metric_id
    return f"The uploaded results do not hold {label}, so this part cannot be answered."


def has_metric(metric_id: str) -> bool:
    """True when the active dataset holds this metric (always True for the built-in catalogue). A derived metric is
    held when all its inputs are."""
    info = _DS.get()
    if info is None:
        return True
    from .metrics import DERIVED_INPUTS
    if metric_id in DERIVED_INPUTS:
        return all(p in info.metric_ids for p in DERIVED_INPUTS[metric_id])
    return metric_id in info.metric_ids


def metric_definition(metric_id: str) -> str | None:
    """For an upload, a violation metric's definition with the limit the file declares (None: use the registry)."""
    info = _DS.get()
    if info is None or not metric_id.startswith(("viol_days_", "viol_events_", "viol_pct_")):
        return None
    comp = metric_id.split("_", 2)[2]
    lim = dict(info.limits).get(comp)
    basis = "the BSM2 benchmark limit" if info.limits_basis == "bsm2" else "the limit declared in the upload (not BSM2)"
    what = {"viol_days": "Total modeled time", "viol_events": "Number of separate periods",
            "viol_pct": "Percentage of the evaluation window"}[metric_id.rsplit("_", 1)[0]]
    return (f"{what} with effluent {comp} strictly above {basis} of {lim:g} g/m3, as computed by the uploader's "
            "simulation and not checked by ProcessGuard.")
