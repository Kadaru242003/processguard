"""M4 boundaries: the default path stays offline, the model pins are exact, the catalogue snapshot is intact."""
import ast
import hashlib
import json
import subprocess
import sys
import unittest

from _support import ROOT

from processguard import model_config

PKG = ROOT / "processguard"
SNAP = ROOT / "evals" / "m4" / "catalogue"


class OfflineDefault(unittest.TestCase):
    def test_default_server_path_never_loads_a_network_client(self):
        code = ("import sys; import processguard.server.api as a; p, n = a.provider_from_env({}); "
                "a.App; print(p.name, 'urllib.request' in sys.modules, 'processguard.hf_router' in sys.modules)")
        out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.stdout.split(), ["mock", "False", "False"], out.stderr)

    def test_only_hf_router_imports_network_modules(self):
        net = {"socket", "urllib.request", "urllib.error", "http.client", "ssl", "requests", "httpx", "aiohttp"}
        users = set()
        for f in PKG.rglob("*.py"):
            for n in ast.walk(ast.parse(f.read_text())):
                mods = [a.name for a in n.names] if isinstance(n, ast.Import) else \
                    [n.module or ""] if isinstance(n, ast.ImportFrom) else []
                if any(m in net for m in mods):
                    users.add(f.name)
        self.assertEqual(users, {"hf_router.py"})

    def test_hf_router_is_imported_lazily(self):
        for f in PKG.rglob("*.py"):
            if f.name == "hf_router.py":
                continue
            tree = ast.parse(f.read_text())
            top = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
            self.assertFalse(any("hf_router" in (getattr(n, "module", "") or "") or
                                 any("hf_router" in a.name for a in n.names) for n in top), f.name)


class Pins(unittest.TestCase):
    def test_exact_provider_pinned_ids(self):
        self.assertEqual({k: s.pinned_id for k, s in model_config.CANDIDATES.items()},
                         {"qwen": "Qwen/Qwen4-35B-A3B:deepinfra",
                          "deepseek": "deepseek-ai/DeepSeek-V4.1-Flash-1017:cohere"})

    def test_the_selection_is_the_frozen_one_and_rests_on_recorded_probe_evidence(self):
        # Until the freeze (Dec 17, 2026, commit b13f1f9) no model was selected and no probe file existed; this test
        # checked that state then. After the freeze it checks that the selection is exactly the one FREEZE.json
        # records, backed by the probe file it hashes, and still not by any boolean flag. Earlier probe runs from the
        # same day are kept as a record; the one the freeze names must be the newest, so none came after it.
        fz = json.loads((ROOT / "evals/m4/FREEZE.json").read_text())
        self.assertEqual(model_config.SELECTED, fz["selected"])
        self.assertEqual(model_config.CANDIDATES[model_config.SELECTED].pinned_id, fz["pinned_id"])
        self.assertFalse(any(hasattr(s, "structured_output_verified") for s in model_config.CANDIDATES.values()))
        frozen = ROOT / fz["probe"]["path"]
        self.assertTrue(frozen.is_file())
        self.assertEqual(hashlib.sha256(frozen.read_bytes()).hexdigest(), fz["probe"]["sha256"])
        sys.path.insert(0, str(ROOT / "evals" / "m4"))
        import freeze
        self.assertEqual(freeze.validate_probe(frozen, model_config.CANDIDATES[model_config.SELECTED]), [])
        stamp = lambda p: json.loads(p.read_text())["started_utc"]   # noqa: E731
        probes = sorted((ROOT / "evals/m4/results").glob("probe_*.json"))
        self.assertIn(frozen, probes)
        self.assertLessEqual(stamp(frozen), fz["frozen_at_utc"])
        for p in probes:
            if p != frozen:
                self.assertLess(stamp(p), stamp(frozen), p.name)
                self.assertLess(p.name, frozen.name)

    def test_snapshot_matches_config(self):
        meta = json.loads((SNAP / "snapshot_meta.json").read_text())
        raw = (SNAP / meta["raw_file"]).read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), meta["raw_sha256"])
        self.assertEqual(meta["retrieved_at_utc"], model_config.SNAPSHOT_RETRIEVED_AT)
        self.assertFalse(meta["authenticated"])
        by = {c["pinned_id"]: c["provider_entry"] for c in meta["candidates"]}
        for s in model_config.CANDIDATES.values():
            entry = by[s.pinned_id]
            self.assertEqual(entry["pricing"]["input"], s.catalogue_price.input_per_m)
            self.assertEqual(entry["pricing"]["output"], s.catalogue_price.output_per_m)
            self.assertIn("response_format", entry["supported_parameters"])


if __name__ == "__main__":
    unittest.main()
