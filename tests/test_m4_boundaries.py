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

    def test_no_model_selected_and_nothing_verified_before_the_live_probe(self):
        self.assertIsNone(model_config.SELECTED)
        # no boolean can mark a pair verified: only recorded probe evidence, re-validated by the freeze
        self.assertFalse(any(hasattr(s, "structured_output_verified") for s in model_config.CANDIDATES.values()))
        self.assertFalse(list((ROOT / "evals/m4/results").glob("probe_*.json")))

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
