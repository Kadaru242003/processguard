"""M2 boundaries: only the store writes files, no outbound network or paid-provider code, loopback-only server,
protected research files unchanged."""
import ast
import hashlib
import unittest

from _support import RESEARCH_DIR, ROOT

PKG = ROOT / "processguard"
WRITE_CALLS = {"write_text", "write_bytes", "mkdir", "unlink", "rmdir", "rename", "rmtree", "makedirs", "touch"}  # str.replace excluded
NET_MODULES = {"socket", "urllib", "urllib.request", "http.client", "requests", "httpx", "aiohttp", "ssl",
               "subprocess", "anthropic", "openai"}
# M4 (deliberate change): exactly one module may open outbound connections, the opt-in Hugging Face Router client.
# socket: exception classes only (gaierror), to tell a request that provably never left from one that may have run
M4_NET_MODULE, M4_NET_ALLOWED = "hf_router.py", ("urllib.request", "urllib.error", "socket")
PROTECTED = {  # full SHA-256 of protected research files (prefixes recorded in the M1/M2 boundaries)
    "results/results.json": "e8483266",
    "results/summary_tables.md": "7c4f73f5",
    "FEASIBILITY_REPORT.md": "d26cb526",
    "README.md": "f81afe66",
    "phase2_validation/VALIDATION_REPORT.md": "8478bd2b",
    "phase2_validation/strategy_robustness/results.json": "5776012e",
    "phase2_validation/strategy_robustness/RESULTS.md": "b803dc03",
}


def py_files():
    return sorted(PKG.rglob("*.py"))


class TestM2Boundaries(unittest.TestCase):
    def test_only_store_writes(self):
        offenders = []
        for f in py_files():
            tree = ast.parse(f.read_text())
            for n in ast.walk(tree):
                if isinstance(n, ast.Call):
                    name = getattr(n.func, "attr", getattr(n.func, "id", ""))
                    is_open_w = name == "open" and any(isinstance(a, ast.Constant) and isinstance(a.value, str)
                                                       and any(m in a.value for m in "wax+") for a in n.args[1:2])
                    if (name in WRITE_CALLS or is_open_w) and f.name != "store.py":
                        offenders.append(f"{f.relative_to(ROOT)}:{n.lineno} {name}")
        self.assertEqual(offenders, [])

    def test_no_outbound_network_or_paid_provider(self):
        offenders = []
        for f in py_files():
            for n in ast.walk(ast.parse(f.read_text())):
                mods = [a.name for a in n.names] if isinstance(n, ast.Import) else \
                    [n.module or ""] if isinstance(n, ast.ImportFrom) else []
                allowed = ("http.server", "urllib.parse") + (M4_NET_ALLOWED if f.name == M4_NET_MODULE else ())
                offenders += [f"{f.relative_to(ROOT)}: {m}" for m in mods if m.split(".")[0] in
                              {x.split(".")[0] for x in NET_MODULES} and m not in allowed]
        self.assertEqual(offenders, [])

    def test_server_binds_loopback_only(self):
        src = (PKG / "server" / "api.py").read_text()
        self.assertIn('def serve(app: App, host: str = "127.0.0.1"', src)
        self.assertIn('os.environ.get("PG_BIND_HOST", "127.0.0.1")', src)
        self.assertNotIn("0.0.0.0", src)

    def test_bind_host_override_ignored_outside_container(self):
        """M3: PG_BIND_HOST is honoured only inside a container; on the host it always falls back to loopback."""
        import os
        from pathlib import Path
        from unittest import mock
        from processguard.server import api
        if any(Path(m).exists() for m in api.CONTAINER_MARKERS):
            self.skipTest("running inside a container")
        with mock.patch.dict(os.environ, {"PG_BIND_HOST": "0.0.0.0"}):
            os.environ.pop("SPACE_ID", None)
            self.assertEqual(api.bind_host(), "127.0.0.1")

    def test_bind_host_override_honoured_on_hf_space(self):
        """Deploy: a Hugging Face Space sets SPACE_ID and has no marker file; there PG_BIND_HOST is honoured."""
        import os
        from unittest import mock
        from processguard.server import api
        with mock.patch.dict(os.environ, {"PG_BIND_HOST": "0.0.0.0", "SPACE_ID": "user/processguard"}):
            self.assertEqual(api.bind_host(), "0.0.0.0")
        with mock.patch.dict(os.environ, {"PG_BIND_HOST": "0.0.0.0", "SPACE_ID": "  "}):
            if not any(os.path.exists(m) for m in api.CONTAINER_MARKERS):
                self.assertEqual(api.bind_host(), "127.0.0.1")

    def test_compose_publishes_on_loopback_only(self):
        """M3: the only published port in docker-compose.yml is bound to the host's 127.0.0.1."""
        import re
        compose = (ROOT / "docker-compose.yml").read_text()
        ports = re.findall(r'^\s*-\s*"([^"]+)"\s*$', compose.split("ports:", 1)[1].split("volumes:", 1)[0], re.M)
        self.assertTrue(ports)
        for p in ports:
            self.assertTrue(p.startswith("127.0.0.1:"), p)

    def test_providers_are_mock_only(self):
        from processguard import providers
        names = {c.__name__ for c in vars(providers).values() if isinstance(c, type)}
        self.assertTrue({"MockProvider", "FaultInjectingProvider"} <= names)
        self.assertFalse({n for n in names if n.lower().startswith(("anthropic", "openai", "claude", "gpt"))})

    @unittest.skipUnless((RESEARCH_DIR / "results" / "results.json").exists(), "research directory not available")
    def test_protected_research_files_unchanged(self):
        for rel, prefix in PROTECTED.items():
            h = hashlib.sha256((RESEARCH_DIR / rel).read_bytes()).hexdigest()
            self.assertTrue(h.startswith(prefix), f"{rel} changed: {h}")


if __name__ == "__main__":
    unittest.main()
