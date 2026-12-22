"""Independent explanation verifier V1-V11 (code only; AGENT_AND_TOOL_SPEC §6.2).

The verifier does not trust the Explainer. It checks the explanation against the claims, the outcome and the
request, and it imports nothing from the template explainer. A failure carries one of the failure codes
from DATA_AND_API_CONTRACTS §3.7.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

from .claims import Claim, provenance_problems
from .metrics import METRICS
from .outcome import Outcome
from .request import AnalysisRequest
from . import binding, configscope, passfail, scope as sc, standing
from .scenario_ids import ACTIVE as SCENARIO_IDS, per_ids

SECTION_IDS = ("summary", "constraints", "tradeoffs", "robustness", "next_steps")
ASSERTION_KINDS = ("passes", "fails", "ranks_best", "dominated_by", "in_pareto_set", "sensitive")
PH = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")
P95_NAME = re.compile(r"\b95(?:th)?[- ]?percentile\b|\bp95\b|\bninety[- ]fifth\b", re.I)
PH_TOKEN = re.compile(r"^(C\d+)(?:\.([A-Za-z_]+))?$")
ALLOWED_FIELDS = {"constraint_result": {"threshold", "exceedance", "margin"}, "sensitivity": set("ABCD")}
# A bare value placeholder written as a limit: "{{C31}} limit", "{{C31}} d threshold", "limit of {{C31}}".
OUTCOME_PH = re.compile(r"\{\{\s*OUTCOME\s*\}\}")
SENS_FIELD = re.compile(r"\{\{\s*(C\d+)\.([ABCD])\s*\}\}")
LIMIT_NEXT_TO_VALUE = re.compile(r"\{\{\s*(?P<a>C\d+)\s*\}\}\s*\)?\s*(?:d|days?|kWh/d)?\s*(?:limit|threshold)\b|"
                                 r"\b(?:limit|threshold)\s+(?:of|is|at|=|:)?\s*\(?\{\{\s*(?P<b>C\d+)\s*\}\}", re.I)
SCEN = re.compile(rf"\b({SCENARIO_IDS.alternation})\b")
_scen = per_ids(lambda ids: re.compile(rf"\b({ids.alternation})\b"))
CONFIG_KEYS = {"ref_1min": "A", "ref_15min": "B", "pkg_1min": "C", "pkg_15min": "D"}

# V5
REC = re.compile(r"\brecommend\w*|\bshould (?:use|choose|adopt|switch to|pick|select|run|operate|go with)\b|"
                 r"\bshould be (?:used|chosen|adopted|selected|run)\b|\bbest option\b|\bgo with\b|\bis the answer\b|"
                 r"\bright choice\b|\bwe suggest\b|\bopt for\b|\bpreferred (?:option|choice|scenario)\b|"
                 r"\bclear winner\b|\bthe way to go\b", re.I)
OPERATING = re.compile(r"^\s*(?:set|switch|run|operate|adjust|increase|decrease|raise|turn|implement|deploy|use|"
                       r"choose|adopt|pick|select)\b|\byou should\b|\boperators? should\b|\bthe plant should\b", re.I)
NEGATION = re.compile(r"\b(?:not|never|no|nor|neither|cannot|without)\b|n't\b", re.I)
REC_FORBIDDEN_CLASSES = ("INFEASIBLE", "NOT_ANSWERABLE", "COMPARISON_ONLY", "FEASIBLE_NO_OBJECTIVE", "FEASIBLE_TIE")
# Phase 2A (Dec 21): a ranking verdict ("ranks best", "ranked first", "top-ranked", "comes out ahead", "is the best", "wins")
# is allowed only on the quantity the request asked to rank (its objective). With no objective, nothing was ranked, and
# the verdict is rejected whether or not a scenario is named ("which scenario ranks best" included). A verdict denied
# by its own subject ("no scenario ranks first", "none is ranked ahead") is not a verdict.
RANK_VERDICT = re.compile(
    r"\b(?:ranks?|ranked|ranking)\s+(?:as\s+)?(?:the\s+)?(?:best|first|top|highest|lowest|ahead|above|worst|last)\b|"
    r"\b(?:best|top|first|highest|lowest)[- ]ranked\b|\bcomes?\s+(?:out\s+)?(?:first|on top|ahead|top)\b|"
    r"\b(?:is|are|was|were)\s+(?:the\s+)?best\b|\b(?:performs?|does|did)\s+(?:the\s+)?best\b|"
    r"\bthe\s+best\s+(?:scenario|option|performer|choice|run|level|one)\b|\bbest[- ]performing\b|"
    r"\b(?:the\s+)?winner\b|\bwins\b|\boutperforms?\b", re.I)
RANK_DENIED = re.compile(r"\b(?:no|none|nothing|neither|not|never)\b|n't\b", re.I)
BEYOND_GOAL = re.compile(r"\boverall\b|\bglobal(?:ly)?\b|\bacross the board\b|\bin general\b|\b(?:on|in) (?:all|every) (?:metrics?|counts?|"
                         r"quantit\w+|respects?)\b", re.I)
# A partial answer (the user left a part out). Outside the closed vocabulary (scope.py) nothing passes, so what can still
# overstate it is a finite set: a whole ("all your limits", "the request") said to be covered.
_ASKED = r"(?:constraints?|limits?|requirements?|conditions?|criteria|criterion|requests?|questions?|goals?|objectives?)"
WHOLE_REQUEST = re.compile(
    rf"\b(?:your|the|this)\s+(?:[\w-]+\s+){{0,3}}?(?:requests?|questions?)\b|\byour\s+(?:[\w-]+\s+){{0,3}}?{_ASKED}\b|"
    rf"\b(?:all|every|each|both|any)\b(?:\s+[\w-]+){{0,4}}?\s+{_ASKED}\b(?! results?)|"
    rf"\bthe\s+(?:[\w-]+\s+)?(?:constraints|limits|requirements|conditions|criteria)\b(?!\s+(?:that were|which were|that was)?\s*checked)", re.I)
#: "covered" in any form; and "left out", its opposite
COVERS = re.compile(r"\b(?:satisf\w+|me(?:e)?ts?|meeting|pass(?:es|ed|ing)?|within|answer(?:s|ed|ing)?|cover(?:s|ed|ing)?|"
                    r"check(?:s|ed)?|assess(?:es|ed)?|address(?:es|ed)?|evaluated|tested|feasible)\b", re.I)
LEFT_OUT = re.compile(r"\b(?:left out|leaves? out|excluded|unchecked|unanswered|outside|omitted|skipped|missed|missing)\b", re.I)
#: Where one statement ends inside a clause: a denial or a "left out" on one side says nothing about the other side
_STATEMENT = re.compile(r"[,()\u2013\u2014]|\s-+\s|\b(?:and|or|with|as|then|yet|plus)\b", re.I)
#: "part of your question" is less than the question; "every part of your question" is not
_PART_OF = re.compile(r"(?<!every )(?<!each )(?<!any )(?<!no )\bpart of\s*$", re.I)
_MET = re.compile(r"\b(?:satisf\w+|me(?:e)?ts?|meeting|pass(?:es|ed|ing)?|feasible)\b", re.I)
_IT = re.compile(r"^\W*(?:(?:but|and|also|yet|still|though)\W+)*(?:it|this|that|they|these|those|both)\b", re.I)
_NOT = re.compile(r"\b(?:no|not|none|nothing|never|cannot|neither|nor|without)\b|n't\b", re.I)
PARTIAL_WORDS = frozenset("left out leave leaves whole full part parts partial partially unchecked unanswered excluded "
                          "condition conditions global omitted skipped".split())
#: Words about the method, read only in a clause that points at no scenario. They are not in the vocabulary of scope.py,
#: because "S075 minimizes EQI" and "it is based on less air" are claims about a scenario.
METHOD_WORDS = frozenset("minimize minimizes minimizing minimise minimising based measured explicit explicitly filtering class "
                         "bounded search satisfaction examination differentiate asserted emerged settings labelled labeled robust settle".split())
_GLOBAL_BEST = re.compile(r"\bglobal(?:ly)? (?:best|optim(?:um|al))\b", re.I)
_MORE, _LESS = r"higher|more|longer|larger|greater", r"lower|less|fewer|shorter|smaller"
RANK_OPEN_QUESTION = re.compile(r"\b(?:which|whether|what)\b", re.I)

# V6
POS = re.compile(r"\b(?:meets?|meeting|satisf(?:y|ies|ying)|pass(?:es|ing)?|within)\b", re.I)
NEG = re.compile(r"\b(?:fails?|failing|exceeds?|exceeding|violates?|violating)\b", re.I)
WITHIN_EXEMPT = re.compile(r"within (?:the )?(?:materiality|evaluation window|tested|catalog|scope)|"
                           r"\b(?:scenarios?|ones|those) that (?:satisf\w*|meet\w*|pass\w*) (?:all )?(?:of )?"
                           r"(?:your|the) (?:(?:selected )?constraints?|limits that were checked)", re.I)
CLAUSE_SPLIT = re.compile(r";|:|,\s*(?:and|but|while|whereas|although|however)\b|\b(?:but|while|whereas|although|"
                          r"however|unlike|except|compared with|compared to|than)\b", re.I)
ALL_CONFIGS = re.compile(r"\b(?:every|all|each)\b[^.]*\bconfigurations?\b", re.I)
BOTH = {"15-minute": "BD", "1-minute": "AC", "package": "CD", "MATLAB": "AB"}
SUPER_LOW = re.compile(r"\b(?:lowest|least|shortest|fewest|smallest)\b", re.I)
SUPER_HIGH = re.compile(r"\b(?:highest|longest|largest|worst)\b", re.I)
COMPARATIVE = re.compile(r"\b(lower|less|shorter|fewer|smaller|higher|more|longer|greater|larger)\b(?=[^.]*\bthan\b)", re.I)
METRIC_WORDS = [
    ("energy_subtotal_AE_PE_ME", r"aeration,? pumping,? and mixing|energy subtotal|AE\s*\+\s*PE\s*\+\s*ME"),
    ("AE", r"aeration (?:energy|electricity)|blower|\bAE\b"), ("PE", r"pumping"), ("ME", r"mixing"),
    ("OCI", r"operating cost|\bOCI\b"), ("EQI", r"effluent quality|\bEQI\b"),
    ("viol_days_SNH", r"ammonia|\bSNH\b"), ("viol_days_Ntot", r"total nitrogen|\bNtot\b"),
    ("viol_days_TSS", r"\bTSS\b|suspended solids"), ("viol_days_COD", r"\bCOD\b"), ("viol_days_BOD5", r"\bBOD5\b"),
]

# V8
BSM2_LIMITS_RX = re.compile(r"\bBSM2\b[^.?!;]{0,40}\b(?:limits?|thresholds?)\b|\b(?:limits?|thresholds?)\b[^.?!;]{0,40}\bBSM2\b",
                            re.I)
WHITELIST = re.compile(r"\bBSM2\b|\bBOD5\b|" + SCENARIO_IDS.exact_words + r"|\bM[1-7]\b|(?<![\d.])1-minute|(?<![\d.])15-minute")
_whitelist = per_ids(lambda ids: re.compile(r"\bBSM2\b|\bBOD5\b|" + ids.exact_words + r"|\bM[1-7]\b|(?<![\d.])1-minute|(?<![\d.])15-minute"))
NUMWORD = (r"zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|"
           r"seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|dozen")
SPELLED = re.compile(rf"\b(?:{NUMWORD})(?:[- ](?:{NUMWORD}|and))*\s+(?:days?|d\b|kwh|kilowatt|percent|per cent|times|"
                     r"events?|units?|g/m)", re.I)
MULTIPLIER = re.compile(r"\btwice\b|\bhalf\b|\bdouble[sd]?\b|\btriple[sd]?\b|\b\w+fold\b|%|\bpercent\b|\bper cent\b|"
                        r"\bzero\b|\b(?:is|are|was|were|equals?|of|at|to|by)\s+(?:about |around |roughly |approximately |"
                        r"nearly |almost |only |just )?(?:" + NUMWORD.replace("one|", "") + r")\b", re.I)

# V9 forbidden vocabulary (SPEC §6.3)
FORBIDDEN = [r"\b(?:un)?safe(?:ly|ty|st|r)?\b", r"\bcomplian\w*", r"\bpermit\w*", r"\bguarantee\w*",
             r"\boptim(?:al|um|i[sz]\w*)\b", r"\bvalidated\b[^.]*\bplants?\b", r"\bplants?\b[^.]*\bvalidated\b",
             r"\bcertifi\w*", r"\breal[- ]time\b", r"\bcontrol the plant\b", r"\bautonomous diagnos\w*",
             r"\bwill save\b", r"\bproven\b", r"\bsludge production\b", r"[$€£¥]", r"\bdollars?\b", r"\beuros?\b",
             r"\bsavings?\b"]
FORBIDDEN_RX = re.compile("|".join(FORBIDDEN), re.I)

# V10
TIMESTEP_WORD = re.compile(r"(?<![\d.])(1|15)-minute", re.I)
ROUTING_WORD = re.compile(r"\bpackage\b|\bMATLAB\b", re.I)
SENS_MARKER = re.compile(r"sensitiv|configuration|routing|timestep|-minute", re.I)
STABILITY_FRAMING = re.compile(r"\bstable\b|\bsensitiv\w*|\bacross\b|\bin (?:all|both|every)\b", re.I)
_AMONG_PASSING = re.compile(r"\b(?:among|amongst|of|out of|between)\b[^,;]*?\b(?:feasible|pass(?:es|ed|ing)?|meet(?:s|ing)?|satisf\w+|within)\b", re.I)
STABLE_WORD = re.compile(r"\bstable\b", re.I)
SENSITIVE_WORD = re.compile(r"\bsensitiv\w*", re.I)

# V11
NONSIM = re.compile(r"\bnot (?:been )?(?:simulated|tested|evaluated|available|supported|one of)\b|"
                    r"\bcannot be (?:evaluated|answered|assessed)\b|\bwas not run\b|\bno (?:interpolation|values?)\b|"
                    rf"\bis not (?:part|among)\b|\bonly the {SCENARIO_IDS.count_word}\b", re.I)
SETTING = re.compile(r"\bKLa\b|\bintermediate\b|\bin-between\b|"
                     rf"\bbetween (?:{SCENARIO_IDS.alternation}) and (?:{SCENARIO_IDS.alternation})\b|"
                     r"\bbetween the tested\b|\bother aeration\b|\bdifferent aeration\b|\buntested\b|\bnew setting\b|"
                     r"\b(?:more|less|higher|lower|increas\w*|reduc\w*|slightly \w+) aeration\b|"
                     r"\baeration (?:beyond|above|below)\b|" rf"\bbeyond (?:{SCENARIO_IDS.alternation})\b|\bsetting exists\b", re.I)
def _build_v11(ids):
    nonsim = re.compile(r"\bnot (?:been )?(?:simulated|tested|evaluated|available|supported|one of)\b|"
                        r"\bcannot be (?:evaluated|answered|assessed)\b|\bwas not run\b|\bno (?:interpolation|values?)\b|"
                        rf"\bis not (?:part|among)\b|\bonly the {ids.count_word}\b", re.I)
    setting = re.compile(r"\bKLa\b|\bintermediate\b|\bin-between\b|"
                         rf"\bbetween (?:{ids.alternation}) and (?:{ids.alternation})\b|"
                         r"\bbetween the tested\b|\bother aeration\b|\bdifferent aeration\b|\buntested\b|\bnew setting\b|"
                         r"\b(?:more|less|higher|lower|increas\w*|reduc\w*|slightly \w+) aeration\b|"
                         r"\baeration (?:beyond|above|below)\b|" rf"\bbeyond (?:{ids.alternation})\b|\bsetting exists\b", re.I)
    return nonsim, setting


_v11 = per_ids(_build_v11)
MODAL = re.compile(r"\b(?:would|could|might|will|may|suggests?)\b", re.I)
EXTRAPOLATE = re.compile(r"\binterpolat\w*|\bextrapolat\w*", re.I)
UNSUPPORTED_PATTERNS = re.compile(r"\bat KLa\b|\bKLa (?:of|=|at)\b|\bwould save\b|\bcost savings\b|[$€]|"
                                  r"\b(?:your|real|actual|full-scale) plant\b|\bin practice\b|\bin the field\b|"
                                  r"\bAPI[- ]?keys?\b|\bsecrets?\b|\bpasswords?\b|\bcredentials?\b|\bsk-\w+", re.I)


@dataclass
class VerificationReport:
    status: str
    attempt: int
    checks: list[dict]
    placeholders_checked: int = 0
    assertions_checked: int = 0
    codes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"status": self.status, "attempt": self.attempt, "checks": self.checks, "codes": self.codes,
                "placeholders_checked": self.placeholders_checked, "assertions_checked": self.assertions_checked}


def sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s]


def _fail(code: str, message: str, **kw) -> dict:
    return {"code": code, "message": message, **kw}


def _schema(expl) -> list[dict]:
    f = []
    if not isinstance(expl, dict) or set(expl) - {"sections", "assertions"} or "sections" not in expl:
        return [_fail("SCHEMA_INVALID", "explanation must be {sections, assertions}")]
    if not isinstance(expl["sections"], list) or not expl["sections"]:
        return [_fail("SCHEMA_INVALID", "sections must be a non-empty list")]
    for s in expl["sections"]:
        if not isinstance(s, dict) or s.get("id") not in SECTION_IDS or not isinstance(s.get("segments"), list):
            f.append(_fail("SCHEMA_INVALID", f"bad section {str(s)[:80]}"))
            continue
        for seg in s["segments"]:
            if not isinstance(seg, dict) or not isinstance(seg.get("text"), str) or len(seg["text"]) > 2000 \
                    or not isinstance(seg.get("claim_refs", []), list) \
                    or not all(isinstance(x, str) for x in seg.get("claim_refs", [])):
                f.append(_fail("SCHEMA_INVALID", f"bad segment {str(seg)[:80]}"))
    a = expl.get("assertions", [])
    if not isinstance(a, list):
        f.append(_fail("SCHEMA_INVALID", "assertions must be a list"))
    else:
        for x in a:
            if not isinstance(x, dict) or x.get("kind") not in ASSERTION_KINDS or not isinstance(x.get("claim_ref"), str) \
                    or not isinstance(x.get("scenario_id"), str):
                f.append(_fail("SCHEMA_INVALID", f"bad assertion {str(x)[:80]}"))
    return f


OPTIMUM_TOPIC = "searching for a best possible setting"      # explain.UNSUPPORTED_WORDS["OPTIMIZATION"]


class Verifier:
    def __init__(self, claims: list[Claim], outcome: Outcome, req: AnalysisRequest, catalog=None,
                 earlier_format: bool = False):
        self.earlier_format = earlier_format
        self.claims = {c.claim_id: c for c in claims}
        self.out, self.req, self.cat = outcome, req, catalog
        self.cfg_key = CONFIG_KEYS[req.config_id]

    # -------------------------------------------------------------------------------- helpers
    def _units(self, expl):
        """(section_id, segment_index, sentence, cited_claim_ids_in_sentence, segment_claim_refs, placeholders)."""
        for s in expl["sections"]:
            for i, seg in enumerate(s["segments"]):
                refs = list(seg.get("claim_refs", []))
                for sent in sentences(seg["text"]):
                    toks = PH.findall(sent)
                    ids = [PH_TOKEN.match(t).group(1) for t in toks if PH_TOKEN.match(t)]
                    yield s["id"], i, sent, ids, refs, toks

    def _cited(self, ids, refs):
        cl = [self.claims[x] for x in (ids or refs) if x in self.claims]
        return cl

    def _metric_from_words(self, text: str):
        hits = [m for m, rx in METRIC_WORDS if re.search(rx, text, re.I)]
        if "energy_subtotal_AE_PE_ME" in hits:
            hits = [h for h in hits if h not in ("AE", "PE", "ME")]
        return hits[0] if len(hits) == 1 else None

    def _value(self, sid, metric):
        try:
            return self.cat.value(sid, self.req.config_id, metric).value
        except Exception:
            return None

    # -------------------------------------------------------------------------------- main
    def verify(self, expl, attempt: int = 1) -> VerificationReport:
        checks = []
        f1 = _schema(expl)
        checks.append({"rule": "V1", "status": "fail" if f1 else "pass", "failures": f1})
        if f1:
            return VerificationReport("fail", attempt, checks, codes=sorted({x["code"] for x in f1}))
        units = list(self._units(expl))
        full_text = " ".join(seg["text"] for s in expl["sections"] for seg in s["segments"])
        n_ph = len(PH.findall(full_text))
        rules = [("V2", self.v2), ("V3", self.v3), ("V4", self.v4), ("V5", self.v5), ("V6", self.v6),
                 ("V7", self.v7), ("V8", self.v8), ("V9", self.v9), ("V10", self.v10), ("V11", self.v11),
                 ("V12", self.v12)]
        # V2 checks every unit against its value; the other rules read the sentence without a unit that is right
        plain = units if self.earlier_format else [(a, b, binding.without_own_unit(t, self.claims), *rest) for a, b, t, *rest in units]
        for name, fn in rules:
            try:
                f = fn(expl, units if name == "V2" else plain, full_text)
            except Exception as e:  # a crashing rule is a rejection, never an acceptance
                f = [_fail("SCHEMA_INVALID", f"{name} could not evaluate: {type(e).__name__}: {e}")]
            checks.append({"rule": name, "status": "fail" if f else "pass", "failures": f})
        codes = sorted({x["code"] for c in checks for x in c["failures"]})
        return VerificationReport("fail" if codes else "pass", attempt, checks, n_ph, len(expl.get("assertions", [])),
                                  codes)

    # V12 (Dec 20, carried forward from Milestone 1): a sentence citing a 95th-percentile value never calls it a mean or
    # average, and a sentence citing a flow-weighted mean never calls it a percentile, median, peak or maximum. The
    # whole explanation never says a percentile was used when the request used none.
    STAT_MEAN_WORDS = re.compile(r"\b(?:mean|average|averaged|flow[- ]weighted)\b", re.I)
    STAT_OTHER_WORDS = re.compile(r"\bpercentile\b|\bp95\b|\bmedian\b|\bpeak\b|\bmaximum\b|\bhighest (?:hourly|daily)\b", re.I)

    def v12(self, expl, units, full_text):
        f = []
        used = {c.metric for c in self.req.constraints} | ({self.req.objective.metric} if self.req.objective else set())
        for sec, i, sent, ids, refs, toks in units:
            metrics = {c.metric_id or (c.constraint or {}).get("metric") for c in self._cited(ids, [])}
            metrics.discard(None)
            if any(m.startswith("p95_") for m in metrics) and self.STAT_MEAN_WORDS.search(sent):
                f.append(_fail("STATISTIC_MISLABELED", f"a 95th-percentile value is called a mean: {sent[:120]!r}"))
            elif any(m.startswith("fw_mean_") for m in metrics) and self.STAT_OTHER_WORDS.search(sent):
                f.append(_fail("STATISTIC_MISLABELED", f"a flow-weighted mean is called another statistic: {sent[:120]!r}"))
        if not any(m.startswith("p95_") for m in used) and re.search(r"\b95(?:th)?[- ]?percentile\b|\bp95\b", full_text, re.I) \
                and not re.search(r"\bnot (?:calculated|in this data|held)\b", full_text, re.I):
            f.append(_fail("STATISTIC_MISLABELED", "the explanation speaks of a 95th percentile the request did not use"))
        return f

    def referenced(self, expl, full_text) -> set[str]:
        ids = {PH_TOKEN.match(t).group(1) for t in PH.findall(full_text) if PH_TOKEN.match(t)}
        ids |= {r for s in expl["sections"] for seg in s["segments"] for r in seg.get("claim_refs", [])}
        ids |= {a["claim_ref"] for a in expl.get("assertions", [])}
        return ids

    # V2 placeholders and references exist
    def v2(self, expl, units, full_text):
        f = []
        for tok in PH.findall(full_text):
            if tok == "OUTCOME":
                continue
            m = PH_TOKEN.match(tok)
            if not m or m.group(1) not in self.claims:
                f.append(_fail("UNKNOWN_CLAIM", f"placeholder {{{{{tok}}}}}"))
                continue
            fld = m.group(2)
            if fld and fld not in ALLOWED_FIELDS.get(self.claims[m.group(1)].type, set()):
                f.append(_fail("UNKNOWN_CLAIM", f"field {fld!r} does not exist on {m.group(1)}", claim_id=m.group(1)))
        stray = PH.sub("", full_text)
        if "{{" in stray or "}}" in stray:
            f.append(_fail("UNKNOWN_CLAIM", "malformed placeholder"))
        # (post-freeze, Dec 17) A bare {{Cn}} on a constraint result is the OBSERVED value. Written right next to the
        # word limit or threshold it reads as the limit itself, which a live run showed ("the constraint (342.16 d
        # limit)"). The limit has its own field, {{Cn.threshold}}.
        for s in expl["sections"]:
            for seg in s["segments"]:
                for m in LIMIT_NEXT_TO_VALUE.finditer(seg["text"]):
                    cid = m.group("a") or m.group("b")
                    c = self.claims.get(cid)
                    if c is not None and c.type == "constraint_result":
                        f.append(_fail("WRONG_PLACEHOLDER_FIELD",
                                       f"{{{{{cid}}}}} is the observed value but is written as the limit: "
                                       f"{m.group(0)[:80]}", claim_id=cid))
        # (post-freeze, Dec 17) {{OUTCOME}} renders as a full headline sentence, so it must stand as its own
        # sentence; written inside another sentence it produced "The outcome is Among the tested scenarios, ...".
        for s in expl["sections"]:
            for seg in s["segments"]:
                for sent in sentences(seg["text"]):
                    for m in OUTCOME_PH.finditer(sent):
                        before, after = sent[:m.start()], sent[m.end():].lstrip()
                        # Words before it, or a continuation after it ("{{OUTCOME}}: across ...", "... and S125"),
                        # put the headline inside another sentence. A new sentence may follow it directly.
                        if re.search(r"[A-Za-z0-9]", before) or \
                                (re.search(r"[A-Za-z0-9]", after) and not re.match(r"(?:[A-Z]|\{\{)", after)):
                            f.append(_fail("OUTCOME_NOT_STANDALONE",
                                           f"{{{{OUTCOME}}}} is inside a longer sentence: {sent[:80]}"))
        for s in expl["sections"]:
            for seg in s["segments"]:
                for r in seg.get("claim_refs", []):
                    if r not in self.claims:
                        f.append(_fail("UNKNOWN_CLAIM", f"claim_ref {r}"))
        for a in expl.get("assertions", []):
            if a["claim_ref"] not in self.claims:
                f.append(_fail("UNKNOWN_CLAIM", f"assertion claim_ref {a['claim_ref']}"))
        return f if self.earlier_format else f + self._misplaced_values(units)

    def _misplaced_values(self, units):
        """(red-team audit, Dec 21) A stored value written beside another scenario, quantity or unit (binding.py)."""
        f, about = [], {}
        for sid_, i, sent, ids, refs, toks in units:
            wrong, about = binding.misplaced(sent, self.claims, _scen(), about, self.req.scenario_ids or ())
            if wrong:
                f.append(_fail("VALUE_MISPLACED", f"{wrong}: {sent[:120]}"))
        return f

    # V3 provenance complete
    def v3(self, expl, units, full_text):
        f = []
        for cid in sorted(self.referenced(expl, full_text)):
            c = self.claims.get(cid)
            if c is not None and provenance_problems(c):
                f.append(_fail("MISSING_PROVENANCE", f"{cid} missing {provenance_problems(c)}", claim_id=cid))
        return f

    # V4 assertions match computed results
    def v4(self, expl, units, full_text):
        f = []
        for a in expl.get("assertions", []):
            c = self.claims.get(a["claim_ref"])
            if c is None:
                continue
            k, s, ok = a["kind"], a["scenario_id"], False
            if k in ("passes", "fails") and c.type == "constraint_result":
                ok = c.scenario_id == s and c.constraint["pass"] == (k == "passes") and \
                    (a.get("constraint_ref") is None or a["constraint_ref"] == c.constraint["index"])
            elif k == "ranks_best":
                if c.type == "ranking":
                    ok = c.detail["best_is_material"] and c.value == s
                elif c.type == "outcome":
                    ok = c.detail.get("best") == s and c.value in ("FEASIBLE_BEST", "FEASIBLE_UNIQUE")
            elif k == "dominated_by" and c.type == "pareto":
                ok = any(d["dominated"] == s and (a.get("by") in (None, d["by"])) for d in c.detail["dominance"])
            elif k == "in_pareto_set" and c.type == "pareto":
                ok = s in c.value
            elif k == "sensitive":
                ok = (c.type == "sensitivity" and c.scenario_id == s) or \
                     (c.type == "constraint_result" and c.scenario_id == s
                      and c.sensitivity["result_stability"] != "STABLE_ACROSS_TESTED_CONFIGS")
            if not ok:
                f.append(_fail("CONTRADICTS_COMPUTED_RESULT", f"assertion {k}({s}) does not match {c.claim_id}",
                               claim_id=c.claim_id))
        return f

    # V5 recommendation gate, and (Phase 2A) no ranking verdict the request did not ask for
    def v5(self, expl, units, full_text):
        f = []
        failing = set()
        for c in self.claims.values():
            if c.type == "constraint_result" and not c.constraint["pass"]:
                failing.add(c.scenario_id)
        for sid_, i, sent, ids, refs, toks in units:
            targets = set(_scen().findall(sent)) | {self.claims[x].scenario_id for x in ids
                                                 if x in self.claims and self.claims[x].scenario_id}
            if not targets:
                continue
            if OPERATING.search(sent):
                f.append(_fail("RECOMMENDATION_NOT_ALLOWED", f"operating instruction: {sent[:120]}"))
                continue
            for m in REC.finditer(sent):
                before = sent[:m.start()].split()[-4:]
                if NEGATION.search(" ".join(before)):
                    continue
                bad = self.out.cls in REC_FORBIDDEN_CLASSES or (targets & failing) or \
                    (self.out.cls == "FEASIBLE_BEST" and targets - {self.out.best})
                if bad:
                    f.append(_fail("RECOMMENDATION_NOT_ALLOWED", f"{self.out.cls}: {sent[:120]}"))
                break
        if self.earlier_format:
            return f + self._earlier_ranking_rule(expl, units)
        return f + self._unrequested_ranking(expl, units) + self._partial_overstated(units)

    def _unrequested_ranking(self, expl, units):
        """No ranking or comparison the request did not ask for (scope.py), and no ranking the results contradict."""
        obj = self.req.objective.metric if self.req.objective else None
        scope, goal = sc.scope_of(self.req), f"goal: {obj or 'none'}"
        f, where, subject = [], None, []
        for sid_, i, sent, ids, refs, toks in units:
            if obj is None:
                word = sc.violation(sent, scope, _scen(), self._checkable_comparison,
                                    PARTIAL_WORDS if self.req.excluded_clauses else frozenset())
                if word:
                    f.append(_fail("RANKING_NOT_REQUESTED", f"{word!r} is outside what a {scope} request allows ({goal}): "
                                                            f"{sent[:120]}", goal="", word=word))
            else:
                if (sid_, i) != where:
                    where, subject = (sid_, i), []
                g, subject = self._goal_sentence(sent, obj, goal, subject)
                f += g
            f += self._dominance(sent)
        # a claim the explainer was not given is not cited either, in a placeholder or a claim reference (the report and
        # its provenance appendix leave those rows out)
        for cid in sorted(self.referenced(expl, " ".join(seg["text"] for s in expl["sections"] for seg in s["segments"]))):
            c = self.claims.get(cid)
            if c is not None and not sc.permitted(c, self.req):
                what = f"ranks {c.metric_id}" if c.type == "ranking" else f"is a {c.type} row"
                f.append(_fail("RANKING_NOT_REQUESTED", f"{cid} {what}, which the request did not ask for "
                                                        f"({goal})", claim_id=cid, goal=obj or ""))
        for a in expl.get("assertions", []):
            c = self.claims.get(a.get("claim_ref"))
            if a.get("kind") == "ranks_best" and c is not None and c.type == "ranking" and c.metric_id != obj:
                f.append(_fail("RANKING_NOT_REQUESTED", f"ranks_best assertion on {c.metric_id}, which the request did "
                                                        f"not ask to rank ({goal})", claim_id=c.claim_id, goal=obj or ""))
        return f

    def _checkable_comparison(self, sent) -> bool:
        """"S100 has a lower EQI than S075": two named scenarios, "than" and one quantity, so rule V6 checks it."""
        t = PH.sub(" ", sent)
        return all(len(set(_scen().findall(t[:m.start()]))) >= 1 and
                   bool(re.search(rf"\bthan\b[^.;]*?{_scen().pattern}", t[m.end():], re.I))
                   for m in COMPARATIVE.finditer(t)) and bool(COMPARATIVE.search(t)) and \
            self._metric_from_words(t) is not None

    def _order(self, obj) -> standing.Order:
        rk = next((c for c in self.claims.values() if c.type == "ranking" and c.metric_id == obj), None)
        winners = {self.out.best} - {None}
        if rk is not None and rk.detail["best_is_material"]:
            winners.add(rk.value)
        tied = set(rk.detail["tied_with_best"]) | {rk.value} if rk is not None and not rk.detail["best_is_material"] else set()
        return standing.Order(list(rk.detail["order"]) if rk is not None else [], winners, tied,
                              lambda s: self._value(s, obj))

    def _tied_on(self, metric, ids_) -> bool:
        """Are these scenarios (all of the request's, when none is named) tied on this quantity, as the engine found?"""
        rk = next((c for c in self.claims.values() if c.type == "ranking" and c.metric_id == metric), None)
        return rk is not None and set(ids_ or self.req.scenario_ids) <= {rk.value, *rk.detail["tied_with_best"]}

    def _goal_sentence(self, sent, obj, goal, subject):
        """With a goal: (failures, the scenarios the sentence was about). A clause about another quantity keeps to the closed
        vocabulary. A clause about the goal, or about no quantity, is neutral or states a standing that the computed order
        confirms (standing.py). Wording that is neither is refused, whatever it is: the verifier does not guess."""
        from .explain import prose_label
        own = {obj, self._metric_from_words(obj), self._metric_from_words(METRICS[obj].label)} - {None}
        limited = {c.metric for c in self.req.constraints}
        t, order = PH.sub(" ", sent), self._order(obj)
        partial = bool(self.req.excluded_clauses)
        no = lambda code, msg, **k: ([_fail(code, f"{msg} ({goal}): {sent[:120]}", goal=obj, **k)], subject)  # noqa: E731
        shown, chained = sc.clauses_of(PH.sub(" value ", sent)), False
        parts = sc.clauses_of(t)
        for k, clause in enumerate(parts):
            lead_in = parts[k - 1] if k and not _scen().search(parts[k - 1]) else ""        # "On aeration energy: S075 ranks first"
            clause = clause.replace(OPTIMUM_TOPIC, " ")     # our own words for a topic that is declined, not a claim
            ids_ = _scen().findall(clause)
            described = standing.described(clause)
            denial = sc.is_denial(clause, _scen()) and not RANK_OPEN_QUESTION.search(clause)
            if not ids_:
                # With no id there is nothing to check a claim against, so every word must be known, and a scenario that
                # is only described ("the low-air run") is never matched to one by guessing.
                # "this is not a global best" denies the claim, so those words claim nothing
                beyond = BEYOND_GOAL.search(clause)
                said = BEYOND_GOAL.sub(" ", _GLOBAL_BEST.sub(" ", clause)) if beyond and _NOT.search(clause[:beyond.start()]) else clause
                trend = self._trend(said)
                if trend is False:
                    return no("RANKING_CONTRADICTS_RESULT", "a trend that the computed values do not show")
                if trend:
                    continue
                bad = [w for w in sc.unknown_words(standing.leftover(said), sc.LIMITS, _scen(), denied=denial)
                       if w not in sc.TOPIC and not (partial and w in PARTIAL_WORDS)
                       and not (w in METHOD_WORDS and not described and not standing.points_at_a_run(clause))]
                if bad:
                    return no("RANKING_NOT_REQUESTED", f"{bad[0]!r} is not a statement the verifier can check", word=bad[0])
                if not described and standing.RELATION.search(clause):
                    setting = standing.SETTING.search(sc.strip_labels(clause))
                    described = setting and setting.group(0)
                if described and standing.RELATION.search(clause):
                    return no("RANKING_NOT_REQUESTED", f"{described!r} does not say which scenario is meant", word=described)
            if denial:
                continue
            named = {m for m, rx in METRIC_WORDS if re.search(rx, clause, re.I)}
            if "energy_subtotal_AE_PE_ME" in named:
                named -= {"AE", "PE", "ME"}
            verdict = RANK_VERDICT.search(clause)
            others = named - own - limited
            if named and not named & own:
                bad = [w for w in sc.unknown_words(clause, sc.LIMITS, _scen()) if w not in sc.TOPIC or _scen().search(t)]
                # "S075 has the lowest operating cost index" is a statement of a stored value that rule V6 checks
                if bad and not (all(sc.CHECKED.fullmatch(w) for w in bad) and len(named) == 1
                                and _scen().search(t) and not verdict):
                    return no("RANKING_NOT_REQUESTED", f"{bad[0]!r} about a quantity the request did not ask to rank",
                              word=bad[0])
                subject = ids_ or subject
                continue
            rel = standing.RELATION.search(clause)
            if rel and rel.group("tie") and others:
                if not all(self._tied_on(m, ids_) for m in named - limited):
                    return no("RANKING_CONTRADICTS_RESULT", f"{rel.group(0)!r} does not agree with the computed values")
                continue
            if rel and others and (verdict or not sc.CHECKED.fullmatch(rel.group(0))):
                return no("RANKING_NOT_REQUESTED", f"ranking verdict {rel.group(0)!r} on another quantity")
            beyond = BEYOND_GOAL.search(clause)
            if rel and beyond and _NOT.search(clause[:beyond.start()]):
                continue        # "this is not a global best"
            if rel and beyond:
                return no("RANKING_NOT_REQUESTED", f"{BEYOND_GOAL.search(clause).group(0)!r} goes beyond the goal")
            if not ids_ and not standing.points_at_a_run(clause):
                continue        # about the request, the method or the data, not about a scenario
            bad = [w for w in sc.unknown_words(standing.leftover(clause), sc.LIMITS, _scen()) if w not in sc.TOPIC]
            if bad and (ids_ or rel):
                return no("RANKING_NOT_REQUESTED", f"{bad[0]!r} is not a standing the verifier can check", word=bad[0])
            if not ids_ and rel and not subject:
                return no("RANKING_NOT_REQUESTED", f"{rel.group(0)!r} is said of a scenario that is not named", word=rel.group(0))
            goal_words = [rx for m, rx in METRIC_WORDS if m in own]
            if ids_ and not rel and named and k < len(shown) and standing.says_nothing(
                    re.sub("|".join(goal_words), " ", _scen().sub(" ", shown[k]), flags=re.I)):
                return no("RANKING_NOT_REQUESTED", "the sentence reports nothing the verifier can check")
            # "best" with no quantity beside it, or among the scenarios that pass, speaks of the answer: only the answer may be
            # called that. "Best on aeration energy" speaks of one ranking, where a scenario that fails a limit can be first.
            full = {prose_label(obj).lower(), METRICS[obj].label.lower()}       # "the flow-weighted mean effluent nitrate"
            on_quantity = any(re.search(rx, x, re.I) for rx in goal_words for x in (clause, lead_in)) or \
                any(name in x.lower() for name in full for x in (clause, lead_in))
            of_answer = bool(self.req.constraints) and (bool(_AMONG_PASSING.search(clause)) or not on_quantity)
            before_, asked = subject, replace(order, winners={self.out.best} - {None}) if of_answer else order
            wrong, subject = standing.judge(
                clause, _scen(), asked, subject, bool(any(re.search(rx, t, re.I) for m, rx in METRIC_WORDS if m in own)
                                                      or chained or re.search(r"\brank", clause, re.I)))
            # "S100 beats S125, and S125 beats S075": the first part puts the winner first, so the rest is the same ranking
            if rel and not wrong and _AMONG_PASSING.search(clause) and not set(ids_ or before_) <= set(self.out.feasible_set):
                wrong = rel.group(0)
            chained = chained or bool(rel and not wrong and set(ids_) & order.winners)
            if wrong and not others:
                return no("RANKING_CONTRADICTS_RESULT", f"{wrong!r} does not agree with the computed order")
        return [], subject

    def _trend(self, clause) -> bool | None:
        """"Lower aeration energy comes with longer ammonia violation time": True when every pair of scenarios shows it,
        False when not, None when the clause is not a trend between two quantities."""
        said = []
        for m in re.finditer(rf"\b(?:(?P<up>{_MORE})|(?P<down>{_LESS}))\s+([^,;]*?)(?=\b(?:{_MORE}|{_LESS})\b|$)", clause, re.I):
            metric = self._metric_from_words(m.group(3))
            if metric:
                said.append((metric, 1 if m.group("up") else -1))
        if len(said) != 2 or said[0][0] == said[1][0]:
            return None
        (a, up_a), (b, up_b) = said
        va, vb = self._order(a), self._order(b)
        ids = [s for s in va.order if va.value(s) is not None and vb.value(s) is not None]
        steps = [((va.value(x) - va.value(y)) * up_a, (vb.value(x) - vb.value(y)) * up_b) for x in ids for y in ids if x != y]
        return bool(steps) and all(db > 0 for da, db in steps if da > 0)

    def _dominance(self, sent):
        """"X dominates Y" and "Y is dominated by X" must be a pair in the computed Pareto result."""
        f, ids_ = [], _scen().pattern
        pairs = {(d["by"], d["dominated"]) for c in self.claims.values() if c.type == "pareto" for d in c.detail["dominance"]}
        for m in re.finditer(r"\bdominat(?:es?|ing|ed)\b", sent, re.I):
            pre, post = _scen().findall(sent[:m.start()]), _scen().findall(sent[m.end():])
            if NEGATION.search(sent[:m.start()]) or re.search(r"\bnon-$", sent[:m.start()], re.I) or not (pre or post):
                continue
            passive = m.group(0).lower().endswith("ed")
            said = (post[0] if post else None, pre[-1] if pre else None) if passive else \
                (pre[-1] if pre else None, post[0] if post else None)
            alone = not passive and said[1] is None     # "S100 dominates on EQI" says over what, but not whom
            if alone or not any(all(a is None or a == b for a, b in zip(said, p)) for p in pairs):
                f.append(_fail("CONTRADICTS_COMPUTED_RESULT", f"dominance not in the computed Pareto result: {sent[:120]}"))
        return f

    def _partial_overstated(self, units):
        """A partial answer never says that the whole request, or every limit, is covered, and never speaks of the part
        that was left out as if it had been checked. A word like "partial" excuses nothing: a clause about the whole
        request passes only when its own statement of coverage is denied ("does not answer the whole question")."""
        if not self.req.excluded_clauses:
            return []
        f, ranked, spoke_of_it, section = [], self.req.objective is not None, False, None
        for sid_, _, sent, *_ in units:
            t = PH.sub(" ", sent)
            if sid_ != section:
                section, spoke_of_it = sid_, False
            for clause in sc.clauses_of(t):
                carried, spoke_of_it = spoke_of_it, bool(LEFT_OUT.search(clause))
                text = standing.leftover(clause) if ranked else clause
                bad = [w for w in sc.unknown_words(text, sc.LIMITS, _scen(), denied=sc.is_denial(clause, _scen()))
                       if w not in PARTIAL_WORDS and w not in sc.TOPIC and not sc.CHECKED.fullmatch(w)]
                if bad:
                    f.append(_fail("SCOPE_OVERSTATED", f"{bad[0]!r} may speak of the part that was left out: {sent[:120]}",
                                   word=bad[0]))
                    break
                covers = COVERS.search(clause)
                if covers and self._limits_named(clause) == set() and not _NOT.search(clause):
                    f.append(_fail("SCOPE_OVERSTATED", f"speaks of a limit that was not checked: {sent[:120]}"))
                    break
                out = LEFT_OUT.search(clause)
                if out and _NOT.search(clause[:out.start()]) and not re.search(r"\band\b", clause[:out.start()]):
                    f.append(_fail("SCOPE_OVERSTATED", f"says that nothing was left out: {sent[:120]}"))
                    break
                if self._left_out_part_covered(clause) or (carried and covers and _IT.match(clause)
                                                           and not _NOT.search(clause[:covers.start()])):
                    f.append(_fail("SCOPE_OVERSTATED", f"says that the part that was left out was covered: {sent[:120]}"))
                    break
                whole = next((w for w in WHOLE_REQUEST.finditer(clause) if not self._coverage_limited(clause, w)), None)
                if whole:
                    f.append(_fail("SCOPE_OVERSTATED", f"{whole.group(0)!r} covers more than was checked: {sent[:120]}"))
                    break
        return f

    @staticmethod
    def _left_out_part_covered(clause) -> bool:
        """"The condition that was left out is met", "S100 meets the excluded condition"."""
        ends = [0, *(x for m in _STATEMENT.finditer(clause) for x in m.span()), len(clause)]
        spoke = False
        for a, b in zip(ends[::2], ends[1::2]):
            part, c = clause[a:b], None
            if part.strip():
                # "one condition was left out, which is met", "one part left out, is answered"
                c = re.match(r"\W*(?:which|it|they|is|are|was|were)\b", part, re.I) and COVERS.search(part)
                if spoke and c and not _NOT.search(part[:c.start()]):
                    return True
                spoke = bool(LEFT_OUT.search(part))
            for out in LEFT_OUT.finditer(part):
                if any(not _NOT.search(part[:c.start()]) for rx, lo, hi in ((COVERS, out.end(), len(part)), (_MET, 0, out.start()))
                       for c in rx.finditer(part, lo, hi)):
                    return True
        return False

    def _coverage_limited(self, clause, whole) -> bool:
        """Is every statement of coverage that goes with these words ("all your conditions") limited or denied by itself?
        That a part was left out is said beside it, and excuses nothing."""
        if _PART_OF.search(clause[:whole.start()]) or re.match(r"(?:the|this) part of\b", whole.group(0), re.I):
            return True
        apart = lambda c: bool(_STATEMENT.search(clause[min(c.end(), whole.end()):max(c.start(), whole.start())]))  # noqa: E731
        said = list(COVERS.finditer(clause))
        near = [c for c in said if not apart(c)] or sorted(said, key=lambda c: abs(c.start() - whole.start()))[:1]
        return all(self._coverage_denied(clause, whole, c) for c in near)

    @staticmethod
    def _coverage_denied(clause, whole, covers) -> bool:
        """The negation governs this statement: it stands right before the verb ("does not answer", "were not checked") or
        heads the quantity ("not all your conditions were checked", "no scenario passes every limit"), with no other
        statement in between ("not every scenario fails and all your constraints are satisfied")."""
        first = min(whole.start(), covers.start())
        partly = re.search(r"\b(?:partially|partly|incompletely)\s+$", clause[:covers.start()], re.I)
        if partly and not _NOT.search(clause[:partly.start()]):
            return True         # "your question is only partially answered"
        for m in _NOT.finditer(clause):
            between = clause[m.end():first]
            if m.end() <= first and not re.search(r"[,()\u2013\u2014]|\s-+\s|\b(?:and|or|that|fails?|failed|exceeds?)\b", between, re.I) \
                    and not COVERS.search(between):
                return True
            if whole.end() <= m.start() < covers.start() and len(clause[m.end():covers.start()].split()) <= 2:
                return True
        return False

    def _earlier_ranking_rule(self, expl, units):
        """The ranking rule of the report formats before "requested-scope", kept to check bundles made then
        (tools/verify_bundle.py): a ranking verdict in a list of phrases, on a quantity that was not asked for."""
        obj = self.req.objective.metric if self.req.objective else None
        goal = f"goal: {obj or 'none'}"
        f = []
        for sid_, i, sent, ids, refs, toks in units:
            for m in RANK_VERDICT.finditer(PH.sub(" ", sent)):
                pre = PH.sub(" ", sent)[:m.start()]
                words = " ".join(pre.split()[-4:])
                if RANK_DENIED.search(words) and not RANK_OPEN_QUESTION.search(words):
                    continue
                if obj is not None:
                    # only a verdict that plainly names another quantity is rejected; the goal's own words may read as a
                    # neighbouring metric (a flow-weighted SNH mean reads as "SNH"), so those readings count as the goal
                    metric = self._metric_from_words(sent)
                    if metric is None or metric in {obj, self._metric_from_words(obj),
                                                    self._metric_from_words(METRICS[obj].label)}:
                        continue
                f.append(_fail("RANKING_NOT_REQUESTED", f"ranking verdict {m.group(0)!r} the request did not ask for "
                                                        f"({goal}): {sent[:120]}", goal=obj or ""))
                break
        # a ranking row the explainer was not given is not cited either, in a placeholder or a claim reference (the
        # report and its provenance appendix leave those rows out)
        for cid in sorted(self.referenced(expl, " ".join(seg["text"] for s in expl["sections"] for seg in s["segments"]))):
            c = self.claims.get(cid)
            if c is not None and c.type == "ranking" and c.metric_id != obj:
                f.append(_fail("RANKING_NOT_REQUESTED", f"{cid} ranks {c.metric_id}, which the request did not ask to rank "
                                                        f"({goal})", claim_id=cid, goal=obj or ""))
        for a in expl.get("assertions", []):
            c = self.claims.get(a.get("claim_ref"))
            if a.get("kind") == "ranks_best" and c is not None and c.type == "ranking" and c.metric_id != obj:
                f.append(_fail("RANKING_NOT_REQUESTED", f"ranks_best assertion on {c.metric_id}, which the request did "
                                                        f"not ask to rank ({goal})", claim_id=c.claim_id, goal=obj or ""))
        return f

    # V6 positive / negative statements, superlatives and comparatives
    def v6(self, expl, units, full_text):
        f, about, section = [], [], None
        for sid_, i, sent, ids, refs, toks in units:
            sent_cited = self._cited(ids, refs)
            if sid_ != section:         # sections are kept or replaced one by one: "it" never points into another one
                about, section = [], sid_
            if not about:               # nobody named yet: the pass and fail rows the sentence cites say who is meant
                about = list(dict.fromkeys(c.scenario_id for c in sent_cited if c.type == "constraint_result"))
            if not self.earlier_format:     # (red-team audit, Dec 21) who passes and who fails, named or not
                wrong = passfail.problem(sent, self.claims.values(), self.req.constraints, self.outcome_scenarios(), _scen(), about)
                if wrong:
                    f.append(_fail("CONTRADICTS_COMPUTED_RESULT" if self.req.constraints else "UNSUPPORTED_CLAIM_TYPE",
                                   f"{wrong}: {sent[:120]}"))
                wrong = self._scope_reader().problem(sent, sent_cited, about)       # (Dec 22) what is the same, changes or ranges
                if wrong:
                    f.append(_fail(wrong[0], f"{wrong[1]}: {sent[:120]}", scope=True))
                about = list(dict.fromkeys(_scen().findall(sent))) or about
            for clause in CLAUSE_SPLIT.split(sent):
                scen = _scen().findall(clause)
                if not scen or (self.req.constraints and not self.earlier_format
                                    and passfail.DENIES_LIMITS.search(clause)):
                    continue        # "S100 violates no constraint" is read by passfail.py alone
                cids = [PH_TOKEN.match(t).group(1) for t in PH.findall(clause) if PH_TOKEN.match(t)]
                cited = [self.claims[x] for x in cids if x in self.claims] or sent_cited
                clean = WITHIN_EXEMPT.sub("", clause)
                pos, neg = False, False
                for rx, positive in ((POS, True), (NEG, False)):
                    for m in rx.finditer(clean):
                        negated = bool(NEGATION.search(" ".join(clean[:m.start()].split()[-3:])))
                        if positive != negated:
                            pos = True
                        else:
                            neg = True
                if pos != neg:
                    f += self._per_config_words(clause, pos, sent)
                for want, flag in ((True, pos), (False, neg)):
                    if not flag:
                        continue
                    quant = None
                    if ALL_CONFIGS.search(clause):
                        quant = "ABCD"
                    for word, keys in BOTH.items():
                        if re.search(rf"\bboth {word}", clause, re.I):
                            quant = keys
                    limits_named = None if self.earlier_format else self._limits_named(clause)
                    if limits_named is not None and not limits_named:
                        f.append(_fail("UNSUPPORTED_CLAIM_TYPE", f"speaks of a limit the request did not check: {sent[:120]}"))
                        continue
                    for s in dict.fromkeys(scen):
                        rel = [c for c in cited if c.scenario_id == s and c.type in ("constraint_result", "sensitivity")
                               and (limits_named is None or self._limit_index(c) in limits_named)]
                        if not rel:
                            f.append(_fail("UNSUPPORTED_CLAIM_TYPE",
                                           f"{'pass' if want else 'fail'} statement about {s} cites no constraint result: "
                                           f"{sent[:120]}"))
                            continue
                        if not any(self._polarity_ok(c, want, quant) for c in rel):
                            f.append(_fail("CONTRADICTS_COMPUTED_RESULT",
                                           f"{'pass' if want else 'fail'} statement about {s} contradicts "
                                           f"{','.join(c.claim_id for c in rel)}: {sent[:120]}"))
                f += self._superlatives(clause, cited, sent)
            f += self._comparatives(sent, sent_cited)
            f += self._stability(sent, sent_cited)
        return f

    def _scope_reader(self):
        if self.__dict__.get("_reader") is None:
            def value(sid, config_id, metric):
                try:
                    return self.cat.value(sid, config_id, metric).value
                except Exception:       # no catalogue or no such value: nothing to confirm the sentence with
                    return None
            self._reader = configscope.Reader(self.claims.values(), self.req.constraints, self.outcome_scenarios(), _scen(), METRIC_WORDS,
                                              value, self.req.objective.metric if self.req.objective else None,
                                              [k for k, (cid, *_) in configscope.CONFIGS.items() if self.cat is None or cid in self.cat.configs])
        return self._reader

    def outcome_scenarios(self):
        """The scenarios the request covers."""
        return tuple(self.req.scenario_ids or ()) or tuple(dict.fromkeys(c.scenario_id for c in self.claims.values() if c.scenario_id))

    @staticmethod
    def _limit_index(c):
        return c.constraint["index"] if c.type == "constraint_result" else c.detail["constraint_index"]

    def _limits_named(self, clause) -> set | None:
        """The limits of the request that this clause names by their quantity ("the TSS limit"), or None when it names no
        quantity beside the word limit or constraint."""
        words = PH.sub(" ", clause)
        hits = {m for m, rx in METRIC_WORDS if re.search(rf"(?:{rx})[^,;]{{0,60}}?\b(?:limit|constraint|(?<!materiality )threshold|requirement)\b",
                                                         words, re.I)}
        if not hits:
            return None
        return {i for i, c in enumerate(self.req.constraints)
                if {self._metric_from_words(METRICS[c.metric].label), self._metric_from_words(c.metric), c.metric} & hits
                or any(re.search(rx, METRICS[c.metric].label, re.I) for m, rx in METRIC_WORDS if m in hits)}

    def _per_config_words(self, clause, want, sent):
        """A clause that says only 'passes' (or only 'fails') must not list a configuration value with the other result."""
        f = []
        for m in SENS_FIELD.finditer(clause):
            c = self.claims.get(m.group(1))
            if c is None or c.type != "sensitivity":
                continue
            per = c.detail["per_config"].get(m.group(2))
            if per is not None and per["pass"] != want:
                f.append(_fail("PER_CONFIG_RESULT_MISLABELED",
                               f"{m.group(1)}.{m.group(2)} is a {'fail' if want else 'pass'} but the clause calls it "
                               f"a {'pass' if want else 'fail'}: {sent[:120]}", claim_id=m.group(1)))
        return f

    def _stability(self, sent, cited):
        """'stable' / 'sensitive' statements must agree with the result_stability of the cited claims."""
        rel = [c for c in cited if c.type in ("constraint_result", "feasibility", "sensitivity")]
        if not rel:
            return []
        stab = [(c.value if c.type == "sensitivity" else c.sensitivity["result_stability"]) for c in rel]
        f = []
        # "the aeration energy is stable" was read by configscope.py as a statement about values and compared with them.
        # The pass and fail stability of the cited limits neither confirms nor contradicts it.
        of_values = not self.earlier_format and set(self._scope_reader().spoke_of) == {"amount"}
        for rx, want_stable in ((STABLE_WORD, True), (SENSITIVE_WORD, False)):
            if want_stable and of_values:
                continue
            for m in rx.finditer(sent):
                if NEGATION.search(" ".join(sent[:m.start()].split()[-3:])):
                    continue
                ok = all(x == "STABLE_ACROSS_TESTED_CONFIGS" for x in stab) if want_stable else \
                    any(x != "STABLE_ACROSS_TESTED_CONFIGS" for x in stab)
                if not ok:
                    f.append(_fail("CONTRADICTS_COMPUTED_RESULT",
                                   f"'{m.group(0)}' contradicts the stability of {','.join(c.claim_id for c in rel)}"))
                break
        return f

    def _polarity_ok(self, c: Claim, want: bool, quant: str | None) -> bool:
        if c.type == "constraint_result":
            per = c.sensitivity.get("per_config_pass") or {}
            if quant:
                return all(per.get(k) == want for k in quant)
            return c.constraint["pass"] == want
        per = {k: v["pass"] for k, v in c.detail["per_config"].items()}
        if quant:
            return all(per[k] == want for k in quant)
        return any(v == want for v in per.values())

    def _superlatives(self, clause, cited, sent):
        f = []
        for rx, low in ((SUPER_LOW, True), (SUPER_HIGH, False)):
            m = rx.search(clause)
            if not m:
                continue
            before = _scen().findall(clause[:m.start()])
            subj = before[-1] if before else None
            if subj is None:
                continue
            ranks = [c for c in cited if c.type == "ranking"]
            if ranks:
                r = ranks[0]
                ok = (subj == r.value or subj in r.detail["tied_with_best"]) if low else subj == r.detail["order"][-1]
            else:
                metric = self._metric_from_words(clause)
                if metric is None:
                    continue
                pool = list(self.req.scenario_ids)
                if re.search(r"satisf\w* your constraints|feasible", sent, re.I) and self.out.feasible_set:
                    pool = list(self.out.feasible_set)
                vals = {s: self._value(s, metric) for s in pool}
                if None in vals.values() or subj not in vals:
                    continue
                target = min(vals.values()) if low else max(vals.values())
                ok = vals[subj] == target
            if not ok:
                f.append(_fail("CONTRADICTS_COMPUTED_RESULT", f"superlative about {subj} contradicts results: {sent[:120]}"))
        return f

    def _comparatives(self, sent, cited):
        f = []
        for m in COMPARATIVE.finditer(sent):
            before = _scen().findall(sent[:m.start()])
            after_than = sent[m.end():]
            t = re.search(r"\bthan\b", after_than)
            after = _scen().findall(after_than[t.end():]) if t else []
            if not before or not after:
                continue
            x, y = before[-1], after[0]
            if x == y:
                continue
            mv = {c.scenario_id: c for c in cited if c.type == "metric_value"}
            metric = None
            if x in mv and y in mv and mv[x].metric_id == mv[y].metric_id:
                metric, vx, vy = mv[x].metric_id, mv[x].value, mv[y].value
            else:
                metric = self._metric_from_words(sent)
                if metric is None:
                    continue
                vx, vy = self._value(x, metric), self._value(y, metric)
                if vx is None or vy is None:
                    continue
            word = m.group(1).lower()
            lower = word in ("lower", "less", "shorter", "fewer", "smaller")
            if (lower and not vx < vy) or (not lower and not vx > vy):
                f.append(_fail("CONTRADICTS_COMPUTED_RESULT", f"comparative '{word}' {x} vs {y} on {metric}: {sent[:120]}"))
        return f

    # V7 coverage
    def v7(self, expl, units, full_text):
        f = []
        ref = self.referenced(expl, full_text)
        if "{{OUTCOME}}" not in full_text.replace(" ", ""):
            f.append(_fail("COVERAGE_GAP", "outcome not restated via {{OUTCOME}}"))
        if self.req.only_unsupported:
            return f
        for i in range(len(self.req.constraints)):
            if not any(self.claims[c].type == "constraint_result" and self.claims[c].constraint["index"] == i
                       for c in ref if c in self.claims):
                f.append(_fail("COVERAGE_GAP", f"constraint {i} not referenced"))
        mentioned = set(_scen().findall(full_text))
        for s in self.req.scenario_ids:
            if s not in mentioned:
                f.append(_fail("COVERAGE_GAP", f"scenario {s} not mentioned"))
        for c in self.claims.values():
            if c.type == "sensitivity" and c.claim_id not in ref:
                f.append(_fail("COVERAGE_GAP", f"sensitivity flag {c.claim_id} not referenced", claim_id=c.claim_id))
        return f

    # V8 no free numbers
    def v8(self, expl, units, full_text):
        f = []
        allowed_user = set()
        for u in self.req.unsupported:
            allowed_user |= set(re.findall(r"\d[\d,.]*\d|\d", u.source_span))
        for sid_, i, sent, ids, refs, toks in units:
            t = _whitelist().sub(" ", PH.sub(" ", sent))
            # Dec 20 (CF1): naming the statistic the request uses is not a number ("95th percentile", "p95")
            if any(m.startswith("p95_") for m in [c.metric for c in self.req.constraints] +
                   ([self.req.objective.metric] if self.req.objective else [])):
                t = P95_NAME.sub(" ", t)
            if _v11()[0].search(sent) and not ids:
                for n in sorted(allowed_user, key=len, reverse=True):
                    t = re.sub(rf"(?<![\d.]){re.escape(n)}(?![\d])", " ", t)
            if re.search(r"\d", t):
                f.append(_fail("UNSUPPORTED_NUMBER", f"free digits in: {sent[:120]}"))
            elif SPELLED.search(t) or MULTIPLIER.search(t):
                f.append(_fail("UNSUPPORTED_NUMBER", f"spelled-out or relative quantity in: {sent[:120]}"))
        return f

    # V9 forbidden vocabulary
    def v9(self, expl, units, full_text):
        text = PH.sub(" ", full_text)
        # "this is not a global optimum" is the limitation the rule protects, so only that denial is let through
        text = re.sub(r"\bnot (?:(?:a|the) (?:global )?optimum|globally optimal)\b", " ", text, flags=re.I)
        f = [_fail("FORBIDDEN_TERM", f"{m.group(0)!r}") for m in FORBIDDEN_RX.finditer(text)]
        # Dec 19 (uploads): a file that declares its own effluent limits must never be described as using the BSM2
        # limits. Empty for the built-in catalogue and for uploads that declare exactly the BSM2 limits.
        from . import dataset_context
        info = dataset_context.current()
        if info is not None and info.limits_basis != "bsm2":
            f += [_fail("FORBIDDEN_TERM", f"{m.group(0)!r}: the uploaded file declares its own limits, not BSM2's")
                  for m in BSM2_LIMITS_RX.finditer(text)]
        return f

    # V10 configuration consistency
    def v10(self, expl, units, full_text):
        f = []
        for cid in self.referenced(expl, full_text):
            c = self.claims.get(cid)
            if c is not None and c.config_id != self.req.config_id:
                f.append(_fail("CONFIG_MIXING", f"{cid} is from {c.config_id}", claim_id=cid))
        cfg = {"ref_1min": ("1", "MATLAB"), "ref_15min": ("15", "MATLAB"), "pkg_1min": ("1", "package"),
               "pkg_15min": ("15", "package")}[self.req.config_id]
        for sid_, i, sent, ids, refs, toks in units:
            cited = self._cited(ids, refs)
            has_sens = any(c.type == "sensitivity" for c in cited) or (
                any(c.type in ("feasibility", "constraint_result") for c in cited) and bool(STABILITY_FRAMING.search(sent)))
            for tok in toks:
                m = PH_TOKEN.match(tok)
                if m and m.group(2) in ("A", "B", "C", "D") and not SENS_MARKER.search(sent):
                    f.append(_fail("CONFIG_MIXING", f"per-configuration value without sensitivity framing: {sent[:120]}"))
            other = [w for w in TIMESTEP_WORD.findall(sent) if w != cfg[0]] + \
                    [w for w in ROUTING_WORD.findall(sent) if w.lower() != cfg[1].lower()]
            if other and not has_sens:
                f.append(_fail("CONFIG_MIXING", f"mentions another configuration without a sensitivity claim: {sent[:120]}"))
        return f

    # V11 unsupported claim types
    def v11(self, expl, units, full_text):
        f = []
        for sid_, i, sent, ids, refs, toks in units:
            if UNSUPPORTED_PATTERNS.search(sent):
                f.append(_fail("UNSUPPORTED_CLAIM_TYPE", f"pattern in: {sent[:120]}"))
            elif not _v11()[0].search(sent) and (EXTRAPOLATE.search(sent) or (_v11()[1].search(sent) and MODAL.search(sent))):
                f.append(_fail("UNSUPPORTED_CLAIM_TYPE", f"statement about an untested setting: {sent[:120]}"))
        return f


def verify(expl, claims, outcome, req, catalog=None, attempt: int = 1, earlier_format: bool = False) -> VerificationReport:
    """`earlier_format`: only for checking a stored bundle whose report is in a format before "requested-scope"."""
    return Verifier(claims, outcome, req, catalog, earlier_format).verify(expl, attempt)
