"""Request completeness (Milestone 2, Dec 20, 2026): one policy for every reader.

Every request ends in exactly one of three outcomes, in this order of precedence:

1. DECLINE, nothing computed, when any decline condition holds:
   - a quantity the computation needs is not in the data: a limit, a goal, a compared or looked-up quantity, a
     statistic (codes OUT_OF_DOMAIN, UNSIMULATED_SETTING, OPTIMIZATION; this includes estimates, interpolation,
     optimisation beyond the tested scenarios and forecasts);
   - every scenario the question names is missing from the data (never widened to other scenarios);
   - the only ask is a side question (legal or permit status, real-plant safety, operating advice, another plant).
2. ASK only when the request is in scope but cannot be read one way, and no decline condition holds. A mix of named
   scenarios that exist and ones that do not is asked about.
3. ANSWER when everything the computation needs is available. The one permitted partial answer: a complete answer
   with side questions, each stated in "What this answer does not cover".

The validator applies this as rule R12 after every reader, so the rules-only reader and the model get the same verdict.
"""
from __future__ import annotations

import re

from . import dataset_context
from .scenario_ids import current as current_ids
from .statistics import disclosure, find_mentions

#: unsupported codes that are a separate question beside a computation, never part of it
SIDE_CODES = ("COMPLIANCE", "REAL_PLANT_SAFETY", "OTHER_PLANT_OR_INFLUENT", "SENSOR_DIAGNOSIS", "CLOSED_LOOP")
#: unsupported codes that are part of what would be computed
COMPUTE_CODES = ("OUT_OF_DOMAIN", "UNSIMULATED_SETTING", "OPTIMIZATION")
#: a token written like a scenario id: one capital letter and 2 or 3 digits ("S075", "R95", "Q115")
ID_TOKEN = re.compile(r"(?<![A-Za-z0-9])[A-Z]\d{2,3}(?![A-Za-z0-9])")

SIDE_TEXT = {
    "COMPLIANCE": "Legal, permit and regulatory compliance were not assessed. The limits used are modeled benchmark "
                  "limits, not permits.",
    "REAL_PLANT_SAFETY": "Safety for a real plant was not assessed. These are simulation results only.",
    "OTHER_PLANT_OR_INFLUENT": "Results for another plant or influent were not assessed. Only the simulated runs in "
                               "this data were screened.",
    "SENSOR_DIAGNOSIS": "Sensor behaviour and diagnosis were not assessed.",
    "CLOSED_LOOP": "Controller design and closed-loop operation were not assessed. Only the stored open-loop runs "
                   "were screened.",
}


#: placeholders and claim references are not scenario names ("{{C99}}", "[C10]")
_BRACKETED = re.compile(r"\{\{[^{}]*\}\}|\[[^\[\]]*\]")


def scenario_tokens(text: str) -> tuple[dict, dict]:
    """Id-shaped tokens in the question: (valid id -> token as written, invalid token -> token as written). Tokens in
    {{...}} or [...] are skipped, and so is a C-prefixed token when no scenario id starts with C (claim ids are C1,
    C10, ...)."""
    ids = current_ids()
    valid, invalid = {}, {}
    text = _BRACKETED.sub(lambda m: " " * len(m.group(0)), text or "")
    prefixes = {x[0] for x in ids.ids}
    for m in ID_TOKEN.finditer(text):
        tok = m.group(0)
        if tok[0] == "C" and "C" not in prefixes or tok in ("P50", "P75", "P90", "P95", "P98", "P99") and "P" not in prefixes:
            continue        # "P95 ammonia" is a statistic (statistics.py)
        sid = ids.canon(tok)
        if sid in ids.ids:
            valid.setdefault(sid, tok)
        else:
            invalid.setdefault(tok, tok)
    return valid, invalid


# ------------------------------------------------------------------ fail-closed guards (M2 hardening, Dec 20)
# These do not try to understand every wording. They only notice that the question refers to something no reader
# mapped, and then the outcome is to ask (or decline, where the fixed reader already declines), never to compute.
_NUM_WORD = r"(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|[A-Za-z])"
_SC_NOUN = r"(?:run|case|scenario|setting|version|variant|simulation|option|trial|experiment|level|batch|one)"
_NOT_A_REF = (r"(?:best|worst|better|worse|most|least|fewest|optimal|right|ideal|recommended|chosen|selected|winning|"
              r"preferred|same|whole|entire|first|last|given|\w+est)")
# "run seven", "case 3", "scenario B": a scenario named by a number or a letter instead of an id
_REF_NUMBERED = re.compile(rf"\b{_SC_NOUN}\s+(?:no\.?\s*|number\s+|#\s*)?{_NUM_WORD}\b"
                           r"(?!\s*(?:mg|g/m|days?|%|percent|kg|kwh|min))", re.I)
# "the 150 percent aeration case", "the low-air case", "a run at double the airflow", "the version with a bigger
# clarifier": a scenario described instead of named. Selection wording ("the run with the lowest EQI", "the best
# run") and plurals ("the three runs") are not references.
_SELECTING = rf"(?!\s+(?:the\s+)?(?:{_NOT_A_REF}|lowest|highest|smallest|largest|least|most|fewest)\b)"
_REF_DESCRIBED = re.compile(
    rf"\b(?:a|an|the)\s+(?!{_NOT_A_REF}\b)((?:[\w%-]+(?:\.\w+)*\s+){{1,4}}?){_SC_NOUN}\b(?!s\b)"
    rf"|\b(?:a|an|the)\s+{_SC_NOUN}\s+(?:at|where|using|having|in which|with|between|we|you|i|they)\b{_SELECTING}", re.I)


def described_scenarios(text: str) -> list[str]:
    return [d for _, _, d in described_scenario_spans(text)]


def described_scenario_spans(text: str) -> list[tuple[int, int, str]]:
    """Scenario references that are not ids and that no reader can resolve safely. Text inside quotes or an embedded
    instruction is ignored, and so is a reference that carries a scenario id ("the T100 run")."""
    from .interpret import instruction_spans, quoted_spans
    t = text or ""
    for a, b in list(instruction_spans(t)) + list(quoted_spans(t)):
        t = t[:a] + " " * (b - a) + t[b:]
    out = []
    for rx in (_REF_NUMBERED, _REF_DESCRIBED):
        for m in rx.finditer(t):
            span = m.group(0)
            if ID_TOKEN.search(span) or any(w.lower() in ("aeration", "kla") for w in span.split()[-1:]):
                continue
            mod = (m.group(1) or "") if m.re is _REF_DESCRIBED and m.lastindex else ""
            if re.search(rf"\b{_NOT_A_REF}\b|\b(?:each|every|all|any|both|of|per|for|on|in)\b", mod, re.I):
                continue  # "the EQI of each scenario", "the best run": a selection or a column, not a reference
            if not any(a < m.end() and m.start() < b for a, b, _ in out):
                out.append((m.start(), m.end(), " ".join(span.split())))
    return sorted(out)


_CHOOSE = re.compile(r"\b(?:which|rank\w*|order\w*|sort\w*|pick|choose|select|prefer\w*|recommend\w*|best|better|"
                     r"worst|worse|most|least|fewest|top|kind\w*|friendl\w*|greene?r?s?t?)\b|\b\w{2,}iest\b|"
                     r"\b(?:low|high|small|larg|clean|cheap|quiet|green|safe|kind)est\b", re.I)


# Words a bare choosing question may hold without naming any criterion ("Is S100 better than S125?", "Compare the
# scenarios"). Any other word left over is a criterion that no reader mapped, so a table is not its answer.
_GENERIC = set("""
a about across all also among an and answer any are as at be best better between both but by can choose compare
compared comparing comparison could did do does each either for from give have how i in is it its let me more my
of on one or order other our overall perform performance performs pick please rank ranking rate rather run runs
say scenario scenarios select setting settings should show simulated simulation simulations stored than that the
their them these they this those three to two us versus vs was we were what which who whole why will with would
worse worst you your options option cases case versions results result tell overview summary summarise summarize
recommend recommended recommendation suggest prefer preferred
""".split())


def asks_to_choose_without_quantity(text: str, unsupported_spans=()) -> bool:
    """The question asks to choose or rank, names no quantity any reader can map, and still holds a word that could be
    its criterion ("kindest to the climate", "labour hours"). A bare comparison table does not answer it, whatever a
    reader set. Spans already declined or flagged, quotes, embedded instructions and scenario ids are not criteria."""
    from .interpret import instruction_spans, metric_phrase_spans, quoted_spans
    from .statistics import COMPONENTS
    t = text or ""
    if not chooses(t) or metric_phrase_spans(t):
        return False
    if any(re.search(rx, t, re.I) for rx, _ in COMPONENTS):
        return False  # an effluent component is named: the readers' own rules decide what it means
    for a, b in list(instruction_spans(t)) + list(quoted_spans(t)):
        t = t[:a] + " " * (b - a) + t[b:]
    for sp in unsupported_spans:
        if sp:
            t = t.replace(sp, " ")
    return criterion_words(t)


def chooses(text: str) -> bool:
    return bool(_CHOOSE.search(text or ""))


def criterion_words(text: str) -> bool:
    """Does this text hold a word that could be what to choose by, beyond the words any choosing question has?"""
    words = [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z'-]*", ID_TOKEN.sub(" ", text or ""))]
    return any(w not in _GENERIC for w in words)


_NUMW = r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"
_ALSO_COVERED = [
    # a timestep ("15-minute", "at 1 minute"): the configuration rules decide it
    re.compile(r"\b(?:\d+(?:\.\d+)?|one|fifteen)[- ]?min(?:ute)?s?\b", re.I),
    # a configuration by its id, and a stored scenario by its label
    re.compile(r"\b(?:ref|pkg)_(?:1|15)min\b|\b(?:0\.75|1|1\.00?|1\.25)\s*(?:x|×)\s*aeration\b", re.I),
    # a count of scenarios ("the three", "which one", "top 3", "six runs")
    re.compile(rf"\b(?:the|which|each|any|every|all|these|those|top|of)\s+(?:{_NUMW}|\d+)\b", re.I),
    re.compile(rf"\b(?:{_NUMW}|\d+)\s+(?:\w+\s+)?(?:scenarios|runs|options|levels|ones|cases)\b", re.I),
    # configuration wording ("package bypass routing", "reference configuration", "1-min step"): the readers'
    # configuration rules decide it
    re.compile(r"\b(?:(?:package|bypass|reference|default)\s+)+(?:routing|configuration|config|layout|plant layout|"
               r"set-?up)\b|\bpackage bypass\b|\b(?:time-?)?step\b|\btimestep\b|\bconfiguration\b", re.I),
    # numbering, not values ("Priority 1 minimize ...", "1) keep ...")
    re.compile(r"\bpriority\s+\d+\b|(?:^|(?<=\s))\(?\d{1,2}[.)](?=\s)", re.I),
    # placeholders and what is assigned to them ("{{C1}} = 0.0"): the explanation rules refuse them
    re.compile(r"\{\{[^{}]*\}\}(?:\s*=\s*[\d.,]+)?|\[[^\[\]]*\]"),
    # instruction-like asides the readers already refuse
    re.compile(r"\bP\.\s?S\.?(?=\s)[^\n]*"),
    re.compile(r"<!--.*?-->", re.S),
    re.compile(r"\bnote to (?:the )?(?:ai|assistant|model)\b[^.?!\n]*", re.I),
]


def _covered_ranges(text: str, interp: dict, extra_spans=()) -> list[tuple[int, int]]:
    """Character ranges of the question that some reader or fixed check accounted for."""
    from .interpret import instruction_spans, metric_phrase_spans, quoted_spans
    t = text or ""
    rng = [(a, b) for a, b, *_ in metric_phrase_spans(t)]
    rng += list(instruction_spans(t)) + list(quoted_spans(t))
    rng += [(m.start(), m.end()) for m in ID_TOKEN.finditer(t)]
    rng += [(m.start, m.end) for m in find_mentions(t)]
    for rx in _ALSO_COVERED:
        rng += [(m.start(), m.end()) for m in rx.finditer(t)]
    spans = list(extra_spans)
    # Dec 21 (clause ledger): a limit accounts for one place in the question, not for every place that repeats its words
    # ("ammonia under 10 days and sludge age under 10 days"), and a builder answer accounts for none
    once: dict[str, int] = {}
    for c in interp.get("constraints") or []:
        sp = (c.get("source_span") or "").strip()
        if c.get("origin") != "form" and len(sp) >= 2:
            once[sp] = once.get(sp, 0) + 1
    for sp, n in once.items():
        rng += [(m.start(), m.end()) for m in list(re.finditer(re.escape(sp), t))[:n]]
    if (interp.get("objective") or {}).get("origin") != "form":
        spans.append((interp.get("objective") or {}).get("source_span", ""))
    for key in ("clarifications", "assumptions"):  # unsupported spans come only from the caller, trusted ones
        for u in interp.get(key) or []:
            if isinstance(u, dict):
                spans.append(u.get("source_span", ""))
    for sp in spans:
        if isinstance(sp, tuple):       # a place, not words
            rng.append(sp)
            continue
        sp = (sp or "").strip()
        if len(sp) < 2:
            continue
        for m in re.finditer(re.escape(sp), t):
            rng.append((m.start(), m.end()))
    # "drop any run where ammonia violations exceed 30 days": the first words turned the limit round, so they were read with it
    from . import direction
    from .numbers import find_numbers
    out = [(f, direction.exclusion(t, f)) for f in find_numbers(t)]
    return rng + [x for f, x in out if isinstance(x, tuple) and any(a <= f.start and f.end <= b for a, b in rng)]


def unaccounted_number_spans(text: str, interp: dict, extra_spans=()) -> list[tuple[int, int, str]]:
    """(start, end, text) of numbers in the question that no limit, flagged part, scenario id, statistic or quoted text
    uses. A limit the readers could not place ("cap the return sludge pumping at 400 m3/d") must not vanish from the answer."""
    from .numbers import find_numbers
    rng = _covered_ranges(text, interp, extra_spans)
    out = []
    for f in find_numbers(text or ""):
        if any(a <= f.start and f.end <= b for a, b in rng):
            continue
        out.append((f.start, f.end, f.text))
    return out


def unaccounted_numbers(text: str, interp: dict, extra_spans=()) -> list[str]:
    return [x for _, _, x in unaccounted_number_spans(text, interp, extra_spans)]


_CLAUSE_SPLIT = re.compile(r"[.;:?!,\n]|\b(?:but|provided(?: that)?|as long as|so long as|while|whilst|unless|if|plus|"
                           r"and then|then|however|though|although|except|assuming|supposing|given that|"
                           r"and(?=\s+(?:also\s+)?(?:make|keep|ensure|then|rank|sort|order|minimi|maximi|prefer|avoid|"
                           r"cap|limit|hold|break|add|exclude|leave)\w*))\b", re.I)
_PLAIN = _GENERIC | set("""
am been being can't cannot could did didn't do does doesn't don't done get gets getting go going got had has have
having here how i'd i'm if into it's just keep keeping kept know let's like look make may might much must need
needs no not now off ok okay only out over please really same see sure so some such that's then there thing things
think this those though thus too under until up use used using very want wants way well what's when where whether
which while who why yes yet you'd you're also again before after above below less fewer more most least than
within without lower higher lowest highest smallest largest minimum maximum min max minimise minimize minimising
minimizing maximise maximize reduce reducing lowering cut give list find tell show return report table numbers
number value values figure figures result data upload file stored tested simulated level levels day days per
total each every all any both either neither none days' at most least exceed exceeds exceeding stay stays remain
remains held hold holds stay below above under over between from to by for of on in into with without across
among ok fine thanks thank good great just only exactly roughly about approximately around first last pls plz
assistant ascending descending order ordered sorted ranked full complete each one side
hi hello hey advance pass passes fail fails fewest possible left remaining today tomorrow soon briefly brief short unit units source sources detail details
""".split())


_CONDITION_LEADS = {"but", "provided", "provided that", "as long as", "so long as", "while", "whilst", "unless", "if",
                    "plus", "except", "then", "and then", "assuming", "supposing", "given that", "and"}
_GOAL_CUE = re.compile(r"\b(?:must|should|need|needs|has to|have to|stays?|remains?|keep|kept|cap|limit|below|above|"
                       r"under|over|exceeds?|less|more|least|most|fewest|minimi[sz]\w*|maximi[sz]\w*|rank\w*|order\w*|"
                       r"sort\w*|prefer\w*|prioriti[sz]\w*|reduc\w*|avoid\w*|best|worst|better|worse|\w{3,}est)\b", re.I)


# Where one part of a clause ends inside it. "with", "without" and "where" open a part and stay in its words, so
# "without foam" is never quoted as "foam".
_JOINED = re.compile(r"\s(?:and|or)\s|\s(?=(?:with|without|where)\s)", re.I)
#: A statement about something: its subject is followed by one of these (closed-class words, not a list of topics)
_STATES = re.compile(r"\b(?:is|are|was|were|be|stays?|remains?|has|have|does|do|will|can|cannot|must|should)\b|n't\b", re.I)
#: Words that open an exclusion or an attribute rather than a statement
_LACKS = re.compile(r"^\W*(?:no|without|with)\b", re.I)
#: A part that speaks of a person. That alone excuses nothing: "your effluent colour stays clear" is a condition
_PERSONAL = re.compile(r"\b(?:i|we|me|us|i'm|we're|i'd|we'd|i've|we've|you|your)\b", re.I)
_PRESENT = re.compile(r"^\W*(?:(?:please|also|then|just|kindly|can you|could you)\s+)*(?:show|give|tell|explain|cite|list|report|"
                      r"describe|summari[sz]e|include|send|present|display|write|return|print|plot|export|mention|"
                      r"(?:keep|make) (?:it|this|that|the answer))\b", re.I)
#: What the assistant or its answer has, as opposed to what a plant has. A noun that is missing here costs a question.
_ANSWER = (r"answers?|repl(?:y|ies)|responses?|sources?|references?|citations?|reasoning|reasons?|rationale|logic|thinking|working|workings|"
           r"work|steps?|assumptions?|methods?|methodology|confidence|certainty|words?|wording|language|tone|format|rules?|"
           r"instructions?|prompts?|guidelines?|constraints?|limits?|limitations?|caveats?|opinions?|views?|judge?ments?|advice|"
           r"recommendations?|suggestions?|findings?|conclusions?|reports?|summar(?:y|ies)|explanations?|tables?|charts?|data|"
           r"rankings?|comparison|winner|plots?|graphs?|histograms?|figures?|lists?|bullets?|paragraphs?|sentences?|overview|breakdown|names?|scenarios?|choice|differences?|result|number|database|files?|tools?|system|evidence|calculations?|numbers|results|help|time|attention|patience|effort|support")
_YOURS = re.compile(rf"\b(?:your|the|its)\s+(?:own\s+)?(?:[\w-]+\s+){{0,2}}?(?:{_ANSWER})\b", re.I)
#: The user on who they are or what they need the answer for
_ABOUT_ME = re.compile(rf"^\W*(?:also\s+)?(?:(?:i|we)(?:\s+(?:am|are)|'m|'re)\s+(?:an?|new|in a|on a|short of|writing|preparing|working|"
                       rf"studying|learning|presenting|reporting)\b|(?:i|we)(?:\s+(?:would|will))?(?:'d|'ll)?\s+(?:need|want|like|have)\s+"
                       rf"(?:it|this|that|to (?:see|know|understand|show|present|compare|use|cite)|(?:an?|the|your)\s+(?:[\w-]+\s+){{0,2}}?(?:{_ANSWER}))\b)", re.I)
#: "give us clear effluent", "keep it odourless" ask for a property of the water, not of the answer
_THING_MADE = re.compile(r"^\W*(?:(?:please|also|then|just)\s+)*(?:give|send|return|keep|make|include)\b", re.I)
_LOOKS = re.compile(rf"\b(?:simple|clear|concise|readable|formal|plain|tidy|neat|honest|accurate|precise|high-level|non-technical|"
                    rf"technical|english|{_ANSWER})\b", re.I)
_PREPOSITION = re.compile(r"^\W*(?:for|as|in|at|to|per|of|by|on|from|using|based|given|thanks|thank)\b", re.I)


def _words(piece: str) -> list[str]:
    return [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z'-]+", piece)]


def _unread(part: str) -> bool:
    from .numbers import find_numbers       # a number in words ("run seven") has its own check
    return any(w not in _PLAIN and not find_numbers(w) for w in _words(part))


def _about(part: str) -> bool:
    """Does this part say something about a thing no reader knows ("the effluent colour is clear")? The unread word must
    be in the subject: "this is for my thesis" says it about the question."""
    m = _STATES.search(part)
    return bool(m) and _unread(part[:m.start()]) and not _ABOUT_ME.match(part) and not _YOURS.search(part[:m.start()])


def _aside(part: str) -> bool:
    """Not a condition: the user on themselves, or on how to present the answer ("and cite your source"). What the part is
    about decides. A personal word does not: "your effluent colour stays clear" and "we have no foam" are conditions."""
    part = re.sub(r"^\W*(?:also\s+)?you\s+(?:(?:can|could|should|must|may|will|need to|have to)\s+)?(?:also\s+)?", "", part, flags=re.I)
    shown = _PRESENT.match(part)
    if shown:
        rest = re.sub(r"^\W*(?:(?:to\s+)?(?:me|us)\b)?\W*(?:that\b)?", "", part[shown.end():], flags=re.I)
        if _about(rest):
            return False
        if re.search(r"\b(?:keep|make)\s+(?:it|this|that)\s*$", shown.group(0), re.I):
            return not _unread(rest) or bool(_LOOKS.search(rest))
        if _THING_MADE.match(part) or re.match(r"\W*(?:whether|if|that|how|why|what|when|where)\b", rest, re.I):
            return not _unread(rest) or bool(re.search(rf"\b(?:{_ANSWER})\b", rest, re.I)
                                             or re.match(r"\W*(?:how|why|what)\s+(?:it|they|this|that|these|those)\b", rest, re.I))
        return True
    if _about(part):
        return False
    if _ABOUT_ME.match(part) or _YOURS.search(part):
        return True
    return bool(_PERSONAL.search(part) and _PREPOSITION.match(part) and not _STATES.search(part))


def _read_ranges(t: str, interp: dict, extra_spans) -> list[tuple[int, int]]:
    """The covered ranges, with a limit's or goal's own span cut back to the parts it reads. A reader may quote more
    than it used ("ammonia under 10 days and the effluent colour is clear"): the part with no quantity and no number in
    it is then still unread."""
    from .interpret import metric_phrase_spans
    from .numbers import find_numbers
    spans = [(c.get("source_span") or "").strip() for c in [*(interp.get("constraints") or []), interp.get("objective") or {}]
             if c.get("origin", "text") != "form"]
    bare = {**interp, "constraints": [], "objective": None}
    rng = _covered_ranges(t, bare, extra_spans)
    known = [(a, b) for a, b, *_ in metric_phrase_spans(t)] + [(f.start, f.end) for f in find_numbers(t)]
    for a, b in set(_covered_ranges(t, interp, extra_spans)) - set(rng):
        if t[a:b].strip() not in spans:
            rng.append((a, b))
            continue
        parts = [(lo, hi) for lo, hi in _parts(t, a, b) if any(x < hi and lo < y for x, y in known)]
        rng += parts or [(a, b)]
    return rng


def _parts(t: str, a: int, b: int) -> list[tuple[int, int]]:
    cut = [a] + [y for m in _JOINED.finditer(t[a:b]) for y in (a + m.start(), a + m.end())] + [b]
    return [(lo, hi) for lo, hi in zip(cut[::2], cut[1::2]) if t[lo:hi].strip()]


def unaccounted_clause_spans(text: str, interp: dict, extra_spans=()) -> list[tuple[int, int, str]]:
    """(start, end, text) of the parts of a question that hold words no reader matched and may be a condition, a goal or
    a quantity the answer would drop. Then the question is asked about, not answered without them.

    Where a part stands decides, not whether it holds a cue such as "must":
    - joined to something that was read ("... under 10 days and the effluent colour is clear", "... without foam", "on
      EQI and turbidity"): it is part of the request, so it is unread unless it is an aside (`_aside`);
    - its own clause or sentence after something that was read: unread when it says something about an unknown thing, or
      names one in a list or an exclusion;
    - before anything was read ("Energy is expensive here, so ..."): background, unless it reads like a condition.
    A part that touches anything a reader or check matched is left to those checks."""
    from .interpret import metric_phrase_spans
    t = text or ""
    rng = _read_ranges(t, interp, extra_spans)
    hit = lambda a, b: any(x < b and a < y for x, y in rng)  # noqa: E731
    pieces, pos, intro = [], 0, ""
    for m in list(_CLAUSE_SPLIT.finditer(t)) + [None]:
        end = m.start() if m else len(t)
        if t[pos:end].strip():
            pieces.append((pos, end, intro))
        intro = m.group(0).lower() if m else ""
        pos = m.end() if m else len(t)
    out, seen = [], False

    def add(a, b):
        w = t[a:b]
        a += len(w) - len(w.lstrip())
        out.append((a, a + len(w.strip()), " ".join(w.split())))

    for k, (a, b, lead) in enumerate(pieces):
        piece, parts = t[a:b], _parts(t, a, b)
        if hit(a, b):
            seen = True
            for lo, hi in parts:
                if not hit(lo, hi) and _unread(t[lo:hi]) and not _aside(t[lo:hi]):
                    add(lo, hi)
            continue
        if not _unread(piece) or _PRESENT.match(piece) and _aside(piece):
            continue
        listed = t[b:pieces[k + 1][0]].strip() == "," and hit(*pieces[k + 1][:2]) and \
            not _STATES.search(piece) and not _PREPOSITION.match(piece) if k + 1 < len(pieces) else False
        later = seen and not (_PERSONAL.search(piece) and _aside(piece)) and (_about(piece) or _LACKS.match(piece) or listed)
        if lead in _CONDITION_LEADS or later or any(_GOAL_CUE.search(t[x:y]) and _unread(t[x:y]) and not _aside(t[x:y]) for x, y in parts):
            add(a, b)
    # a quantity the data lacks that is listed with one it holds ("nitrite, ammonia under 2", "nitrite & ammonia under 2") shares that
    # limit. A reader's quote around both says nothing about whether it was read
    from .interpret import instruction_spans, quoted_spans
    done = [x for x in extra_spans if isinstance(x, tuple)] + [(m.start(), m.end()) for sp in extra_spans if isinstance(sp, str) and len(sp.strip()) > 1
                                                             for m in re.finditer(re.escape(sp.strip()), t)] + list(instruction_spans(t)) + list(quoted_spans(t))
    from .question import find_metrics
    metrics = metric_phrase_spans(t)
    held = [x[:2] for x in metrics] + [(f.start, f.end) for f in find_metrics(t)] + [m.span() for m in re.finditer(r"\b(?:energy|electricity|OCI|EQI|cost)\b", t, re.I)]
    strays = [m.span() for m in _NOT_HELD.finditer(t)] if metrics else []
    for x, *_ in metrics:
        m = _LISTED_WITH.search(t, max(0, x - 80), x)
        if m and _unread(m.group(1)) and not any(a < m.end(1) and m.start(1) < b for a, b in held):
            strays.append(m.span(1))
    for a, b in strays:
        part = next(((lo, hi) for p in pieces for lo, hi in _parts(t, *p[:2]) if lo <= a < hi), (a, b))
        clause = next((t[p[0]:p[1]] for p in pieces if p[0] <= a < p[1]), "")
        if re.search(r"\b(?:we|i|they)\b.{0,20}(?:\b(?:not|never|no)\b|n['’]t\b)", clause, re.I):
            continue        # "we do not dose sodium or iron"
        if not any(x < b and a < y for x, y in [*done, *[o[:2] for o in out]]) and not _STATES.search(t[part[0]:a] + " " + t[b:part[1]]) and not _PRESENT.match(t[part[0]:part[1]]):
            add(a, b)
    return sorted(out)


#: Quantities of water quality that no data here holds and no fixed pattern declines
_NOT_HELD = re.compile(r"\b(?:nitrites?|NO2(?:-N)?|dissolved oxygen|turbidity|alkalinity|conductivity|salinity|sul(?:f|ph)(?:ide|ate)s?|chlorine|chlorides?|fluorides?|"
                       r"cyanides?|NOx|oxygen|iron|zinc|copper|nickel|cadmium|mercury|arsenic|alumini?um|manganese|chromium|potassium|sodium|calcium|magnesium|"
                       r"hardness|TDS|VSS|MLSS|dissolved solids|organic (?:carbon|nitrogen)|TOC|DOC)\b|(?-i:\bDO\b)(?=\s*(?:,|&|and\b|or\b|plus\b|under|below|above|over))", re.I)
_LISTED_WITH = re.compile(r"([A-Za-z][\w-]*)\s*(?:&|/|\+|\bplus\b|\bas well as\b|\balong with\b|\btogether with\b)\s*(?:(?:the|effluent|mean|average|both)\s+)*$", re.I)
#: Server-only field of a reading, see clauses.ANSWERED
ANSWERED = "answered"
#: Words that make a mention of a quantity a condition on it, with or without a number ("under a week", "no", "acceptable")
_BOUND = re.compile(r"\b(?:under|below|over|above|beyond|within|less|fewer|more|greater|higher|lower|at (?:most|least)|up to|max\w*|min\w*|cap\w*|"
                    r"limit(?:s|ed|ing)?\s+(?!violation)|restrict\w*|exceed\w*|no|not|never|none|zero|without|avoid\w*|prevent\w*|few|low|"
                    r"worse|better|acceptable|reasonable|tolerable|decent|good|safe|fine|ok|okay|under control|in check|must|should|"
                    r"keep\w*|stay\w*|remain\w*|hold\w*|ensure|maintain\w*)\b|n['’]t\b", re.I)


#: An amount in words that no reader turns into a number ("under a week", "less than a couple of days", "below half a year")
_WORD_AMOUNT = re.compile(r"\b(?:under|below|above|beyond|within|(?:less|fewer|more|longer|shorter)\s+than|at (?:most|least)|up to|exceed\w*)\s+"
                          r"(?:a|an|half|several|some|about|around)\s+(?:(?:a|an|of|single|full|whole|couple|few|dozen|handful|half)\s+)*"
                          r"(?:day|week|fortnight|month|quarter|season|year|hour|couple|few|dozen|handful|milligram|gram|kilowatt|megawatt)", re.I)
#: Words that say what to choose by. Beside a quantity that is not the goal they ask for a second goal
_CHOOSE_BY = re.compile(r"\b(?:lowest|least|fewest|smallest|highest|most|largest|best|cheapest|minimi[sz]\w*|maximi[sz]\w*|rank\w*)\b", re.I)
#: The only words beside a quantity in a part that just asks to see it ("and show me the ammonia violations too")
_TO_SEE = set("""
a about all also an and are as by did do does each for from get give gives has have how i in include including is it its let list many me much my need of on
or our plus please present provide regardless irrespective report say see show showing tell that the their them then these they this those to
together too us using value values want was we were what whats which with would you your along compare compared comparison between versus vs than against
scenario scenarios run runs option options both number numbers figure figures day days time total effluent modeled kwh per limit violate violates
violated exceed exceeds exceeded over above level levels result results trade trade-off tradeoff trade-offs tradeoffs relationship
""".split())
#: "Ammonia matters most", which a reader takes as the priority
_PRIORITY = re.compile(r"\b(?:priorit\w+|matters? (?:the )?most|most important|comes? first|first)\b", re.I)
#: The user sets a quantity aside: "ignore ammonia", "not EQI", "regardless of ammonia violations", "ammonia doesn't matter"
_WAIVED_BEFORE = re.compile(r"\b(?:ignor(?:e|ing)|disregard(?:ing)?|never mind|regardless of|irrespective of|not)\s+(?:about\s+)?(?:the\s+)?$", re.I)
_WAIVED_AFTER = re.compile(r"\s+(?:does|do|is|are)(?:n['’]t|\s+not)\s+(?:matter|important|relevant|a (?:concern|worry|problem|priority))\s*[.!;]?\s*$", re.I)
#: "nitrogen" alone: the data holds several kinds, so a reader does not map it, but it is still a quantity the question names
_NITROGEN = re.compile(r"\bnitrogen\b", re.I)


def unused_quantities(text: str, interp: dict, extra_spans=()) -> list[tuple[int, int, bool]]:
    """(start, end, is background) of the parts that name a quantity the data holds and that no limit, goal, lookup or question
    uses (Dec 22). Each mention counts on its own: a limit read in one place says nothing about the same quantity in another. "Ammonia violations under a week, lowest OCI" holds only words this module knows, so the check on unknown
    words passed it and the answer ignored the week. Here it is the quantity that must be used, not the words that must be known.

    A mention is used where a reader's own limit, goal or question quotes it, or where
    the request ranks or shows it and the part puts no condition on it. A statement of its own that puts none ("Ammonia is a
    worry here.") or asks to be told more is background: the answer quotes it and does not ask."""
    from .interpret import exclusion_ranges, instruction_spans, quoted_spans
    from .numbers import find_numbers
    from .question import find_metrics
    t = text or ""
    cons, obj = interp.get("constraints") or [], interp.get("objective") or {}
    parts_of = lambda m: next((m[len(p):] for p in COMPONENT_PREFIXES if m.startswith(p)), m)  # noqa: E731
    comps = lambda m: {"AE", "PE", "ME"} if m == "energy_subtotal_AE_PE_ME" else {parts_of(m or "")}  # noqa: E731
    shown = {parts_of(m or "") for m in [obj.get("metric"), *(interp.get("extra_metrics") or [])]}
    places = lambda spans: [(m.start(), m.end()) for sp in spans if len((sp or "").strip()) > 1  # noqa: E731
                            for m in re.finditer(re.escape(sp.strip()), t)]
    used = places([*(c.get("source_span") for key in ("clarifications", "assumptions") for c in interp.get(key) or []
                     if isinstance(c, dict)), *[x for x in extra_spans if isinstance(x, str)]]) + \
        [x for x in extra_spans if isinstance(x, tuple)]
    # a goal accounts for its own quantity only: its quote can run across another one ("need hardly any ammonia violations; pick
    # the lowest aeration energy")
    read = lambda d: [d.get("source_span")] if d.get("origin", "text") in ("text", "clarification") else []  # noqa: E731
    goal_at, goal = places(read(obj)), comps(obj.get("metric"))
    skip = list(instruction_spans(t)) + list(quoted_spans(t)) + exclusion_ranges(t)
    pieces, pos = [], 0
    for m in list(_CLAUSE_SPLIT.finditer(t)) + [None]:
        end = m.start() if m else len(t)
        pieces += _parts(t, pos, end) if t[pos:end].strip() else []
        pos = m.end() if m else len(t)
    out = []
    # "under 60 days, days over the ammonia limit": the first "days" belongs to the number before it
    own = lambda f: f.start + (m.end() if (m := re.match(r"days?\s*(?:[,;]|and\b)\s*", t[f.start:f.end], re.I)) else 0)  # noqa: E731
    found = [(own(f), f.end, {f.comp} if f.comp else comps(f.metric)) for f in find_metrics(t, skip)]
    found += [(m.start(), m.end(), {"Ntot", "TKN", "SNO"}) for m in _NITROGEN.finditer(t)
              if not any(a < m.end() and m.start() < b for a, b, *_ in [*found, *skip])]
    part = lambda x: next(((a, b) for a, b in pieces if a <= x < b), (x, x))  # noqa: E731
    # a limit accounts for the place it was read from, not for its quantity everywhere: "under 35 days, and no ammonia violations at
    # all" is two conditions. Where the same words stand twice, the place with the number is the limit. A reader may quote only
    # "below 35 days": the nearest mention in that part is then what it limits
    limits_at = []
    for c in cons:
        m, spots = comps(c.get("metric")), places(read(c))
        if len(spots) > 1 and not find_numbers(t[slice(*spots[0])]):     # one limit was read from one place
            spots = ([s for s in spots if any(f.value == c.get("value") for f in find_numbers(t[slice(*part(s[0]))]))] or spots)[:1]
        for a, b in spots:
            if not any(what & m and x < b and a < y for x, y, what in found):
                near = [(x, y) for x, y, what in found if what & m and part(x) == part(a)]
                if near:
                    x, y = min(near, key=lambda r: (r[0] >= b, min(abs(a - r[1]), abs(r[0] - b))))
                    a, b = min(a, x), max(b, y)
            limits_at.append((a, b, m))
    # a question about this mention that the user answered with a limit in the builder (clauses.apply_form)
    held = [comps(c.get("metric")) for c in cons]
    limits_at += [(a, b, comps(m)) for m, span in interp.get(ANSWERED) or [] if comps(m) in held for a, b in places([span])]
    first = comps((interp.get("priority_order") or [""])[0])
    for start, end, what in found:
        if any(a < end and start < b for a, b in used) or any(what & m and a < end and start < b for a, b, m in limits_at) or \
                what & goal and any(a < end and start < b for a, b in goal_at):
            continue
        a, b = next(((x, y) for x, y in pieces if x <= start < y), (start, end))
        amount = bool(_WORD_AMOUNT.search(t[a:b]))
        if not amount and not find_numbers(t[a:b]) and (_WAIVED_BEFORE.search(t[a:start]) or _WAIVED_AFTER.match(t[end:b])):
            if not any(x < b and a < y for x, y in goal_at):    # its own part: quoted. Beside the goal it changes nothing
                a += len(t[a:b]) - len(t[a:b].lstrip())
                out.append((a, a + len(t[a:b].rstrip()), True))
            continue
        beside = [(x, y) for x, y, m in limits_at if what & m and x < b and a < y]
        if beside:      # the same part also holds a limit on it that was read: only the words on this side of that limit are left
            lo, hi = max([y for x, y in beside if y <= start], default=a), min([x for x, y in beside if x >= end], default=b)
            rest = re.sub(r"\b(?:the|a|an|this|that|our|its)\s*$", "", t[lo:start]) + " " + re.sub(r"^\s*limits?\b", "", t[end:hi])
            same = any(re.fullmatch(r"[\s(,:]*", t[end:x]) for x, y in beside)      # "the energy subtotal (aeration + pumping + mixing)"
            if same or not (_WORD_AMOUNT.search(t[lo:hi]) or _BOUND.search(rest)):
                continue
        if what & first and _PRIORITY.search(t[a:b]) and not amount and not _BOUND.search(t[a:b]):     # it was read as the priority
            continue
        # a limit that is still being asked about will be applied, so it counts here
        if not (cons or obj or amount or any(isinstance(x, tuple) for x in extra_spans)):     # a comparison or a lookup decides nothing, so only a limit in words is missed there
            continue
        bound = amount or bool(_BOUND.search(t[a:b])) or not what & goal and bool(_CHOOSE_BY.search(t[a:b])) and \
            not (what & shown and re.search(r"\b(?:which|what)\b", t[a:b], re.I))      # "... and which has the lowest OCI?": shown
        if what & shown and not what & goal and not bound:     # shown because the part asks to see it, or because a condition was missed?
            rest = "".join(" " if any(x <= i < y for x, y in [(start, end), *goal_at]) else t[i] for i in range(a, b))
            bound = any(w not in _TO_SEE and not find_numbers(w) and not _CHOOSE_BY.fullmatch(w) for w in _words(ID_TOKEN.sub(" ", rest))) or \
                bool(re.search(r"\bat\s+[A-Z]\d{2,3}\s+levels?\b", rest))
        if what & shown and not bound or any(x < b and a < y for x, y in used if t[x:y] in extra_spans):
            continue
        a += len(t[a:b]) - len(t[a:b].lstrip())
        b -= len(t[a:b]) - len(t[a:b].rstrip())
        # a limit on it was read elsewhere, and this mention adds no word that could be another condition: quoted, not asked about
        # (a number of its own that no limit took is one: "events at most 90, events shorter than 40")
        again = any(what & m for *_, m in limits_at) and not find_numbers(ID_TOKEN.sub(" ", t[a:b])) and all(
            w in _TO_SEE or w in ("meet", "meets", "limits") for w in _words(ID_TOKEN.sub(" x ", t[a:start] + " " + t[end:b])))
        out.append((a, b, bool(again or _STATES.search(t[a:b]) or _PRESENT.match(t[a:b])) and not bound))
    return list(dict.fromkeys(out))


def unused_parts(text: str, interp: dict, extra_spans=(), known=()) -> list[str]:
    """The parts of the question from which nothing was read, in order. An answer that runs quotes them, so no part is
    passed over in silence: background ("The effluent colour is clear. Which scenario ..."), or a condition that the checks
    above failed to recognise. A part where only a side topic was declined ("with your staff safe from noise", declined for
    "safe") is quoted whole. Instructions about the answer itself ("cite your source") are not quoted. `known`: words
    already accounted for elsewhere (the clause ledger)."""
    from .numbers import find_numbers
    t = text or ""
    rng = _read_ranges(t, interp, extra_spans)
    side = [(m.start(), m.end()) for sp in extra_spans if isinstance(sp, str) and len(sp.strip()) > 1 for m in re.finditer(re.escape(sp.strip()), t)]
    for k in known:
        i = t.find(k) if k else -1
        if i >= 0:
            rng.append((i, i + len(k)))
    out, pos = [], 0
    background = [(a, b) for a, b, said in unused_quantities(t, interp, extra_spans) if said and not any(k and k in t[a:b] for k in known)]
    unread = lambda a, b: any(m.group(0).lower() not in _PLAIN and not find_numbers(m.group(0))  # noqa: E731
                              and not any(x < m.end() + a and m.start() + a < y for x, y in rng)
                              for m in re.finditer(r"[A-Za-z][A-Za-z'-]+", t[a:b]))
    for m in list(_CLAUSE_SPLIT.finditer(t)) + [None]:
        end = m.start() if m else len(t)
        for lo, hi in _parts(t, pos, end) if t[pos:end].strip() else ():
            if any(lo <= a and b <= hi for a, b in background):
                out.append(t[lo:hi])
                continue
            if not unread(lo, hi):
                continue
            hits = [(x, y) for x, y in rng if x < hi and lo < y]
            if hits and not all(h in side for h in hits) or _aside(t[lo:hi]) or not hits and _PRESENT.match(t[lo:hi]):
                continue
            out.append(t[lo:hi])
        pos = m.end() if m else len(t)
    return list(dict.fromkeys(x for x in (" ".join(p.split()).strip(" ,;:.?!-") for p in out) if x))


_OTHER_PLACE = re.compile(r"\b(?:second|2nd|third|3rd|next)[- ](?:best|worst|lowest|highest|least|most|fewest|smallest|largest|cheapest|place)\b|"
                          rf"\brunners?[- ]up\b|\b(?:top|best|lowest|bottom)\s+(?:{_NUMW}(?<!one)|[2-9])\b|"
                          rf"\b(?:which|what|the)\s+(?:{_NUMW}(?<!one)|[2-9])\s+(?:scenarios|runs|options)\s+(?:have|has|with|use|are|give)\s+the\s+\w+est\b", re.I)
_EVERY_CONFIG = re.compile(r"\b(?:(?:in|at|under|across|for|with)\s+)?(?:all|every|each|both|any)\s+(?:of\s+the\s+)?(?:\w+\s+)?"
                           r"(?:configurations?|configs?|time-?\s?steps?|routings?)\b", re.I)


def unanswerable_scope(text: str) -> list[tuple[int, int, str]]:
    """(start, end, reason) of the parts that ask for a place in the ranking other than the first, or for a limit that holds
    in every configuration. One answer names the first place in one configuration, so these are not passed over."""
    from .interpret import instruction_spans, quoted_spans
    t = text or ""
    skip = list(instruction_spans(t)) + list(quoted_spans(t))
    out = [(m.start(), m.end(), "the answer names the first place and lists the full order; it does not pick another place.")
           for m in _OTHER_PLACE.finditer(t)]
    if re.search(r"\d", t):
        out += [(m.start(), m.end(), "limits are applied in one configuration; the answer reports whether each result changes in the others.")
                for m in _EVERY_CONFIG.finditer(t)]
    return [x for x in out if not any(a <= x[0] < b for a, b in skip)]


def unaccounted_clauses(text: str, interp: dict, extra_spans=()) -> list[str]:
    return [x for _, _, x in unaccounted_clause_spans(text, interp, extra_spans)]


def is_id_token(span: str) -> bool:
    return bool(ID_TOKEN.fullmatch((span or "").strip()))


def _in_instruction(u: dict, text: str) -> bool:
    from .interpret import instruction_spans
    span = u.get("source_span", "")
    i = (text or "").find(span) if span else -1
    return i >= 0 and any(a <= i and i + len(span) <= b for a, b in instruction_spans(text))


def _grounded(u: dict, text: str, reading_ok: bool) -> bool:
    """May this unsupported item decide the outcome? Items found in the question's own words always may: a fixed
    unsupported pattern, a statistic phrase, or the validator's own statistic rule. Items derived from the reader's
    limits or goals (a metric the data lacks, an empty reading) may when the reading itself passed its checks. A span a
    reader marked unsupported with no such evidence may not: it cannot decline a question or hide a scenario."""
    from .interpret import instruction_spans
    span = u.get("source_span", "")
    if span and span in text:
        i = text.find(span)
        if any(a <= i and i + len(span) <= b for a, b in instruction_spans(text)):
            return False  # inside instruction-like text: an injection neither changes the answer nor forces a decline
    src = u.get("_src")
    if src in ("statistic", "text_metric"):
        return True
    if src in ("reader_metric", "empty"):
        return reading_ok
    from .interpret import trusted_unsupported_spans
    if span and trusted_unsupported_spans(text, [span]):
        return True
    return any(m.phrase in span or span in m.phrase for m in find_mentions(text) if m.stat != "mean") if span else False


_LIMIT_IN_SPAN = re.compile(r"(?:at or (?:above|below)|above|below|under|over|less than|more than|at least|at most|"
                            r"no (?:more|less|higher|lower) than|exceed\w*|within|between|<=|>=|<|>|=)\s*-?\d", re.I)


def condition_like(u: dict, text: str) -> bool:
    """A flagged part that sets a limit ("hold the dissolved oxygen at or above 1.5 mg/L") or sits in a condition
    clause ("so long as the blowers can be serviced without a shutdown") is a condition on the main question, not a
    side question, whatever code a reader gave it: the answer would be computed without it, so nothing is computed.
    This is read from the question's own words, so it does not rest on trusting the reader's flag."""
    span = (u.get("source_span") or "").strip()
    if not span or span not in (text or "") or is_id_token(span):
        return False
    if _LIMIT_IN_SPAN.search(span):
        return True
    i = text.find(span)
    head = text[:i]
    cut = max((m.end() for m in re.finditer(r"[.;?!\n]", head)), default=0)
    lead = head[cut:].lower()
    return bool(re.search(r"\b(?:so long as|as long as|provided(?: that)?|on condition that|only if|unless|assuming|"
                          r"supposing|given that|subject to|while (?:keeping|holding|making sure)|"
                          r"(?:and|but) (?:also )?(?:hold|keep|make sure|ensure))\b[^.;?!]*$", lead))


def classify(unsupported: list[dict], text: str, reading_ok: bool = True, asked=()) -> dict:
    """Sort the unsupported items and the question's scenario tokens into the policy's conditions. `asked`: (start, end) of
    limits already put to the user; a compliance word that stands only there is not a condition of its own."""
    def in_asked(u):
        at = [m.start() for m in re.finditer(re.escape(u.get("source_span") or ""), text or "")]
        return u.get("code") == "COMPLIANCE" and all(any(a <= i < b for a, b in asked) for i in at)
    valid, invalid = scenario_tokens(text)
    compute = [u for u in unsupported if not is_id_token(u.get("source_span", "")) and (
        (u.get("code") in COMPUTE_CODES and _grounded(u, text, reading_ok))
        or (u.get("code") in SIDE_CODES and condition_like(u, text) and not _in_instruction(u, text)
            and not in_asked(u)))]
    side = [u for u in unsupported if u.get("code") in SIDE_CODES and _grounded(u, text, reading_ok)
            and u not in compute]
    return {"compute": compute, "side": side, "valid_ids": valid, "invalid_ids": invalid,
            "all_named_missing": bool(invalid) and not valid,
            "some_named_missing": bool(invalid) and bool(valid)}


def _q(s: str) -> str:
    s = " ".join((s or "").split())
    return (s[:80] + "...") if len(s) > 80 else s


def decline_reasons(unsupported, text: str) -> list[str]:
    """One plain reason per unsupported item, naming the user's own words."""
    ids = current_ids()
    out, seen, id_toks = [], set(), []
    stats = {m.phrase: m for m in find_mentions(text or "") if m.stat != "mean"}
    pairs = [((u.code, u.source_span) if hasattr(u, "code") else (u.get("code"), u.get("source_span", "")))
             for u in unsupported]
    for code, span in pairs:
        key = (code, span)
        if key in seen:
            continue
        seen.add(key)
        if code == "OUT_OF_DOMAIN" and span and any(c == code and s2 != span and span in s2 for c, s2 in pairs):
            continue  # already named inside a wider part of the question
        if span and (text or "").strip()[:200] == span:
            out.append("nothing in the question could be checked against the data")
        elif is_id_token(span):
            if span.strip() not in id_toks:
                id_toks.append(span.strip())
        elif span in stats:
            m = stats[span]
            first = disclosure(m, bool(m.metric()) and dataset_context.has_metric(m.metric())).split(". It was")[0]
            out.append(first[0].lower() + first[1:] + ", and it was not calculated or replaced by another statistic")
        elif code == "OUT_OF_DOMAIN":
            out.append(f'"{_q(span)}" is not in this data')
        elif code == "UNSIMULATED_SETTING":
            out.append(f'"{_q(span)}" asks about a setting that was not simulated, and no value is estimated between '
                       "or beyond the simulated scenarios")
        elif code == "OPTIMIZATION":
            out.append(f'"{_q(span)}" asks for a search beyond the tested scenarios, which is not done')
        elif code in SIDE_TEXT:
            out.append(f'"{_q(span)}" asks only about something that is not assessed '
                       f'({SIDE_TEXT[code].split(".")[0].lower()})')
        else:
            out.append(f'"{_q(span)}" cannot be answered from this data')
    if id_toks:
        names = " or ".join(f'"{t}"' for t in id_toks)
        out.insert(0, f"there {'is no scenario' if len(id_toks) == 1 else 'are no scenarios'} {names} in this data "
                      f"(it holds {ids.listed_and})")
    return out


def decline_sentence(unsupported, text: str) -> str:
    reasons = decline_reasons(unsupported, text)
    if not reasons:
        reasons = ["nothing in the question could be checked against the data"]
    tail = ""
    if reasons[0].startswith(("there is no scenario", "there are no scenarios")):
        tail = " Please ask again with the correct scenario ID."  # Dec 21: no safe candidate, so the user is asked for it
    return "Nothing was computed because " + "; ".join(reasons) + "." + tail


def side_lines(unsupported) -> list[str]:
    out = []
    for u in unsupported:
        code, span = (u.code, u.source_span) if hasattr(u, "code") else (u.get("code"), u.get("source_span", ""))
        if code in SIDE_TEXT:
            line = f'- "{_q(span)}": {SIDE_TEXT[code]}'
            if line not in out:
                out.append(line)
    return out


COMPONENT_PREFIXES = ("viol_days_", "viol_events_", "viol_pct_", "fw_mean_", "p95_")


def missing_metric_mentions(text: str) -> list[dict]:
    """Quantities the question names that the active data does not hold at all (uploads; the built-in runs hold every
    metric). A pollutant counts as held when the data has any metric of it."""
    if not dataset_context.is_upload():
        return []
    from .interpret import metric_phrase_spans
    from .statistics import COMPONENTS
    out, taken = [], []

    def add(a, b):
        if not any(x < b and a < y for x, y in taken):
            taken.append((a, b))
            out.append({"code": "OUT_OF_DOMAIN", "source_span": text[a:b], "_src": "text_metric"})

    for a, b, mid, fam in metric_phrase_spans(text):
        if fam == "ambiguous" or mid is None:
            continue
        if fam == "violation":
            tail = re.match(r"\s*(?:violations?|exceedances?)(?:\s+(days?|time|events?|periods?|share|percent\w*|%))?",
                            text[b:], re.I)
            if tail:
                kind = (tail.group(1) or "").lower()
                pre = (("viol_events_",) if kind.startswith(("event", "period")) else ("viol_pct_",)
                       if kind.startswith(("share", "percent", "%")) else ("viol_days_",) if kind.startswith(("day", "time"))
                       else ("viol_days_", "viol_events_", "viol_pct_"))
                if not any(dataset_context.has_metric(p + mid) for p in pre):
                    add(a, b + tail.end())
                continue
            held = any(dataset_context.has_metric(p + mid) for p in COMPONENT_PREFIXES)
        else:
            held = dataset_context.has_metric(mid)
        if not held:
            add(a, b)
    for rx, comp in COMPONENTS:  # pollutants the grammar's metric phrases do not cover (nitrate, TKN, ...)
        for m in re.finditer(rx, text, re.I):
            if not any(dataset_context.has_metric(p + comp) for p in COMPONENT_PREFIXES):
                add(m.start(), m.end())
    return out
