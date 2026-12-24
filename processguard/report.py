"""Deterministic report renderer (Markdown). Every result value comes from a claim's `rendered` field.

Sections between DYNAMIC_START and DYNAMIC_END contain only claim-rendered values, claim IDs,
scenario IDs and labels. Fixed metadata (configuration banner, limitations, provenance appendix)
lies outside those markers.
"""
from __future__ import annotations

import re

from . import dataset_context
from .analysis import AnalysisResult
from .catalog import Catalog
from .metrics import METRICS
from .scope import permitted
from .statistics import disclosure, find_mentions
from .completeness import SIDE_CODES, side_lines

DYNAMIC_START = "<!-- dynamic:start -->"
DYNAMIC_END = "<!-- dynamic:end -->"



_MARKUP = re.compile(r"<[^<>\n]*>?")


def _quote(span: str) -> str:
    """A declined part of the question, quoted in the report with any HTML-like markup replaced (adversarial case I25),
    so a client that renders the report as markdown never renders markup the user or an attacker typed."""
    return _MARKUP.sub("[markup removed]", span)

def _cell(c) -> str:
    return f"{c.rendered} [{c.claim_id}]"


CONFIG_ORIGIN_TEXT = {  # M4 review P1-A: never present the application default as the user's choice
    "default": "application default. The request did not specify a configuration, so the default was applied.",
    "request_text": "stated in the request.",
    "form": "selected in the structured builder.",
    "unrecorded": "not recorded for this request.",
}


UPLOAD_NOTICE = ("Uploaded simulation results, not checked by ProcessGuard: every value is used as the file gives it. "
                 "Simulation only, not plant data; not for operating a real plant.")


# Report formats, so an offline check (tools/verify_bundle.py) can re-render a stored report the way the code that made it
# did. "all-rankings": every ranking the engine computed was listed (code up to 9db056b, Dec 21). "requested-rankings":
# only the requested ranking is shown, ties read as ties, and the Pareto section says it is not a ranking (Phase 2A,
# Dec 21). A report in the newer format carries FORMAT_MARKER, an HTML comment that markdown does not display; a stored
# report without it is in the older format. "requested-scope" (Dec 21): as "requested-rankings", and a question that asked
# only for values gets no Pareto set and no differences between scenarios either (processguard/scope.py). Values, outcomes
# and claims are identical in every format.
LEGACY_FORMAT = "all-rankings"
RANKINGS_FORMAT = "requested-rankings"
REPORT_FORMAT = "requested-scope"
REPORT_FORMATS = (LEGACY_FORMAT, RANKINGS_FORMAT, REPORT_FORMAT)
FORMAT_MARKER = f"<!-- report-format: {REPORT_FORMAT} -->"


_HOW = {"stated": "set as", "restated": "could not be matched to the data as written; you restated it as",
        "or_choice": "you chose", "goal": "you set the goal to",
        "summary": "checked only against the modeled summary you chose, which does not establish permit compliance:", "scenarios": "you chose the scenarios",
        "changed_scenarios": "you changed the scenarios to", "changed_goal": "you changed the goal to",
        "changed_configuration": "you changed the configuration to"}


def _why_the_mean(req) -> str:
    """The user chose the mean for these limits, or the question named no other statistic, or some of each."""
    used = {c.metric for c in req.constraints if c.metric.startswith("fw_mean_")} | \
        ({req.objective.metric} if req.objective and req.objective.metric.startswith("fw_mean_") else set())
    chosen = {n.detail.split(" ")[0] for n in req.clauses if n.how == "summary"} & used
    if not chosen:
        return "the question named no other statistic."
    return "you chose it." if chosen == used else "you chose it or the question named no other statistic."


def _settled_line(n) -> str:
    return f'- "{_quote(n.text)}": ' + f"{_HOW.get(n.how, n.how)} `{n.detail}`" if n.text else \
        f"- {_HOW.get(n.how, n.how)[0].upper()}{_HOW.get(n.how, n.how)[1:]} `{n.detail}`"


def report_format_of(md: str) -> str:
    """The format a stored deterministic report was rendered in."""
    m = re.search(r"^<!-- report-format: ([\w-]+) -->$", md or "", re.M)
    return m.group(1) if m else LEGACY_FORMAT


def requested_rankings(req) -> frozenset[str]:
    """The metrics the request asked to rank: its objective, or none (Phase 2A follow-up, Dec 21).

    The engine ranks every metric it retrieves, and those ranking claims stay in the analysis, the stored claims and the
    evidence bundle. The report shows a ranking only for the metric the request asked to rank: a lookup's headline says
    nothing was ranked, and a report that went on to list a "lowest" scenario for every metric contradicted it."""
    return frozenset({req.objective.metric}) if req.objective is not None else frozenset()


def shown_claims(a: AnalysisResult, report_format: str = REPORT_FORMAT) -> list:
    """The claims the report shows, in claim order: every claim except a ranking on a metric the request did not ask to
    rank (the older format: every claim). Used for the provenance appendix."""
    if report_format == LEGACY_FORMAT:
        return list(a.claims)
    if report_format == REPORT_FORMAT:
        return [c for c in a.claims if permitted(c, a.request)]
    keep = requested_rankings(a.request)
    return [c for c in a.claims if c.type != "ranking" or c.metric_id in keep]


def render_report(cat: Catalog, a: AnalysisResult, report_format: str = REPORT_FORMAT) -> str:
    """The deterministic report. `report_format` LEGACY_FORMAT re-renders a report made by code up to 9db056b, for
    checking an evidence bundle made then (tools/verify_bundle.py); new reports are always REPORT_FORMAT."""
    if report_format not in REPORT_FORMATS:
        raise ValueError(f"unknown report format {report_format!r}")
    req, out = a.request, a.outcome
    L: list[str] = []
    if req.only_unsupported:  # Milestone 2: a decline begins with why nothing was computed
        L.append(out.headline)
        L.append("")
    L.append("# ProcessGuard decision report (deterministic)")
    L.append("")
    if req.excluded_clauses and not req.only_unsupported:   # first, before any result
        L += ["## Partial answer: parts of your question that were left out", "",
              "You chose to leave these parts out. They were not checked, and nothing below says whether they hold:", ""]
        L += [f'- "{_quote(n.text)}"' + ("" if n.how == "your decision" else f" ({n.how})") for n in req.excluded_clauses]
        L.append("")
    L.append("Research prototype. Simulation only. Screening of previously simulated operating scenarios; "
             "the simulator was not run for this request.")
    L.append("")
    if dataset_context.is_upload():  # Dec 19: a visitor's own results, used as given
        L.append(UPLOAD_NOTICE)
        L.append("")
        L.append(dataset_context.limits_text())
        L.append("")
    L.append(f"- Catalog manifest SHA-256: `{cat.manifest_sha256}`")
    L.append(f"- Source: `{cat.results_file['path']}` (SHA-256 `{cat.results_file['sha256']}`)")
    if not req.only_unsupported:
        cfg = cat.config(req.config_id)
        w = cat.evaluation_window
        L.append(f"- Configuration: `{cfg['id']}` (routing {cfg['routing']}, timestep {cfg['timestep_min']} min, "
                 f"role: {cfg['role']}). {cfg['convergence_note']}")
        L.append(f"- Configuration source: {CONFIG_ORIGIN_TEXT.get(req.config_origin, CONFIG_ORIGIN_TEXT['unrecorded'])}")
        if any(m.startswith("fw_mean_") for m in [c.metric for c in req.constraints] +
               ([req.objective.metric] if req.objective else [])):
            L.append("- Concentration statistic: limits and rankings on an effluent concentration use its flow-weighted "
                     "mean over the evaluation window, because "
                     + _why_the_mean(req))
        L.append(f"- Evaluation window: [{w['start_d']}, {w['end_d']:.5f}) d, span {w['span_d']:.4f} d")
        L.append("- Scenarios: " + "; ".join(
            f"{s} = {cat.scenario(s)['label']}" + (f" (KLa {cat.scenario(s)['kla']})" if "kla" in cat.scenario(s) else "")
            for s in req.scenario_ids))
        settled = [n for n in req.clauses if n.status == "settled"]
        if settled:
            L += ["", "## Parts of your question settled in the structured builder", ""]
            L += [_settled_line(n) for n in settled]
        unused = [n for n in req.clauses if n.status == "unused"]
        if unused:
            L += ["", "## Parts of your question that this answer does not use", "",
                  "These parts were read as background. No limit, ranking or lookup below uses them, and nothing below says "
                  "whether they hold. If one is a condition, ask again and state it as a limit on a quantity in this data:", ""]
            L += [f'- "{_quote(n.text)}"' for n in unused]
    L.append("")
    if report_format != LEGACY_FORMAT:
        L.append(f"<!-- report-format: {report_format} -->")
    L.append(DYNAMIC_START)
    L.append("## Outcome")
    L.append("")
    L.append(f"**{out.headline}**")
    L.append("")
    L.append(f"Outcome class: `{out.cls}`")

    c = out.comparison
    if c is not None:
        refs = c.get("claim_refs") or {}
        L += ["", "## Bounded comparison", ""]
        L.append(f"- Metric: {METRICS[c['metric']].label} (`{c['metric']}`), {c['better']} is better")
        L.append(f"- Scope: only the scenarios compared ({', '.join(c['scenarios'])}); not a global best, and no "
                 "constraint was evaluated")
        for s in c["scenarios"]:
            v = (c.get("rendered_values") or {}).get(s, "missing")
            cid = (refs.get("values") or {}).get(s)
            L.append(f"- {s}: {v}" + (f" [{cid}]" if cid else ""))
        if c.get("order") and c["status"] in ("WINNER", "TIE"):
            hi_first = getattr(req, "display_order", "") == "highest_first"
            order = list(reversed(c["order"])) if hi_first else c["order"]
            ref = f" [{refs['ranking']}]" if refs.get("ranking") else ""
            L.append(f"- Order, {'highest' if hi_first else 'lowest'} first (lower is better): {', '.join(order)}{ref}")
            if getattr(req, "display_order", "") in ("highest", "both", "highest_first"):
                L.append(f"- Highest: {c['highest']}; lowest: {c['order'][0]}")
        if c["status"] == "WINNER":
            L.append(f"- Result: **{c['winner']}** ranks first; difference to {c['runner_up']}: "
                     f"{c.get('rendered_difference')} [{refs.get('difference')}]"
                     + (f"; ranking [{refs['ranking']}]" if refs.get("ranking") else ""))
        elif c["status"] == "TIE":
            L.append(f"- Result: tied within the materiality threshold ({', '.join(c['tied'])}); no scenario is ranked ahead")
        elif c["status"] == "MISSING_VALUE":
            L.append(f"- Result: no ranking; value missing for {', '.join(c['missing'])}")
        else:
            L.append("- Result: no ranking; a comparison needs at least two scenarios")

    shown = ([c["metric"]] if c is not None else []) + list(req.extra_metrics)
    if "OCI" in shown and not req.only_unsupported:
        L += ["", "OCI is a dimensionless index, not money: OCI values and differences are never currency or savings."]
    if req.extra_metrics and a.claims and not req.only_unsupported:
        # Sprint Dec 21: every metric the question named, with its value for each scenario and the claim behind it
        mv = a.claims_of("metric_value")
        L += ["", "## Requested values", ""]
        for m in req.extra_metrics:
            for s in req.scenario_ids:
                x = next((v for v in mv if v.scenario_id == s and v.metric_id == m), None)
                if x is not None:
                    L.append(f"- {s}, {METRICS[m].label} (`{m}`): {_cell(x)}")

    if req.unsupported and not req.only_unsupported and all(u.code in SIDE_CODES for u in req.unsupported):
        # Milestone 2: the one permitted partial answer, a complete answer beside side questions
        L.append("")
        L.append("## What this answer does not cover")
        L.append("")
        L += side_lines(req.unsupported)
    elif req.unsupported:
        L.append("")
        L.append("## Not answerable from the tested scenarios")
        L.append("")
        for u in req.unsupported:
            L.append(f"- `{u.code}`: \"{_quote(u.source_span)}\"")
        # Milestone 1 (Dec 20): a statistic that is not answered is named, with what was and was not done
        stats = [m for m in find_mentions(req.text or "") if m.stat != "mean"
                 and any(u.source_span and (m.phrase in u.source_span or u.source_span in m.phrase) for u in req.unsupported)]
        if stats:
            L.append("")
            for m in stats:
                L.append("- " + disclosure(m, bool(m.metric()) and dataset_context.has_metric(m.metric())))
            if req.only_unsupported and any(m.is_limit for m in stats):
                L.append("- Nothing was screened: one of the limits in the question cannot be applied, and screening "
                         "without it would answer a looser question than the one asked.")
        L.append("")
        L.append("Only the precomputed configurations " + ", ".join(cat.scenarios) +
                 " can be compared. No value is produced for untested settings, and no interpolation is performed.")

    if a.claims:
        cr = a.claims_of("constraint_result")
        if cr:
            L += ["", "## Constraint screening", ""]
            hdr = ["Scenario"] + [req.constraints[i].text() for i in range(len(req.constraints))]
            L.append("| " + " | ".join(hdr) + " |")
            L.append("|" + "---|" * len(hdr))
            for s in req.scenario_ids:
                row = [s]
                for i in range(len(req.constraints)):
                    c = next(x for x in cr if x.scenario_id == s and x.constraint["index"] == i)
                    mark = (f"PASS vs {c.constraint['rendered_threshold']}" if c.constraint["pass"]
                            else f"FAIL vs {c.constraint['rendered_threshold']}, exceeds by "
                                 f"{c.constraint['rendered_exceedance']}")
                    stab = c.sensitivity["result_stability"].replace("_", " ").lower()
                    row.append(f"{_cell(c)} {mark}; {stab}")
                L.append("| " + " | ".join(row) + " |")
            fz = a.claims_of("feasibility")[0]
            L += ["", f"Feasible set: {fz.rendered} [{fz.claim_id}]; across tested configurations: "
                      f"{fz.sensitivity['result_stability'].replace('_', ' ').lower()}."]

        sens = a.claims_of("sensitivity")
        if sens:
            L += ["", "## Sensitivity warnings", ""]
            for c in sens:
                per = c.detail["per_config"]
                parts = []
                for k in [k for k in ("A", "B", "C", "D") if k in per]:  # Dec 19: an upload has A and B only
                    cfgk = cat.config_by_key(k)
                    parts.append(f"{cfgk['id']} {c.detail['rendered_per_config'][k]} "
                                 f"{'pass' if per[k]['pass'] else 'fail'}")
                L.append(f"- {c.scenario_id}, {c.metric_id}: {c.rendered} [{c.claim_id}] ({'; '.join(parts)}).")

        L += ["", "## Key metrics", ""]
        mv = a.claims_of("metric_value")
        hdr = ["Metric"] + list(req.scenario_ids)
        L.append("| " + " | ".join(hdr) + " |")
        L.append("|" + "---|" * len(hdr))
        for m in a.metrics:
            row = [METRICS[m].label]
            for s in req.scenario_ids:
                row.append(_cell(next(x for x in mv if x.scenario_id == s and x.metric_id == m)))
            L.append("| " + " | ".join(row) + " |")

        # Phase 2A follow-up (Dec 21): only the ranking the request asked for (its objective); none for a lookup or for
        # limits without a goal. Ties, materiality and the robustness label are shown as before.
        wanted = requested_rankings(req)
        ranks = [c for c in a.claims_of("ranking") if c.metric_id in wanted]
        if report_format == LEGACY_FORMAT:   # as rendered up to 9db056b: every ranking, under a heading even when there is none
            L += ["", "## Rankings among tested scenarios", ""]
            for c in a.claims_of("ranking"):
                tied = c.detail["tied_with_best"]
                tie = "" if c.detail["best_is_material"] else f" (tied within materiality: {', '.join(tied)})"
                L.append(f"- {METRICS[c.metric_id].label}: lowest {c.rendered}{tie} [{c.claim_id}]; "
                         f"robustness: {c.sensitivity['robustness']}")
        elif ranks:
            L += ["", "## Ranking among tested scenarios (requested metric)", ""]
            for c in ranks:
                tied = c.detail["tied_with_best"]
                scope = "; all requested scenarios, before any limit is applied" if req.constraints else ""
                if c.detail["best_is_material"]:
                    verdict = f"lowest {c.rendered}"
                else:   # a tie is reported as a tie; the numerically lowest scenario is named only as such
                    verdict = (f"tied for lowest within the materiality threshold ({', '.join(tied)}); no scenario is "
                               f"ranked ahead, and {c.rendered} is lowest by value only")
                L.append(f"- {METRICS[c.metric_id].label}: {verdict} [{c.claim_id}]; "
                         f"robustness: {c.sensitivity['robustness']}{scope}")

        pc = a.claims_of("pareto")
        if pc and (report_format != REPORT_FORMAT or permitted(pc[0], req)):
            p = pc[0]
            L += ["", "## Pareto set (EQI, OCI)", "", f"- Non-dominated: {p.rendered} [{p.claim_id}]"]
            if report_format != LEGACY_FORMAT:
                L.append("- Context, computed for every analysis of two or more scenarios: a scenario is non-dominated "
                         "when no other tested scenario is at least as low on both EQI and OCI and lower on one. This is "
                         "not a ranking.")
            for d in a.claims_of("difference"):
                if d.detail.get("purpose") == "bounded_comparison":
                    continue  # listed under "Bounded comparison"
                L.append(f"- {d.scenario_id} minus {d.detail['minus']}, {d.metric_id}: {d.rendered} [{d.claim_id}]")

        uc = a.claims_of("unconstrained_concern")
        if uc:
            L += ["", "## Unconstrained concerns (modeled threshold exceedance " +
                  ("that no limit was checked for)" if req.excluded_clauses else "you did not constrain)"), ""]
            for c in sorted(uc, key=lambda c: -c.value):
                L.append(f"- {c.scenario_id}: {METRICS[c.metric_id].label} {c.rendered} [{c.claim_id}]")

        if out.closest_under_priority:
            L += ["", f"Closest under your stated priority: {out.closest_under_priority}; it still violates a "
                      "selected constraint."]
    L.append(DYNAMIC_END)

    L += ["", "## Limitations", ""]
    for lim in cat.limitations:
        L.append(f"- {lim['id']}: {lim['text']}")

    if a.claims:
        L += ["", "## Provenance appendix", "",
              "| Claim | Type | Rendered | JSON paths | Runs | Run hash recorded |", "|---|---|---|---|---|---|"]
        for c in shown_claims(a, report_format):
            L.append(f"| {c.claim_id} | {c.type} | {c.rendered} | {', '.join(c.json_paths)} | "
                     f"{', '.join(c.run_ids)} | {', '.join(sorted(set(c.hash_recorded)))} |")
    L.append("")
    return "\n".join(L)
