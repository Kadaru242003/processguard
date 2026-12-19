"""Shared test fixtures. The original research results.json is read (never written) for golden comparison."""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from processguard.catalog import Catalog  # noqa: E402

RESEARCH_DIR = Path(os.environ.get("PG_RESEARCH_DIR", ROOT.parent / "ProcessGuard-Feasibility")).resolve()
RESEARCH_RESULTS = RESEARCH_DIR / "phase2_validation" / "strategy_robustness" / "results.json"
RESEARCH_AVAILABLE = RESEARCH_RESULTS.exists()

RESULTS_SHA256 = "5776012ea842e61bdee1313ed67a69bb7d73a24a88bc568c4bb54bf7d39ab37a"
# The repository ships a byte-identical copy of the original research results (same SHA-256), so the golden-value,
# provenance and tool tests run on a fresh clone. When the separate research checkout is present it is used instead.
VENDORED_RESULTS_COPY = ROOT / "evidence" / "source" / "strategy_robustness_results.json"
ORIGINAL_RESULTS = RESEARCH_RESULTS if RESEARCH_AVAILABLE else VENDORED_RESULTS_COPY
INFLUENT_SHA256 = "dd003efb0bcec3bb1da5bd8ba4febdbcaf05643ba8898e5eaade805747d68a8b"

# Full SHA-256 of run artifacts, as recorded in phase3a_design/PHASE3A_REVIEW.md §5 (2026-12-13).
RUN_NPZ_SHA256 = {
    "R01_S075_matlab_1min": "9ce5fdf709586847637c01400544069be9c21ea3ceb58a1075dcb2ea402b2cf1",
    "R02_S100_matlab_1min": "2808bec240bfe789ea439f21eff43c3b1a2bf20c934f17d9b8b63b7107b0a54d",
    "R03_S125_matlab_1min": "46974b7df163fe7971a3229b59bf38a0a0ac9c74d942e40b47ec445253cdd33c",
    "R04_S075_matlab_15min": "4ca82dab85c0f4d0211c798a2b8eecab9b4dee721bd9c424138ca639e736eda7",
    "R05_S100_matlab_15min": "80ce87af0d56a83f7ee4e9999511da5a1d709658a6b6c3ccd8bce47d924172c5",
    "R06_S125_matlab_15min": "2baaf0db07085add5d63555deffd3e4a3254f33cd0758dc6393220d1cda101f0",
    "R07_S075_package_1min": "7f9b4248c4e2599ccbcd29cdd87351ad2c9fcac205e511381694d3bf52c53881",
    "R08_S125_package_1min": "b4b4ee33b0a793fedb9899deafa4c554f356b05aca766c59515f763673a861d2",
    "R09_S075_package_15min": "554aadaf7b5bcd46a9a0aa91dcfc0ded0e6bd5a877798f2b0a2c7dd1477dc1fe",
    "R10_S125_package_15min": "d9693a93780b8cc2fee7edeb6528b8ec036d4bbf69cf60f54a1006edaa3fe502",
    "baseline_raw": "b8a862df6b4ef368eb1eabc66e59db530764440fab76634f374cd90c5905120a",
    "step_1min": "fc74411086988ec01c8cfd764b43ae83a331c385a9ec46fd154bb6b3c98362c2",
}
POST_HOC = {"R08_S125_package_1min", "R09_S075_package_15min", "R10_S125_package_15min", "baseline_raw", "step_1min"}

_CAT = None


def catalog() -> Catalog:
    global _CAT
    if _CAT is None:
        _CAT = Catalog.load()
    return _CAT


def original_results() -> dict:
    if not ORIGINAL_RESULTS.exists():
        raise FileNotFoundError(f"original research results.json not found at {ORIGINAL_RESULTS}; "
                                "set PG_RESEARCH_DIR. Golden tests require the original file.")
    return json.loads(ORIGINAL_RESULTS.read_bytes())


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def resolve_pointer(doc: dict, pointer: str):
    cur = doc
    for tok in pointer.lstrip("/").split("/"):
        cur = cur[tok.replace("~1", "/").replace("~0", "~")]
    return cur
