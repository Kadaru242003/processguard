"""Read-only, checksum-verified evidence catalog of precomputed BSM2 results.

The catalog is the only source of scenario values. It contains three precomputed aeration
configurations (S075, S100, S125) in four evidence configurations. There is no simulator, no
interpolation and no optimizer anywhere in this package.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from .metrics import DERIVED_INPUTS, METRICS, UnsupportedMetricError

CATALOG_VERSION = "1.0.0"
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CATALOG = ROOT / "evidence" / "catalog.v1.json"
VENDORED_RESULTS = ROOT / "evidence" / "source" / "strategy_robustness_results.json"

SCENARIOS = [
    {"id": "S075", "label": "0.75x aeration", "kla": [0.0, 0.0, 90.0, 90.0, 45.0], "kind": "precomputed"},
    {"id": "S100", "label": "1.00x aeration (BSM2 open-loop default)", "kla": [0.0, 0.0, 120.0, 120.0, 60.0],
     "kind": "precomputed"},
    {"id": "S125", "label": "1.25x aeration", "kla": [0.0, 0.0, 150.0, 150.0, 75.0], "kind": "precomputed"},
]
CONVERGENCE_NOTE = "1-minute convergence has not been established (only 1- and 15-minute steps were run)."
CONFIGS = [
    {"id": "ref_1min", "results_key": "A", "routing": "matlab_reference", "qbypassplant": 0, "timestep_min": 1,
     "role": "primary", "convergence_note": CONVERGENCE_NOTE},
    {"id": "ref_15min", "results_key": "B", "routing": "matlab_reference", "qbypassplant": 0, "timestep_min": 15,
     "role": "timestep sensitivity", "convergence_note": CONVERGENCE_NOTE},
    {"id": "pkg_1min", "results_key": "C", "routing": "package_default", "qbypassplant": 1, "timestep_min": 1,
     "role": "routing sensitivity", "convergence_note": CONVERGENCE_NOTE},
    {"id": "pkg_15min", "results_key": "D", "routing": "package_default", "qbypassplant": 1, "timestep_min": 15,
     "role": "routing and timestep sensitivity (equals Phase 1 setup)", "convergence_note": CONVERGENCE_NOTE},
]
DEFAULT_CONFIG = "ref_1min"

LIMITATIONS = [
    {"id": "L1", "text": "Research prototype; simulation only; not for operating a real plant."},
    {"id": "L2", "text": "This analysis screened previously simulated operating scenarios: stored BSM2 open-loop "
                         "results (bsm2-python 0.0.16, one dynamic influent, three precomputed aeration "
                         "configurations). The simulator was not run for this request, and other aeration settings "
                         "cannot be evaluated."},
    {"id": "L3", "text": "The primary configuration uses MATLAB-reference storm-bypass routing at a 1-minute step. "
                         + CONVERGENCE_NOTE},
    {"id": "L4", "text": "Violation durations are modeled time above configured BSM2 benchmark thresholds in a "
                         "363.99-day window. They are not evidence of regulatory compliance or real-world safety."},
    {"id": "L5", "text": "Rankings are among the three tested scenarios only. No optimizer was used, and no optimal "
                         "configuration is claimed."},
    {"id": "L6", "text": "Robustness labels come from a 12-cell experiment (2 timesteps x 2 routings). TSS, COD and "
                         "BOD5 rankings are inconclusive."},
    {"id": "L7", "text": "OCI is a dimensionless BSM2 index, not a monetary cost. The energy subtotal AE+PE+ME is a "
                         "derived modeled quantity, not metered electricity. The setup is not validated for "
                         "absolute agreement with published BSM2 results in its package defaults."},
]


class CatalogIntegrityError(RuntimeError):
    pass


class UnsupportedScenarioError(KeyError):
    """Raised for any scenario that is not one of the precomputed configurations. No interpolation exists."""


class UnsupportedConfigError(KeyError):
    pass


def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


# Generated, non-content fields. They are kept in the file but excluded from the content hash (D-31),
# so rebuilding unchanged evidence yields the same hash. Source checksums are content and stay hashed.
NON_CONTENT_KEYS = ("manifest_sha256", "content_sha256", "build_metadata")


def content_hash(data: dict) -> str:
    body = {k: v for k, v in data.items() if k not in NON_CONTENT_KEYS}
    return hashlib.sha256(canonical_json(body).encode()).hexdigest()


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@dataclass(frozen=True)
class CellValue:
    value: float
    json_paths: tuple[str, ...]
    derived_formula: str | None = None


class Catalog:
    """Immutable view of catalog.v1.json. Construct with Catalog.load()."""

    def __init__(self, data: dict, path: Path | None = None):
        self._d = data
        self.path = path
        self.scenarios = {s["id"]: MappingProxyType(s) for s in data["scenarios"]}
        self.configs = {c["id"]: MappingProxyType(c) for c in data["configs"]}

    # ---------------------------------------------------------------- loading and integrity
    @classmethod
    def load(cls, path: Path = DEFAULT_CATALOG, vendored: Path = VENDORED_RESULTS) -> "Catalog":
        data = json.loads(Path(path).read_text())
        h = content_hash(data)
        if h != data.get("content_sha256") or h != data.get("manifest_sha256"):
            raise CatalogIntegrityError("catalog content hash mismatch")
        results_entry = data["source_files"][0]
        if sha256_file(vendored) != results_entry["sha256"]:
            raise CatalogIntegrityError("vendored results.json does not match the recorded SHA-256")
        return cls(data, Path(path))

    # ---------------------------------------------------------------- metadata
    @property
    def manifest_sha256(self) -> str:
        """Deterministic content hash (alias of content_sha256)."""
        return self._d["content_sha256"]

    @property
    def content_sha256(self) -> str:
        return self._d["content_sha256"]

    @property
    def build_metadata(self) -> dict:
        return dict(self._d.get("build_metadata", {}))

    @property
    def results_file(self) -> dict:
        return dict(self._d["source_files"][0])

    @property
    def evaluation_window(self) -> dict:
        return dict(self._d["evaluation_window"])

    @property
    def thresholds(self) -> dict:
        return dict(self._d["thresholds"])

    @property
    def robustness(self) -> dict:
        return self._d["robustness"]

    @property
    def limitations(self) -> list[dict]:
        return list(self._d["limitations"])

    @property
    def raw(self) -> dict:
        return self._d

    def scenario(self, sid: str):
        if sid not in self.scenarios:
            raise UnsupportedScenarioError(
                f"{sid!r} is not a precomputed configuration; supported: {sorted(self.scenarios)}. "
                "No interpolation or extrapolation is performed.")
        return self.scenarios[sid]

    def config(self, cid: str):
        if cid not in self.configs:
            raise UnsupportedConfigError(f"{cid!r}; supported: {sorted(self.configs)}")
        return self.configs[cid]

    def config_by_key(self, key: str):
        for c in self.configs.values():
            if c["results_key"] == key:
                return c
        raise UnsupportedConfigError(key)

    def provenance(self, sid: str, cid: str) -> dict:
        self.scenario(sid), self.config(cid)
        return dict(self._d["provenance"][f"{sid}/{cid}"])

    # ---------------------------------------------------------------- values
    def value(self, sid: str, cid: str, metric_id: str) -> CellValue:
        self.scenario(sid), self.config(cid)
        if metric_id not in METRICS:
            raise UnsupportedMetricError(metric_id)
        prefix = self._d["provenance"][f"{sid}/{cid}"]["json_pointer_prefix"]
        if metric_id in DERIVED_INPUTS:
            parts = DERIVED_INPUTS[metric_id]
            vals = [self._d["values"][f"{sid}/{cid}"][p] for p in parts]
            total = 0.0
            for v in vals:
                total += v
            return CellValue(total, tuple(f"{prefix}/{p}" for p in parts), METRICS[metric_id].formula)
        cell = self._d["values"][f"{sid}/{cid}"]
        if metric_id not in cell:  # Dec 19: an uploaded dataset may hold a subset of the metrics
            raise UnsupportedMetricError(metric_id)
        return CellValue(cell[metric_id], (f"{prefix}/{metric_id}",))

    def decision_for_metric(self, metric_id: str) -> tuple[str, dict] | None:
        for did, d in self._d["robustness"]["decisions"].items():
            if d["metric"] == metric_id:
                return did, d
        return None
