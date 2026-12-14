"""D-31: the catalog content hash is deterministic and excludes generated build metadata."""
import copy
import sys
import unittest

from _support import ORIGINAL_RESULTS, RESEARCH_DIR, ROOT, catalog

from processguard.catalog import Catalog, CatalogIntegrityError, content_hash

sys.path.insert(0, str(ROOT / "tools"))


class TestDeterministicHash(unittest.TestCase):
    def test_stored_hash_matches_recomputation(self):
        c = catalog()
        self.assertEqual(content_hash(c.raw), c.content_sha256)
        self.assertEqual(c.manifest_sha256, c.content_sha256)
        self.assertIn("built_at", c.build_metadata)

    def test_build_timestamp_not_in_hash(self):
        raw = copy.deepcopy(catalog().raw)
        h = content_hash(raw)
        raw["build_metadata"]["built_at"] = "1999-01-01T00:00:00Z"
        self.assertEqual(content_hash(raw), h)
        self.assertNotIn("built_at", {k for k in raw if k != "build_metadata"})

    def test_source_checksum_is_in_hash(self):
        raw = copy.deepcopy(catalog().raw)
        h = content_hash(raw)
        raw["source_files"][0]["sha256"] = "0" * 64
        self.assertNotEqual(content_hash(raw), h)
        raw = copy.deepcopy(catalog().raw)
        k = sorted(raw["provenance"])[0]
        raw["provenance"][k]["npz_sha256"] = "f" * 64 if "npz_sha256" in raw["provenance"][k] else None
        self.assertNotEqual(content_hash(raw), h)

    @unittest.skipUnless(ORIGINAL_RESULTS.exists(), "research directory not available")
    def test_rebuild_twice_same_hash(self):
        import build_evidence_pack as b
        c1, _ = b.build(RESEARCH_DIR)
        c2, _ = b.build(RESEARCH_DIR)
        self.assertEqual(c1["content_sha256"], c2["content_sha256"])
        self.assertEqual(c1["content_sha256"], catalog().content_sha256)  # unchanged evidence -> committed hash

    def test_tampered_catalog_rejected(self):
        import json
        import tempfile
        from pathlib import Path
        raw = copy.deepcopy(catalog().raw)
        raw["thresholds"] = {**raw["thresholds"], "_tamper": 1}
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "cat.json"
            p.write_text(json.dumps(raw))
            with self.assertRaises(CatalogIntegrityError):
                Catalog.load(p)


if __name__ == "__main__":
    unittest.main()
