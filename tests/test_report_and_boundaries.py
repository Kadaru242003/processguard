import re
import unittest
from pathlib import Path

from _support import ROOT, catalog
from processguard.analysis import run_analysis
from processguard.metrics import METRICS
from processguard.report import DYNAMIC_END, DYNAMIC_START, render_report
from processguard.request import AnalysisRequest, Constraint, Objective

NUM = re.compile(r"(?<![A-Za-z0-9_~])[+-]?\d[\d,]*(?:\.\d+)?")
REQUESTS = [
    AnalysisRequest(constraints=(Constraint("viol_days_SNH", "<", 10), Constraint("viol_days_Ntot", "<", 5)),
                    objective=Objective("AE")),
    AnalysisRequest(constraints=(Constraint("viol_days_SNH", "<=", 5),), objective=Objective("AE")),
    AnalysisRequest(),
    AnalysisRequest(constraints=(Constraint("EQI", "<=", 6000),), objective=Objective("OCI")),
    AnalysisRequest(constraints=(Constraint("viol_days_COD", "<=", 0.1),), config_id="pkg_15min",
                    extra_metrics=("energy_subtotal_AE_PE_ME",)),
]
FORBIDDEN = ("recommend", "safe", "compliant", "compliance", "optimal", "optimum", "guarantee", "$", "savings",
             "real-time", "sludge production", "multi-agent")


def dynamic(r: str) -> str:
    return r[r.index(DYNAMIC_START) + len(DYNAMIC_START):r.index(DYNAMIC_END)]


def strip_identifiers(s: str) -> str:
    s = re.sub(r"\[C\d+\]", "", s)
    s = re.sub(r"\bS(075|100|125)\b", "", s)
    s = re.sub(r"\b(BOD5|M[1-7])\b", "", s)
    s = re.sub(r"`[^`]*`", "", s)
    return s


class Report(unittest.TestCase):
    def test_every_number_in_results_sections_comes_from_a_claim_or_the_request(self):
        cat = catalog()
        for req in REQUESTS:
            a = run_analysis(cat, req)
            allowed = set()
            for c in a.claims:
                strs = [c.rendered] + [v for k, v in (c.constraint or {}).items() if k.startswith("rendered")]
                strs += list(c.detail.get("rendered_per_config", {}).values())
                for s in strs:
                    allowed |= set(NUM.findall(s))
            for c in a.request.constraints:
                allowed |= set(NUM.findall(c.text()))
            body = strip_identifiers(dynamic(render_report(cat, a)))
            for line in body.splitlines():
                for header_metric in METRICS:
                    line = line.replace(header_metric, "")
                for tok in NUM.findall(line):
                    self.assertIn(tok, allowed, f"untraced number {tok!r} in: {line}")

    def test_no_forbidden_terms_in_results_sections(self):
        cat = catalog()
        for req in REQUESTS:
            body = dynamic(render_report(cat, run_analysis(cat, req))).lower()
            for w in FORBIDDEN:
                self.assertNotIn(w, body, w)

    def test_limitations_and_hashes_present(self):
        cat = catalog()
        r = render_report(cat, run_analysis(cat, REQUESTS[0]))
        for lim in cat.limitations:
            self.assertIn(lim["text"], r)
        self.assertIn(cat.manifest_sha256, r)
        self.assertIn(cat.results_file["sha256"], r)
        self.assertIn("1-minute convergence has not been established", r)

    def test_deterministic(self):
        cat = catalog()
        r1 = render_report(cat, run_analysis(cat, REQUESTS[0]))
        r2 = render_report(cat, run_analysis(cat, REQUESTS[0]))
        self.assertEqual(r1, r2)


def code_only(path: Path) -> str:
    """Source with comments and string literals removed, so prose such as 'no interpolation' is not matched."""
    import io
    import tokenize
    toks = tokenize.generate_tokens(io.StringIO(path.read_text()).readline)
    return " ".join(t.string for t in toks if t.type not in (tokenize.COMMENT, tokenize.STRING))


class Boundaries(unittest.TestCase):
    SRC = sorted((ROOT / "processguard").glob("*.py"))

    def test_no_simulation_interpolation_optimizer_or_network(self):
        banned = [r"\bimport\s+bsm2", r"\bfrom\s+bsm2", r"interpol", r"scipy", r"numpy", r"\boptimi[sz]",
                  r"\bimport\s+(socket|urllib|http|requests)", r"\bsubprocess\b"]
        for f in self.SRC:
            text = code_only(f)
            for b in banned:
                if f.name == "hf_router.py" and b.startswith(r"\bimport\s+(socket"):
                    continue  # M4: the single, opt-in model client (checked separately in test_m4_boundaries)
                self.assertIsNone(re.search(b, text), f"{f.name}: {b}")
        self.assertIsNotNone(re.search(r"interpol", "x = interpolate(a)"))  # the scan itself works

    def test_package_never_writes_files(self):
        for f in self.SRC:
            text = f.read_text()
            self.assertIsNone(re.search(r"write_text|write_bytes|open\([^)]*['\"][wa]", text), f.name)

    def test_research_directory_is_outside_repo(self):
        from _support import RESEARCH_DIR
        self.assertNotIn(ROOT, RESEARCH_DIR.parents)
        self.assertNotIn(RESEARCH_DIR, ROOT.parents)
        self.assertNotEqual(RESEARCH_DIR, ROOT)


if __name__ == "__main__":
    unittest.main()
