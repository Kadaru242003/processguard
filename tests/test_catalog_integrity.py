import copy
import json
import tempfile
import unittest
from pathlib import Path

from _support import (INFLUENT_SHA256, ORIGINAL_RESULTS, POST_HOC, RESEARCH_AVAILABLE, RESEARCH_DIR, RESULTS_SHA256,
                      RUN_NPZ_SHA256, catalog, sha256)

NEEDS_CHECKOUT = ("hashes files inside the separate BSM2 research checkout (PG_RESEARCH_DIR), "
                  "not part of this repository")
from processguard.catalog import VENDORED_RESULTS, Catalog, CatalogIntegrityError, canonical_json


class CatalogIntegrity(unittest.TestCase):
    def test_manifest_verifies(self):
        cat = catalog()
        self.assertRegex(cat.manifest_sha256, r"^[0-9a-f]{64}$")

    def test_tampered_value_is_rejected(self):
        data = json.loads(Path(catalog().path).read_text())
        bad = copy.deepcopy(data)
        bad["values"]["S100/ref_1min"]["viol_days_SNH"] = 9.99
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "c.json"
            p.write_text(json.dumps(bad))
            with self.assertRaises(CatalogIntegrityError):
                Catalog.load(p)

    def test_tampered_vendored_source_is_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "r.json"
            p.write_bytes(VENDORED_RESULTS.read_bytes() + b" ")
            with self.assertRaises(CatalogIntegrityError):
                Catalog.load(vendored=p)

    def test_results_checksum_preserved(self):
        self.assertEqual(sha256(VENDORED_RESULTS), RESULTS_SHA256)
        self.assertEqual(sha256(ORIGINAL_RESULTS), RESULTS_SHA256, "original research results.json changed")
        self.assertEqual(VENDORED_RESULTS.read_bytes(), ORIGINAL_RESULTS.read_bytes())
        self.assertEqual(catalog().results_file["sha256"], RESULTS_SHA256)

    @unittest.skipUnless(RESEARCH_AVAILABLE, NEEDS_CHECKOUT)
    def test_every_recorded_source_file_hash_matches_disk(self):
        for f in catalog().raw["source_files"]:
            self.assertEqual(sha256(RESEARCH_DIR / f["path"]), f["sha256"], f["path"])

    @unittest.skipUnless(RESEARCH_AVAILABLE, NEEDS_CHECKOUT)
    def test_run_artifact_hashes_and_recording_status(self):
        prov = catalog().raw["provenance"]
        self.assertEqual(len(prov), 12)
        seen = set()
        for cell, p in prov.items():
            self.assertEqual(p["run_npz_sha256"], RUN_NPZ_SHA256[p["run_id"]], cell)
            self.assertEqual(sha256(RESEARCH_DIR / p["run_npz_path"]), p["run_npz_sha256"], cell)
            self.assertEqual(sha256(RESEARCH_DIR / p["run_json_path"]), p["run_json_sha256"], cell)
            self.assertEqual(p["hash_recorded"], "post_hoc" if p["run_id"] in POST_HOC else "at_run", cell)
            seen.add(p["run_id"])
        self.assertEqual(seen, set(RUN_NPZ_SHA256))

    def test_acceptance_all_true_and_influent(self):
        cat = catalog()
        self.assertTrue(all(v["accepted"] for v in cat.raw["acceptance"].values()))
        self.assertEqual(len(cat.raw["acceptance"]), 12)
        self.assertEqual(cat.raw["influent"]["sha256"], INFLUENT_SHA256)

    def test_no_phase1_or_package_quantities(self):
        text = canonical_json(catalog().raw["values"])
        for forbidden in ("sludge_production", "tss_disposal", "mean_DO", "get_violations", "package_final"):
            self.assertNotIn(forbidden, text)

    def test_window_recorded_per_config(self):
        w = catalog().evaluation_window
        self.assertEqual(w["start_d"], 245.0)
        self.assertAlmostEqual(w["end_d"], 608.9895833333334, places=12)
        spans = w["span_d_by_config"]
        self.assertLess(max(spans.values()) - min(spans.values()), 1e-5)  # IC-14


if __name__ == "__main__":
    unittest.main()
