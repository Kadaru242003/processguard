"""What an answer may say, decided by what the question asked for (Dec 21, 2026).

The scope comes from the validated request, never from the question's wording or the explanation:

- values: the question asked only for values. No ranking, comparison or trade-off of scenarios belongs in the answer.
- limits: scenarios are checked against limits, with no goal. Nothing was ranked.
- comparison: scenarios are set side by side, with no goal. A pair may be compared on a named quantity; nothing is ranked.
- ranking: the scenarios were ranked on one quantity, the goal, and on nothing else.

Two things follow from the scope. `permitted` says which computed claims the explainer is given, may cite and the report
shows. `violation` checks the wording: outside a ranking on the goal, a clause may use only the vocabulary below. A list
of forbidden phrases misses the next paraphrase ("leads on", "takes first place", "the strongest option"); a closed
vocabulary rejects any word it does not know. A rejected explanation is repaired or withheld, and the deterministic
report stands either way, so an unknown harmless word costs a rewrite, never a wrong answer.
"""
from __future__ import annotations

import re

from .metrics import METRICS

VALUES, LIMITS, COMPARISON, RANKING = "values", "limits", "comparison", "ranking"
WITHHELD = {VALUES: ("ranking", "pareto", "difference")}


def scope_of(req) -> str:
    if req.objective is not None:
        return RANKING
    if req.constraints:
        return LIMITS
    return VALUES if req.extra_metrics else COMPARISON


def permitted(claim, req) -> bool:
    """May this claim be given to the explainer, cited, and shown in the report? Every claim stays in the evidence."""
    if claim.type == "ranking":
        return req.objective is not None and claim.metric_id == req.objective.metric
    return claim.type not in WITHHELD.get(scope_of(req), ())


# ------------------------------------------------------------------------------------------------ the vocabulary
_BASE = """
a an the this that these those it its they their them there here which who whose what where when if as and or but so because
since while whereas although though however therefore thus also still yet likewise respectively only just both each every
any all some none no not nothing neither nor of in on for with without at by from to into across per about via during
throughout through is are was were be been being has have had do does did can cannot may your you we our
two three four several more-than
value values metric metrics quantity quantities figure figures number numbers result results outcome request requests
requested question questions ask asks asked objective objectives goal goals constraint constraints limit limits limited
criterion criteria scenario scenarios run runs case cases configuration configurations routing timestep minute minutes
window evaluation period simulation simulations simulated analysis analyses report reports reported reporting table data
dataset file unit units day days duration durations violation violations time event events index energy subtotal
concentration concentrations effluent modeled model models sensitivity sensitivities robustness flag flags flagged
stability claim claims source sources recommendation recommendations plant plants dimensionless money currency summary
section part parts comparison screening screened screen side
show shows shown list lists listed give gives given come comes use uses used using cover covers covered include includes
included set sets state states stated describe describes described apply applies applied assess assessed check checks
checked raise raised require requires required contain contains contained record records recorded store stored provide
provides provided retrieve retrieved present presents presented compute computed calculate calculated test tested see
watch watching worth note noted add added define defined specify specified specifies select selected name named
perform performed evaluate evaluated follow-up previously previous uploaded upload package reference precomputed
remain remains available assessment supply supplied reading readings average mean statistic statistics weighted
pass passes passed fail fails failed feasible answer answers answered answering answerable operating operation
constrain constrained unconstrained outside preset presets step steps package storm-bypass bypass storm study decision
decisions benchmark correspond corresponds kla open-loop loop evidence bsm such instead outcomes stay stays view inside names operate
""".split()
_LIMIT_WORDS = """
passing satisfy satisfies satisfied satisfying meet meets met meeting failing exceed exceeds exceeded exceeding exceedance
exceedances violate violates violated violating margin margins threshold thresholds against under below above beyond over
within infeasible feasibility empty stable stably consistent consistently unchanged sensitive sensitivities range ranges ranging vary varies varied varying changes change changed differ differs different
same simultaneously together jointly material materiality near concern concerns unconstrained constrained tight tighten
relax relaxed relaxing relaxation revisit marked other another single itself identified considered context separate
than between difference differences compared compares compare comparing versus relative respect pair minus
tradeoff tradeoffs trade-off trade-offs side-by-side open-ended
pareto front frontier non-dominated nondominated dominated dominates dominate dominating dominance lie lies sit sits form
forms consist consists member members among closest priority order-of-priority additional further would could can
narrow narrows identify identifies confirm confirming meaning reflecting reflect reflects up exactly must exist exists
alongside candidate candidates carry carries evaluates even example making make makes yield yields yielding impose imposes
operator sole unique quantified warrant monitoring noting non-zero notable assessments defining leaving inspection
moving definitions count counts current either needs need top-priority inconclusive becomes possible claimed
means mean misses miss missed including energies infeasibility treat recommend simply explains choosing meaningful alone
""".split()
_DENIED_WORDS = set("rank ranks ranked ranking rankings best first ahead top winner winners preferred recommended overall "
                    "order ordered called singled out picked chosen tied identified declared single".split())
_PHRASES = re.compile(
    r"\bpriority order(?:ing)?\b|\bone (?:of|scenario|constraint|limit|metric|condition|part)\b|\brather than\b|\b(?:less|fewer|more|lower|higher)(?: violation days)? than (?:the|a|its|this) "
    r"(?:threshold|limit)\b|\b(?:less|more)(?: [\w()-]+){0,5} than (?:the|its) limit allows\b|\b(?:values?|results?|listed|shown|given|reported)\s+(?:listed\s+|shown\s+)?(?:below|above)\b|"
    r"\bunder (?:the|this) (?:one-minute|fifteen-minute|(?:1|15)-minute|requested|same|selected|uploaded)?\s*[\w-]*\s*[\w-]*\s*"
    r"configuration\b|\bas well as\b|\bin addition\b|\bat least one\b|\bpart of the robustness check\b|"
    r"\b(?:no|not|cannot|untested)\b[^.;:]{0,30}\b(?:interpolat\w*|extrapolat\w*)\b|\bnot an? operating recommendation\b|"
    r"\bnot (?:(?:a|the) (?:global )?optimum|globally optimal)\b", re.I)
#: A comparison or superlative that rule V6 checks against the stored values; allowed only when the caller says it can
CHECKED = re.compile(r"(?:low|less|short|few|small|high|long|great|larg)(?:er|est)?|less|least|more|most", re.I)
#: With no scenario named, "ranking" is only a topic ("a ranking needs an objective"), not a ranking of anything
TOPIC = {"ranking", "rankings"}
_NOT_RANKED = re.compile(r"\b(?:is|are|was|were) not ranked\s*(?:here)?\W*$|\b(?:does|do|did) not name (?:a|any) "
                         r"(?:preferred|best) (?:scenario|one)\W*$", re.I)
#: Allowed words that rank one scenario over another by position ("S100 is above S075", "S100 is over the others")
_ONE_OVER_ANOTHER = re.compile(r"\b(above|below|over|under|beyond|before|against)\s+(?:#|(?:the|all|every|any)\s+(?:others?|rest|"
                               r"(?:other\s+)?(?:two|scenarios?|runs?)))", re.I)
_CLAUSES = re.compile(r"[;:]|,?\s+\b(?:because|so|since|whereas|while|but|although|though|however)\b|,\s*(?:and|or|with|yet)\b|"
                      r",\s*(?=meaning\b)|\band\s+(?=(?:no|none|nothing|neither)\b)", re.I)
_DENIAL = re.compile(r"^\W*(?:(?:therefore|thus|here|also|and|meaning|this means|that|since|because|as)\W+)*(?:there (?:is|was|are|were) )?"
                     r"(?:no|none|nothing|neither)\b", re.I)
_PH = re.compile(r"\{\{[^{}]*\}\}")
_WORD = re.compile(r"[A-Za-z][A-Za-z'-]*")


def _label_words() -> frozenset[str]:
    from .explain import CONFIG_PHRASE, UNSUPPORTED_WORDS, prose_label
    out = set()
    for t in [prose_label(m) for m in METRICS] + [m.label for m in METRICS.values()] + list(METRICS) + \
            list(CONFIG_PHRASE.values()) + list(UNSUPPORTED_WORDS.values()):
        for w in _WORD.findall(t.lower()):
            out |= {w, *w.split("-"), *w.split("_")}
    # words that carry a comparison when they stand alone are read only inside the full label (see strip_labels)
    return frozenset(out - {"upper", "best", "possible", "real", "world", "real-world", "outside", "another"})


_LABELS: list = []


def strip_labels(t: str) -> str:
    """The text without scenario ids' neighbours: full metric labels and unsupported-topic phrases removed as units."""
    if not _LABELS:
        from .explain import UNSUPPORTED_WORDS, prose_label
        names = {prose_label(m) for m in METRICS} | {m.label for m in METRICS.values()} | set(UNSUPPORTED_WORDS.values())
        _LABELS.append(re.compile("|".join(sorted((re.escape(x) for x in names if len(x) > 3), key=len, reverse=True)), re.I))
        _LABELS.append(_label_words())
    return _LABELS[0].sub(" ", t)


BASE, LIMIT = frozenset(_BASE), frozenset(_BASE) | frozenset(_LIMIT_WORDS)


def unknown_words(clause: str, scope: str, ids_rx, denied: bool = False) -> list[str]:
    """Words of one clause that the scope's vocabulary does not hold."""
    t = _PHRASES.sub(" ", strip_labels(ids_rx.sub(" ", _PH.sub(" ", clause))))
    allowed = BASE if scope == VALUES else LIMIT
    out = []
    for w in _WORD.findall(t):
        w = w.lower().removesuffix("'s").strip("'-")
        if len(w) < 2 or w in allowed or w in _LABELS[1] or (denied and w in _DENIED_WORDS):
            continue
        if "-" in w and all(p in allowed or p in _LABELS[1] or (denied and p in _DENIED_WORDS) for p in w.split("-")):
            continue
        out.append(w)
    return out


def is_denial(clause: str, ids_rx) -> bool:
    """A clause that says nothing was ranked: "no scenario is ranked first", or "S075 and S125 were not ranked". One that
    names a scenario beside the denial ("no scenario ranks above S100") is a ranking."""
    if ids_rx.search(clause):
        rest = " ".join(ids_rx.sub(" ", clause).split()).strip(" ,.")
        return bool(re.fullmatch(r"(?:(?:the )?scenarios? )?(?:,|and|or|\s)*(?:is|are|was|were) not (?:ranked|compared)"
                                 r"(?: (?:here|against each other))?", rest, re.I))
    if _NOT_RANKED.search(clause):
        return True
    return bool(_DENIAL.match(clause)) and not re.search(r"\bother\b|\bexcept\b|\bbut\b|\banother\b", clause, re.I)


def clauses_of(sentence: str) -> list[str]:
    return [c for c in _CLAUSES.split(sentence) if c and c.strip()]


def violation(sentence: str, scope: str, ids_rx, comparative_ok, also=frozenset()) -> str | None:
    """The first wording in this sentence that the scope does not allow, or None. `comparative_ok(sentence)`: is this a
    comparison of two named scenarios on a named quantity, which rule V6 can check against the results? `also`: words
    allowed for this answer beside the vocabulary (a partial answer says what was left out)."""
    over = _ONE_OVER_ANOTHER.search(ids_rx.sub("#", _PH.sub(" ", sentence)))
    if over:
        return over.group(1)
    for clause in clauses_of(sentence):
        bad = [w for w in unknown_words(clause, scope, ids_rx, denied=is_denial(clause, ids_rx)) if w not in also]
        if scope != VALUES and not ids_rx.search(sentence):
            bad = [w for w in bad if w not in TOPIC]
        if scope != VALUES and bad and all(CHECKED.fullmatch(w) for w in bad) and comparative_ok(sentence):
            continue
        if bad:
            return bad[0]
    return None
