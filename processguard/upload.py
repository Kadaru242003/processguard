"""Bring your own simulation results: the import format, its validation, its hash, and the catalogue built from it.

Dec 19. A visitor uploads one JSON file in the format `processguard-runs/1` (docs/IMPORT_FORMAT.md). Everything here
is code: the file is parsed strictly, checked field by field, and refused with a named error before anything is
stored. An accepted file gets a content hash (SHA-256 of its canonical JSON), and a catalogue with the same shape as
the built-in one is built from it, so the unchanged pipeline (interpret, validate, compute, decide, explain, verify)
answers questions about it.

What is never done with an upload:
- no text from it (scenario labels, the simulator note) is ever placed in a model prompt; only scenario ids that
  match a fixed pattern are, and only where the built-in ids would be;
- no value is recomputed, estimated or interpolated: values are used as the file gives them and labelled as not
  checked by ProcessGuard;
- the BSM2 benchmark limits are not applied or quoted unless the file declares the BSM2 protocol and limits equal to
  them (dataset_context.limits_text).
"""
from __future__ import annotations

import hashlib
import json
import math
import re

from .catalog import Catalog, canonical_json
from .dataset_context import UploadInfo
from .metrics import CATALOG_METRIC_IDS, METRICS, THRESHOLDS_G_M3, VIOLATION_COMPONENTS
from .scenario_ids import ScenarioIds

FORMAT = "processguard-runs/1"
MAX_BYTES = 64 * 1024
MAX_DEPTH = 4
MIN_SCENARIOS, MAX_SCENARIOS = 2, 12
SCENARIO_ID = re.compile(r"[A-Z][0-9]{2,3}")
LABEL = re.compile(r"[A-Za-z0-9 .,()x%-]{1,40}")
NOTE = re.compile(r"[A-Za-z0-9 .,()x%/+:-]{0,80}")
REQUIRED_METRICS = ("EQI", "OCI", "AE", "PE", "ME")
#: the config keys of an upload and what they stand for: both are required, so every answer checks the timestep
CONFIG_KEYS = {"A": ("ref_1min", 1), "B": ("ref_15min", 15)}
UNIT_WORDS = {"": ("", "dimensionless")}  # OCI has no unit; the file writes "dimensionless"
# Plausible ranges by metric kind, so a typo (an energy in W instead of kWh) is refused instead of answered.
RANGES = {"index": (-1e7, 1e7), "energy": (0.0, 1e7), "mass_flow": (-1e7, 1e7), "concentration": (0.0, 1e5),
          "violation_events": (0.0, 1e5), "violation_pct": (0.0, 100.0)}
TOP_KEYS = {"format", "protocol", "simulator", "evaluation_window_d", "effluent_limits_g_m3", "units", "scenarios",
            "configs", "values"}


class UploadError(ValueError):
    """A named reason the file is refused. `code` is stable; `message` says where and why, in plain words."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code, self.message = code, message

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message}


# --------------------------------------------------------------------------------------------- strict parsing
def _no_duplicates(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise UploadError("DUPLICATE_KEY", f"the key {k!r} appears twice in one object")
        out[k] = v
    return out


def _no_constants(name):
    raise UploadError("NOT_A_NUMBER", f"{name} is not allowed; every value must be a finite number")


def _depth(x, d=1) -> int:
    if isinstance(x, dict):
        return max([d] + [_depth(v, d + 1) for v in x.values()])
    if isinstance(x, list):
        return max([d] + [_depth(v, d + 1) for v in x])
    return d


def parse(raw: bytes) -> dict:
    """Bytes -> the parsed object, or UploadError. Size is checked before anything is decoded."""
    if not isinstance(raw, (bytes, bytearray)):
        raise UploadError("NOT_JSON", "the upload must be a JSON file")
    if len(raw) > MAX_BYTES:
        raise UploadError("TOO_LARGE", f"the file is {len(raw)} bytes; the limit is {MAX_BYTES} bytes")
    if not raw.strip():
        raise UploadError("EMPTY", "the file is empty")
    try:
        text = bytes(raw).decode("utf-8")
    except UnicodeDecodeError:
        raise UploadError("NOT_UTF8", "the file is not UTF-8 text") from None
    try:
        obj = json.loads(text, object_pairs_hook=_no_duplicates, parse_constant=_no_constants)
    except UploadError:
        raise
    except (json.JSONDecodeError, RecursionError) as e:
        raise UploadError("NOT_JSON", f"the file is not valid JSON ({type(e).__name__})") from None
    if not isinstance(obj, dict):
        raise UploadError("NOT_AN_OBJECT", "the file must hold one JSON object")
    if _depth(obj) > MAX_DEPTH:
        raise UploadError("TOO_DEEP", f"the file nests deeper than {MAX_DEPTH} levels")
    return obj


# --------------------------------------------------------------------------------------------- field checks
def _num(x, where: str) -> float:
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):
        raise UploadError("NOT_A_NUMBER", f"{where} must be a finite number")
    return float(x)


def _keys(obj: dict, allowed: set, required: set, where: str):
    extra = set(obj) - allowed
    if extra:
        raise UploadError("UNKNOWN_KEY", f"{where} has keys the format does not define: {sorted(extra)}")
    missing = required - set(obj)
    if missing:
        raise UploadError("MISSING_KEY", f"{where} is missing {sorted(missing)}")


def _unit_ok(metric_id: str, declared) -> bool:
    want = METRICS[metric_id].unit
    if want == "":
        return declared in UNIT_WORDS[""]
    return declared == want


def validate(obj: dict) -> dict:
    """The parsed object -> the normalized dataset (plain dict), or UploadError naming the first problem."""
    _keys(obj, TOP_KEYS, TOP_KEYS - {"simulator"}, "the file")
    if obj["format"] != FORMAT:
        raise UploadError("WRONG_FORMAT", f"format must be {FORMAT!r}")
    if obj["protocol"] != "BSM2":
        raise UploadError("PROTOCOL", "protocol must be \"BSM2\": EQI and OCI are BSM2-defined indices, and this "
                          "format accepts BSM2-protocol evaluations only")
    sim = obj.get("simulator", "")
    if not isinstance(sim, str) or not NOTE.fullmatch(sim):
        raise UploadError("BAD_TEXT", "simulator must be at most 80 letters, digits, spaces or .,()x%/+:- characters")

    win = obj["evaluation_window_d"]
    if not isinstance(win, dict):
        raise UploadError("BAD_WINDOW", "evaluation_window_d must be an object with start_d and span_d")
    _keys(win, {"start_d", "span_d"}, {"start_d", "span_d"}, "evaluation_window_d")
    start, span = _num(win["start_d"], "evaluation_window_d.start_d"), _num(win["span_d"], "evaluation_window_d.span_d")
    if not (0 <= start <= 1e5) or not (1 <= span <= 3660):
        raise UploadError("BAD_WINDOW", "the evaluation window must start at or after day 0 and span 1 to 3660 days")

    sc = obj["scenarios"]
    if not isinstance(sc, list) or not (MIN_SCENARIOS <= len(sc) <= MAX_SCENARIOS):
        raise UploadError("SCENARIO_COUNT", f"scenarios must list {MIN_SCENARIOS} to {MAX_SCENARIOS} scenarios")
    scenarios, seen = [], set()
    for i, s in enumerate(sc):
        if not isinstance(s, dict):
            raise UploadError("BAD_SCENARIO", f"scenario {i + 1} must be an object with id and label")
        _keys(s, {"id", "label"}, {"id", "label"}, f"scenario {i + 1}")
        if not isinstance(s["id"], str) or not SCENARIO_ID.fullmatch(s["id"]):
            raise UploadError("BAD_SCENARIO_ID", f"scenario {i + 1} id must be one capital letter and 2 or 3 digits "
                              "(for example R080)")
        if s["id"] in seen:
            raise UploadError("DUPLICATE_SCENARIO", f"scenario id {s['id']} appears twice")
        if not isinstance(s["label"], str) or not LABEL.fullmatch(s["label"]):
            raise UploadError("BAD_TEXT", f"scenario {s['id']} label must be 1 to 40 letters, digits, spaces or "
                              ".,()x%- characters")
        seen.add(s["id"])
        scenarios.append({"id": s["id"], "label": s["label"]})
    try:
        ScenarioIds([s["id"] for s in scenarios])
    except ValueError as e:
        raise UploadError("BAD_SCENARIO_ID", str(e)) from None
    # ids that read as the same id in text (R080 and R80 written short) would be ambiguous: refuse them
    canon = {}
    for s in scenarios:
        key = (s["id"][0], int(s["id"][1:]))
        if key in canon:
            raise UploadError("AMBIGUOUS_SCENARIO_ID", f"{canon[key]} and {s['id']} read as the same id")
        canon[key] = s["id"]

    cf = obj["configs"]
    if not isinstance(cf, list) or len(cf) != 2:
        raise UploadError("CONFIGS", "configs must list config A (1-minute step) and config B (15-minute step)")
    configs = {}
    for i, c in enumerate(cf):
        if not isinstance(c, dict):
            raise UploadError("CONFIGS", f"config {i + 1} must be an object with key and timestep_min")
        _keys(c, {"key", "timestep_min"}, {"key", "timestep_min"}, f"config {i + 1}")
        if c["key"] not in CONFIG_KEYS or c["key"] in configs:
            raise UploadError("CONFIGS", "configs must be exactly A and B, once each")
        if isinstance(c["timestep_min"], bool) or c["timestep_min"] != CONFIG_KEYS[c["key"]][1]:
            raise UploadError("CONFIGS", f"config {c['key']} must have timestep_min {CONFIG_KEYS[c['key']][1]}")
        configs[c["key"]] = CONFIG_KEYS[c["key"]][1]

    units = obj["units"]
    if not isinstance(units, dict) or not units:
        raise UploadError("UNITS", "units must give the unit of every metric in values")
    for mid, u in units.items():
        if mid not in METRICS or METRICS[mid].derived or mid not in CATALOG_METRIC_IDS:
            raise UploadError("UNKNOWN_METRIC", f"{mid!r} is not a metric ProcessGuard knows (see the format document)")
        if not isinstance(u, str) or not _unit_ok(mid, u):
            want = METRICS[mid].unit or "dimensionless"
            raise UploadError("UNIT_MISMATCH", f"{mid} must be given in {want!r}, not {u!r}; values are never converted")
    metric_ids = set(units)
    missing = [m for m in REQUIRED_METRICS if m not in metric_ids]
    if missing:
        raise UploadError("MISSING_METRIC", f"every upload needs {list(REQUIRED_METRICS)}; missing {missing}")
    viol = [m for m in metric_ids if METRICS[m].kind.startswith("violation")]
    if not any(METRICS[m].kind == "violation_days" for m in viol):
        raise UploadError("MISSING_METRIC", "every upload needs at least one violation-duration metric "
                          "(for example viol_days_SNH)")

    lim = obj["effluent_limits_g_m3"]
    if not isinstance(lim, dict):
        raise UploadError("LIMITS", "effluent_limits_g_m3 must give the limit of each component with violation metrics")
    comps = sorted({m.rsplit("_", 1)[1] for m in viol})
    extra = set(lim) - set(VIOLATION_COMPONENTS)
    if extra:
        raise UploadError("LIMITS", f"effluent_limits_g_m3 has components the format does not define: {sorted(extra)}")
    for c in comps:
        if c not in lim:
            raise UploadError("LIMITS", f"effluent_limits_g_m3 must give the {c} limit used for the {c} violation metrics")
    limits = {}
    for c, v in lim.items():
        x = _num(v, f"effluent_limits_g_m3.{c}")
        if not (0 < x <= 1e4):
            raise UploadError("LIMITS", f"the {c} limit must be above 0 and at most 10000 g/m3")
        limits[c] = x
    basis = "bsm2" if all(limits.get(c) == THRESHOLDS_G_M3[c] for c in comps) and set(limits) <= set(comps) \
        else "declared"

    vals = obj["values"]
    if not isinstance(vals, dict):
        raise UploadError("VALUES", "values must be an object keyed by scenario/config, for example \"R080/A\"")
    want_keys = {f"{s['id']}/{k}" for s in scenarios for k in configs}
    extra = set(vals) - want_keys
    if extra:
        raise UploadError("VALUES", f"values has keys that are not a listed scenario and config: {sorted(extra)[:5]}")
    missing = sorted(want_keys - set(vals))
    if missing:
        raise UploadError("VALUES", f"values is missing {missing[:5]}")
    values = {}
    for key in sorted(want_keys):
        cell = vals[key]
        if not isinstance(cell, dict):
            raise UploadError("VALUES", f"values[{key!r}] must be an object of metric values")
        if set(cell) != metric_ids:
            gone, more = sorted(metric_ids - set(cell)), sorted(set(cell) - metric_ids)
            raise UploadError("VALUES", f"values[{key!r}] must hold exactly the metrics in units"
                              + (f"; missing {gone[:5]}" if gone else "") + (f"; not in units {more[:5]}" if more else ""))
        out = {}
        for mid in sorted(cell):
            x = _num(cell[mid], f"values[{key!r}].{mid}")
            kind = METRICS[mid].kind
            lo, hi = (0.0, span) if kind == "violation_days" else RANGES[kind]
            if not (lo <= x <= hi):
                raise UploadError("OUT_OF_RANGE", f"values[{key!r}].{mid} = {x:g} is outside {lo:g} to {hi:g}")
            if kind == "violation_events" and x != int(x):
                raise UploadError("OUT_OF_RANGE", f"values[{key!r}].{mid} counts events and must be a whole number")
            out[mid] = x
        values[key] = out
    return {"format": FORMAT, "protocol": "BSM2", "simulator": sim,
            "evaluation_window_d": {"start_d": start, "span_d": span},
            "effluent_limits_g_m3": dict(sorted(limits.items())),
            "units": {m: units[m] for m in sorted(units)}, "scenarios": scenarios,
            "configs": [{"key": k, "timestep_min": configs[k]} for k in sorted(configs)],
            "values": values, "limits_basis": basis}


def dataset_sha256(norm: dict) -> str:
    """SHA-256 of the canonical JSON of the normalized dataset (the same content always gives the same hash)."""
    return hashlib.sha256(canonical_json(norm).encode()).hexdigest()


def load(raw: bytes) -> tuple[dict, str]:
    """Raw bytes -> (normalized dataset, its hash), or UploadError."""
    norm = validate(parse(raw))
    return norm, dataset_sha256(norm)


# --------------------------------------------------------------------------------------------- catalogue
LIMITATIONS = [
    {"id": "U1", "text": "Uploaded simulation results, not checked by ProcessGuard: every value is used as the file "
                         "gives it. Simulation only, not plant data; not for operating a real plant."},
    {"id": "U2", "text": "Only the uploaded scenarios and configurations were screened. Nothing is estimated between "
                         "them, and no other setting can be evaluated."},
    {"id": "U3", "text": "Ranking robustness from the built-in 12-cell experiment does not apply to uploads; result "
                         "stability is checked across the two uploaded timesteps only."},
]


def build_catalog(norm: dict, dataset_id: str, sha: str) -> tuple[Catalog, UploadInfo, ScenarioIds]:
    """A Catalog with the built-in shape, over one normalized upload. JSON pointers point into the normalized file
    (`/values/R080~1A/AE`), whose hash is the source hash of every claim."""
    w = norm["evaluation_window_d"]
    configs = []
    for c in norm["configs"]:
        cid, ts = CONFIG_KEYS[c["key"]]
        configs.append({"id": cid, "results_key": c["key"], "routing": "as_uploaded", "qbypassplant": None,
                        "timestep_min": ts, "role": "primary" if c["key"] == "A" else "timestep sensitivity",
                        "convergence_note": "Uploaded results: the timestep and routing are as the file declares "
                                            "them and were not checked."})
    values, prov = {}, {}
    for s in norm["scenarios"]:
        for c in configs:
            key = f"{s['id']}/{c['results_key']}"
            values[f"{s['id']}/{c['id']}"] = dict(norm["values"][key])
            prov[f"{s['id']}/{c['id']}"] = {
                "json_pointer_prefix": f"/values/{s['id']}~1{c['results_key']}", "results_key": key,
                "run_id": f"upload:{s['id']}/{c['results_key']}", "run_npz_sha256": sha, "hash_recorded": "at_upload",
                "window_start_d": w["start_d"], "window_span_d": w["span_d"]}
    lim = norm["effluent_limits_g_m3"]
    data = {
        "catalog_version": "upload-1", "nature": "uploaded simulation results, not checked by ProcessGuard",
        "simulator": {"note": norm["simulator"], "checked": False},
        "scenarios": [{"id": s["id"], "label": s["label"], "kind": "uploaded"} for s in norm["scenarios"]],
        "configs": configs, "values": values, "provenance": prov,
        "evaluation_window": {"start_d": w["start_d"], "end_d": w["start_d"] + w["span_d"], "span_d": w["span_d"]},
        "source_files": [{"path": f"upload:{dataset_id}.json", "sha256": sha}],
        "thresholds": {**lim, "rule": "strictly above", "unit": "g/m3", "basis": norm["limits_basis"]},
        "robustness": {"decisions": {}, "pareto": {"sets": {}},
                       # ProcessGuard's materiality rule, the same as for the built-in runs: 1.0 d, else 1 %
                       "rules": {"DAYS_DELTA": 1.0, "REL_DELTA": 0.01}},
        "limitations": LIMITATIONS, "content_sha256": sha, "manifest_sha256": sha,
    }
    viol = [m for m in norm["units"] if METRICS[m].kind.startswith("violation")]
    comps = sorted({m.rsplit("_", 1)[1] for m in viol})
    info = UploadInfo(dataset_id=dataset_id, sha256=sha, metric_ids=frozenset(norm["units"]),
                      limits_basis=norm["limits_basis"], limits=tuple((c, lim[c]) for c in comps),
                      config_keys=tuple(c["results_key"] for c in configs))
    return Catalog(data), info, ScenarioIds([s["id"] for s in norm["scenarios"]])


# --------------------------------------------------------------------------------------------- documentation
def json_schema() -> dict:
    """A JSON Schema (draft 2020-12) of the format, generated from the rules above so the two cannot drift
    (docs/import_format.schema.json is this, written out; a test keeps them equal). The schema cannot express every
    rule (one value per listed metric, limits for each component with violation metrics, plausible ranges, the
    BSM2 limits test); validate() is the authority and docs/IMPORT_FORMAT.md lists the rest."""
    allowed = [m for m in METRICS if not METRICS[m].derived and m in CATALOG_METRIC_IDS]
    num = {"type": "number"}
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://github.com/Kadaru242003/processguard/docs/import_format.schema.json",
        "title": FORMAT, "type": "object", "additionalProperties": False,
        "required": sorted(TOP_KEYS - {"simulator"}),
        "properties": {
            "format": {"const": FORMAT},
            "protocol": {"const": "BSM2"},
            "simulator": {"type": "string", "pattern": "^" + NOTE.pattern + "$"},
            "evaluation_window_d": {"type": "object", "additionalProperties": False, "required": ["start_d", "span_d"],
                                    "properties": {"start_d": {**num, "minimum": 0, "maximum": 1e5},
                                                   "span_d": {**num, "minimum": 1, "maximum": 3660}}},
            "effluent_limits_g_m3": {"type": "object", "additionalProperties": False,
                                     "properties": {c: {**num, "exclusiveMinimum": 0, "maximum": 1e4}
                                                    for c in VIOLATION_COMPONENTS}},
            "units": {"type": "object", "additionalProperties": False, "required": list(REQUIRED_METRICS),
                      "properties": {m: {"const": METRICS[m].unit or "dimensionless"} for m in allowed}},
            "scenarios": {"type": "array", "minItems": MIN_SCENARIOS, "maxItems": MAX_SCENARIOS,
                          "items": {"type": "object", "additionalProperties": False, "required": ["id", "label"],
                                    "properties": {"id": {"type": "string", "pattern": "^" + SCENARIO_ID.pattern + "$"},
                                                   "label": {"type": "string", "pattern": "^" + LABEL.pattern + "$"}}}},
            "configs": {"type": "array", "minItems": 2, "maxItems": 2,
                        "items": {"type": "object", "additionalProperties": False, "required": ["key", "timestep_min"],
                                  "properties": {"key": {"enum": sorted(CONFIG_KEYS)},
                                                 "timestep_min": {"enum": sorted(ts for _, ts in CONFIG_KEYS.values())}},
                                  "oneOf": [{"properties": {"key": {"const": k}, "timestep_min": {"const": ts}}}
                                            for k, (_, ts) in CONFIG_KEYS.items()]}},
            "values": {"type": "object",
                       "patternProperties": {"^[A-Z][0-9]{2,3}/[AB]$": {
                           "type": "object", "additionalProperties": False,
                           "properties": {m: num for m in allowed}}},
                       "additionalProperties": False},
        },
    }
