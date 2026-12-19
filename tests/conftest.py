"""Pytest hook for running without the separate BSM2 research checkout.

A few tests compare ProcessGuard's catalogue with the original BSM2 research results, which live in a separate
checkout (PG_RESEARCH_DIR, by default ../ProcessGuard-Feasibility). That checkout is not part of this repository, but
its results file is: evidence/source/strategy_robustness_results.json is a byte-identical copy (same SHA-256, checked
by test_catalog_integrity), so the golden-value, provenance and tool tests run on a fresh clone and in CI.

Only the tests in NEEDS_RESEARCH_DIR, which hash files that exist only inside the research checkout (run artifacts and
source scripts), are skipped when it is missing, with that reason shown. The list is explicit on purpose, so nothing
else can be skipped by accident.
"""
from __future__ import annotations

import pytest

from _support import RESEARCH_AVAILABLE

# Tests that read files inside the research checkout itself (run artifacts, source files), not only its results.
NEEDS_RESEARCH_DIR = {
    "tests/test_catalog_integrity.py::CatalogIntegrity::test_every_recorded_source_file_hash_matches_disk",
    "tests/test_catalog_integrity.py::CatalogIntegrity::test_run_artifact_hashes_and_recording_status",
}


def pytest_collection_modifyitems(config, items):
    """Without the research checkout, skip (with a stated reason) only the tests that hash files inside it. The
    results file itself ships as a byte-identical copy (same SHA-256) in evidence/source, so the golden-value,
    provenance and tool tests run everywhere, in CI too (Dec 17; PG_CI_WITHOUT_RESEARCH is kept for compatibility)."""
    if RESEARCH_AVAILABLE:
        return
    mark = pytest.mark.skip(reason="hashes files inside the separate BSM2 research checkout (PG_RESEARCH_DIR), "
                                   "which is not part of this repository")
    for item in items:
        if item.nodeid in NEEDS_RESEARCH_DIR:
            item.add_marker(mark)
