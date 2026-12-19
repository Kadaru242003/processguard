"""M5 P0 competition-readiness fixes: backend facts the frontend now relies on, and the demo storage configuration.
Offline: in-memory stores, a transport that refuses to be called, no token, no network."""
import json
import re
import unittest

import _m2
from _support import ROOT, catalog
from test_m2_api import Server
from test_m4_hf_provider import Base, FakeRouter, interp_obj, ok_interp, timeout

from processguard import model_config
from processguard.budget import Ledger
from processguard.hf_router import HFRouterProvider

D07 = "Among S100 and S125, which has lower OCI?"


def no_network(*a, **k):
    raise AssertionError("network must not be used")


class HealthReportsTheConfiguredModel(unittest.TestCase):
    """P0-1: the header reads the configured model from /healthz instead of assuming a mock."""

    def test_mock(self):
        s = Server()
        try:
            _, h, _ = s.req("GET", "/healthz")
        finally:
            s.close()
        self.assertEqual((h["provider"], h["model_mode"], h["model"]), ("mock", "mock", "grammar-template-v1"))
        self.assertFalse(h["circuit_breaker"]["open"])

    def test_hf_provider_reports_its_pinned_id_without_calling_it(self):
        spec = model_config.CANDIDATES["qwen"]
        s = Server(provider=HFRouterProvider(spec, Ledger(":memory:"), transport=no_network))
        try:
            _, h, _ = s.req("GET", "/healthz")
        finally:
            s.close()
        self.assertEqual((h["provider"], h["model_mode"], h["model"]),
                         ("huggingface", "provider", "Qwen/Qwen4-35B-A3B:deepinfra"))


class PerAnalysisModelUsage(Base):
    """P0-1: the four sources the Run facts panel distinguishes come from the server, per stage."""

    def src(self, store, aid):
        return {k: v["source"] for k, v in self.usage(store, aid).items()}

    def test_mock(self):
        store, orch = _m2.mem_orch()
        aid = _m2.run_text(orch, D07)
        from processguard.server.api import App
        self.assertEqual({k: v["source"] for k, v in App.model_usage(type("A", (), {"store": store})(), aid).items()},
                         {"interpret": "mock", "explain": "mock"})

    def test_verified_unverified_and_fallback(self):
        obj = interp_obj(objective={"metric": "OCI", "direction": "minimize", "source_span": "lower OCI"},
                         comparison_requested=True, scenarios={"ids": ["S100", "S125"], "source_span": "S100 and S125"})
        store, orch, _ = self.make(FakeRouter(interpret=[ok_interp(obj)]))
        self.assertEqual(self.src(store, self.run_text(orch, D07))["interpret"], "real_model")
        store, orch, _ = self.make(FakeRouter(interpret=[ok_interp(obj, headers={})]))
        self.assertEqual(self.src(store, self.run_text(orch, D07))["interpret"], "real_model_unverified")
        store, orch, _ = self.make(FakeRouter(interpret=[timeout]))
        u = self.usage(store, self.run_text(orch, D07))["interpret"]
        self.assertEqual((u["source"], u["fallback_reason"]), ("deterministic_fallback", "LLM_TIMEOUT"))


class RankingClaimFieldsForTies(unittest.TestCase):
    """P0-3: the All Metrics "Lowest" cell is computed from these existing claim fields only."""

    @classmethod
    def setUpClass(cls):
        store, orch = _m2.mem_orch()
        aid = _m2.run_text(orch, D07)
        res = orch._analysis(aid)
        cls.rank = {c.metric_id: c for c in res.claims if c.type == "ranking"}
        cls.val = {(c.scenario_id, c.metric_id): c.value for c in res.claims if c.type == "metric_value"}

    def verdict(self, m):
        """Python mirror of web/src/components/Results.tsx lowestVerdict."""
        r = self.rank[m]
        tied = r.detail["tied_with_best"]
        if r.detail["best_is_material"] is not False or len(tied) < 2:
            return "best"
        vals = [self.val[(s, m)] for s in tied]
        return "tie" if all(v == vals[0] for v in vals) else "immaterial"

    def test_exact_ties(self):
        for m in ("ME", "viol_days_COD"):
            self.assertEqual(self.val[("S100", m)], self.val[("S125", m)], m)
            self.assertEqual(self.verdict(m), "tie", m)

    def test_material_winners_unchanged(self):
        for m in ("OCI", "EQI", "AE", "viol_days_SNH", "viol_days_Ntot"):
            self.assertEqual(self.verdict(m), "best", m)
        self.assertEqual(self.rank["OCI"].value, "S100")

    def test_no_numeric_hair_split_is_a_winner(self):
        for m in ("PE", "viol_days_BOD5", "viol_days_TSS"):
            self.assertNotEqual(self.val[("S100", m)], self.val[("S125", m)], m)
            self.assertIn(self.verdict(m), ("immaterial", "best"), m)
            if self.verdict(m) == "best":   # a winner must clear the catalogue materiality threshold
                self.assertTrue(self.rank[m].detail["best_is_material"], m)


class FrontendSources(unittest.TestCase):
    """Guards against the specific regressions fixed in M5 (behaviour itself is covered by Playwright)."""

    def read(self, rel):
        return (ROOT / rel).read_text()

    def test_header_model_label_is_not_hard_coded(self):
        app = self.read("web/src/App.tsx")
        self.assertNotIn("deterministic mock", app)
        self.assertIn("headerModelLabel(health)", app)

    def test_comparison_is_not_described_as_feasibility(self):
        tr = self.read("web/src/components/Trace.tsx")
        branch = tr[tr.index("export function outcomeDesc"):]
        branch = branch[:branch.index("\n}\n")]
        comp = branch[:branch.index("return { icon: FlagCheckered, tone: p.class === 'INFEASIBLE'")]
        self.assertIn("COMPARISON_ONLY", comp)
        shown = re.sub(r"\$\{[^}]*\}", "", comp)           # visible text only, not field names
        self.assertNotIn("feasib", shown.replace("feasible_set?", ""))

    def test_run_facts_use_per_analysis_usage(self):
        an = self.read("web/src/pages/Analysis.tsx")
        self.assertIn("summary.model_usage", an)
        self.assertNotIn("Model: {summary.provider} ({summary.model})", an)


class DemoStorageConfig(unittest.TestCase):
    """P0-4: the final-demo compose file mounts a named volume and refuses to look healthy when storage is ephemeral."""

    @classmethod
    def setUpClass(cls):
        cls.y = (ROOT / "docker-compose.demo.yml").read_text()

    def test_named_volume_at_data(self):
        self.assertIn("- processguard-demo-data:/data", self.y)
        self.assertRegex(self.y, r"(?m)^volumes:\n  processguard-demo-data:\n    name: processguard-demo-data$")

    def test_separate_from_the_m3_stack(self):
        self.assertRegex(self.y, r"(?m)^name: processguard-demo\b")
        self.assertIn("container_name: processguard-demo", self.y)
        self.assertNotIn("processguard-data:/data", self.y)

    def test_loopback_only_and_durable_healthcheck(self):
        self.assertIn('"127.0.0.1:8080:8000"', self.y)
        self.assertIn("h['persistence']['mode']=='durable'", self.y)

    def test_no_secret_value_and_mock_default(self):
        self.assertRegex(self.y, r"(?m)^      - HF_TOKEN$")       # passed by name only
        self.assertNotRegex(self.y, r"HF_TOKEN\s*[=:]\s*\S")
        self.assertNotRegex(self.y, r"hf_[A-Za-z0-9]{8,}")
        self.assertIn("PG_LLM_MODE=${PG_LLM_MODE:-mock}", self.y)


if __name__ == "__main__":
    unittest.main()
