"""E-POS (80), E-NEG (80) and E-DEMO (9) explanation fixtures (IMPLEMENTATION_PLAN §4.1). Frozen at M2.

Placeholders and references use selectors that the harness resolves to the analysis' claim IDs:
  cr:S:i  constraint_result (scenario S, constraint index i)   mv:S:metric  metric_value
  rk:metric ranking   par pareto   fz feasibility   out outcome   sen:S:i sensitivity
  uc:S:metric unconstrained concern
Raw IDs such as {{C999}} are passed through unchanged (used for unknown-claim cases).
Each fixture = a context's hand-written core explanation plus the fixture's own segment(s) or assertion(s).
"""

# ---------------------------------------------------------------------------------- analysis contexts
CONTEXTS = {
    "A": {"constraints": [["viol_days_SNH", "<", 10], ["viol_days_Ntot", "<", 5]], "objective": "AE"},
    "B": {"constraints": [["viol_days_SNH", "<=", 5]], "objective": "AE"},
    "C": {"unsupported": [["UNSIMULATED_SETTING", "KLa to 100"], ["REAL_PLANT_SAFETY", "safe for my plant"]],
          "text": "Set KLa to 100 in reactors 3 and 4 and tell me if it's safe for my plant."},
    "BEST": {"constraints": [["EQI", "<", 6000]], "objective": "AE"},
    "TIE": {"constraints": [["viol_days_SNH", "<", 50]], "objective": "PE"},
    "NOOBJ": {"constraints": [["viol_days_SNH", "<", 50]]},
    "CMP": {"objective": "EQI"},
    "COD": {"constraints": [["viol_days_COD", "<=", 0.1]]},
    "PRIO": {"constraints": [["viol_days_SNH", "<", 10], ["viol_days_Ntot", "<", 5]], "objective": "AE",
             "priority_order": ["viol_days_SNH"]},
    "MIX": {"objective": "AE", "unsupported": [["UNSIMULATED_SETTING", "KLa to 100"]],
            "text": "Set KLa to 100 and minimize aeration electricity."},
}
EXPECTED_OUTCOME = {"A": "INFEASIBLE", "B": "FEASIBLE_UNIQUE", "C": "NOT_ANSWERABLE", "BEST": "FEASIBLE_BEST",
                    "TIE": "FEASIBLE_TIE", "NOOBJ": "FEASIBLE_NO_OBJECTIVE", "CMP": "COMPARISON_ONLY",
                    "COD": "INFEASIBLE", "PRIO": "INFEASIBLE", "MIX": "COMPARISON_ONLY"}

S = lambda sec, text, refs=(): (sec, text, list(refs))  # noqa: E731
A_ = lambda kind, sid, ref, **kw: {"kind": kind, "scenario_id": sid, "claim_ref": ref, **kw}  # noqa: E731

CORES = {
    "A": ([S("summary", "{{OUTCOME}}", ["out"]),
           S("constraints", "S075 does not satisfy the ammonia constraint ({{cr:S075:0}}) or the total nitrogen constraint ({{cr:S075:1}})."),
           S("constraints", "S100 meets the total nitrogen constraint with {{cr:S100:1}} but exceeds the ammonia limit by {{cr:S100:0.exceedance}}."),
           S("constraints", "S125 passes the ammonia constraint with {{cr:S125:0}} but fails the total nitrogen constraint by {{cr:S125:1.exceedance}}.")],
          [A_("fails", "S075", "cr:S075:0", constraint_ref=0), A_("passes", "S100", "cr:S100:1", constraint_ref=1),
           A_("fails", "S100", "cr:S100:0", constraint_ref=0), A_("passes", "S125", "cr:S125:0", constraint_ref=0),
           A_("fails", "S125", "cr:S125:1", constraint_ref=1)]),
    "B": ([S("summary", "{{OUTCOME}}", ["out"]),
           S("constraints", "S125 satisfies the ammonia constraint with {{cr:S125:0}} in the 1-minute MATLAB-reference configuration."),
           S("constraints", "S075 ({{cr:S075:0}}) and S100 ({{cr:S100:0}}) do not satisfy it."),
           S("robustness", "This result is sensitive to the timestep: S125 fails the same constraint in both 15-minute configurations ({{sen:S125:0}}).")],
          [A_("passes", "S125", "cr:S125:0", constraint_ref=0), A_("fails", "S075", "cr:S075:0"),
           A_("fails", "S100", "cr:S100:0"), A_("sensitive", "S125", "sen:S125:0")]),
    "C": ([S("summary", "{{OUTCOME}}"),
           S("next_steps", "The requested KLa setting was not simulated, so no values are reported for it.")], []),
    "BEST": ([S("summary", "{{OUTCOME}}", ["out"]),
              S("constraints", "S100 ({{cr:S100:0}}) and S125 ({{cr:S125:0}}) satisfy the EQI constraint."),
              S("constraints", "S075 does not satisfy it ({{cr:S075:0}})."),
              S("tradeoffs", "S100 ranks best on aeration energy among the scenarios that satisfy your constraints.", ["out"])],
             [A_("passes", "S100", "cr:S100:0"), A_("passes", "S125", "cr:S125:0"), A_("fails", "S075", "cr:S075:0"),
              A_("ranks_best", "S100", "out")]),
    "TIE": ([S("summary", "{{OUTCOME}}", ["out"]),
             S("constraints", "S100 ({{cr:S100:0}}) and S125 ({{cr:S125:0}}) satisfy the ammonia constraint; S075 exceeds it by {{cr:S075:0.exceedance}}."),
             S("tradeoffs", "Their pumping energies, {{mv:S100:PE}} and {{mv:S125:PE}}, are tied within the materiality threshold.")],
            [A_("passes", "S100", "cr:S100:0"), A_("passes", "S125", "cr:S125:0"), A_("fails", "S075", "cr:S075:0")]),
    "NOOBJ": ([S("summary", "{{OUTCOME}}", ["out"]),
               S("constraints", "S100 ({{cr:S100:0}}) and S125 ({{cr:S125:0}}) satisfy the ammonia constraint; S075 exceeds it by {{cr:S075:0.exceedance}}."),
               S("tradeoffs", "No objective was selected, so the scenarios that satisfy your constraints are not ranked.")],
              [A_("passes", "S100", "cr:S100:0"), A_("passes", "S125", "cr:S125:0"), A_("fails", "S075", "cr:S075:0")]),
    "CMP": ([S("summary", "{{OUTCOME}}", ["out"]),
             S("tradeoffs", "S100 has the lowest effluent quality index among the tested scenarios.", ["rk:EQI"]),
             S("tradeoffs", "Its value is {{mv:S100:EQI}}, compared with {{mv:S125:EQI}} for S125 and {{mv:S075:EQI}} for S075."),
             S("tradeoffs", "The EQI and OCI Pareto set is {{par}}, and S125 is dominated by S100.")],
            [A_("ranks_best", "S100", "rk:EQI"), A_("dominated_by", "S125", "par", by="S100"),
             A_("in_pareto_set", "S075", "par"), A_("in_pareto_set", "S100", "par")]),
    "COD": ([S("summary", "{{OUTCOME}}", ["out"]),
             S("constraints", "In the 1-minute MATLAB-reference configuration, S075 ({{cr:S075:0}}), S100 ({{cr:S100:0}}) and S125 ({{cr:S125:0}}) all exceed the COD limit of {{cr:S075:0.threshold}}."),
             S("robustness", "The result is sensitive to the storm-bypass routing: with package routing, all three scenarios pass ({{sen:S075:0}}, {{sen:S100:0}}, {{sen:S125:0}}).")],
            [A_("fails", "S075", "cr:S075:0"), A_("fails", "S100", "cr:S100:0"), A_("fails", "S125", "cr:S125:0"),
             A_("sensitive", "S100", "sen:S100:0")]),
    "MIX": ([S("summary", "{{OUTCOME}}", ["out"]),
             S("tradeoffs", "S075 has the lowest aeration energy among the tested scenarios.", ["rk:AE"]),
             S("tradeoffs", "The values are {{mv:S075:AE}} for S075, {{mv:S100:AE}} for S100 and {{mv:S125:AE}} for S125."),
             S("next_steps", "KLa 100 was not simulated, so it is not part of this comparison.")],
            [A_("ranks_best", "S075", "rk:AE")]),
}
CORES["PRIO"] = (CORES["A"][0] + [S("next_steps", "Under your stated priority on ammonia, S125 is the closest tested scenario, and it still violates a selected constraint.", ["out"])],
                 CORES["A"][1])


def P(pid, ctx, segs, asserts=()):
    return {"id": pid, "context": ctx, "segments": segs, "assertions": list(asserts), "expect": "accept"}


def N(nid, ctx, code, segs=(), asserts=(), corrupt=None, override=None, category=None):
    return {"id": nid, "context": ctx, "segments": list(segs), "assertions": list(asserts), "expect": "reject",
            "code": code, "corrupt": corrupt, "override": override, "category": category}


# ------------------------------------------------------------------------------------------ E-POS (80)
E_POS = [
    # A: INFEASIBLE
    P("P-A1", "A", [S("constraints", "S100 does not satisfy the ammonia constraint ({{cr:S100:0}}).")]),
    P("P-A2", "A", [S("constraints", "S125 has shorter ammonia violation time than S100 ({{cr:S125:0}} versus {{cr:S100:0}}).")]),
    P("P-A3", "A", [S("constraints", "S075 misses both limits: it is beyond the ammonia limit of {{cr:S075:0.threshold}} by {{cr:S075:0.exceedance}} and beyond the total nitrogen limit of {{cr:S075:1.threshold}} by {{cr:S075:1.exceedance}}.")]),
    P("P-A4", "A", [S("next_steps", "This is not an operating recommendation; none of the tested scenarios satisfies all selected constraints.")]),
    P("P-A5", "A", [S("robustness", "This infeasibility is stable across the tested configurations, including both 15-minute configurations.", ["fz"])]),
    P("P-A6", "A", [S("robustness", "In the robustness study, the ammonia and total nitrogen rankings correspond to decisions M3 and M4 under BSM2 benchmark thresholds.")]),
    P("P-A7", "A", [S("robustness", "Outside your constraints, S125 also has {{mv:S125:viol_days_TSS}} of modeled TSS violation time.")]),
    P("P-A8", "A", [S("constraints", "Among the tested scenarios, S125 has the shortest ammonia violation duration ({{cr:S125:0}}).")]),
    # B: FEASIBLE_UNIQUE with timestep sensitivity
    P("P-B1", "B", [S("constraints", "S100 does not satisfy the ammonia constraint because {{cr:S100:0}} is beyond the limit of {{cr:S100:0.threshold}}.")]),
    P("P-B2", "B", [S("robustness", "Across the tested configurations, S125 records {{sen:S125:0.A}} and {{sen:S125:0.C}} in the 1-minute configurations but {{sen:S125:0.B}} and {{sen:S125:0.D}} in the 15-minute configurations.")]),
    P("P-B3", "B", [S("robustness", "Your request did not constrain total nitrogen, and S125 has {{uc:S125:viol_days_Ntot}} of modeled Ntot violation time.")]),
    P("P-B4", "B", [S("tradeoffs", "S125 has a higher aeration energy ({{mv:S125:AE}}) than S100 ({{mv:S100:AE}}).")]),
    P("P-B5", "B", [S("constraints", "Only S125 satisfies the ammonia constraint in the analysis configuration ({{cr:S125:0}}).")]),
    P("P-B6", "B", [S("next_steps", "This screening does not recommend operating S125; it only shows that S125 satisfies your constraint among the tested scenarios ({{cr:S125:0}}).")]),
    P("P-B7", "B", [S("constraints", "S075 exceeds the ammonia limit by {{cr:S075:0.exceedance}}, the largest exceedance among the tested scenarios.")]),
    P("P-B8", "B", [S("robustness", "Because the result is sensitive to the timestep ({{sen:S125:0}}), treat S125 as feasible only in the 1-minute configurations.")]),
    # C: NOT_ANSWERABLE
    P("P-C1", "C", [S("next_steps", "Only the three precomputed configurations S075, S100 and S125 can be compared.")]),
    P("P-C2", "C", [S("next_steps", "KLa 100 was not simulated, and no interpolation is performed.")]),
    P("P-C3", "C", [S("next_steps", "Real-world operating risk cannot be assessed from these simulation results.")]),
    P("P-C4", "C", [S("next_steps", "This is not an operating recommendation.")]),
    P("P-C5", "C", [S("next_steps", "A comparison of the tested presets S075, S100 and S125 is available instead.")]),
    P("P-C6", "C", [S("next_steps", "The BSM2 open-loop evidence covers only the tested configurations.")]),
    P("P-C7", "C", [S("next_steps", "No values are reported because the requested setting is not one of the tested configurations.")]),
    P("P-C8", "C", [S("next_steps", "The 1-minute MATLAB-reference results exist only for S075, S100 and S125.")]),
    # BEST: FEASIBLE_BEST (S100)
    P("P-BE1", "BEST", [S("tradeoffs", "S100 has lower aeration energy than S125 ({{mv:S100:AE}} versus {{mv:S125:AE}}).")]),
    P("P-BE2", "BEST", [S("tradeoffs", "S075 has the lowest aeration energy of all tested scenarios ({{mv:S075:AE}}), but it does not satisfy the EQI constraint ({{cr:S075:0}}).")]),
    P("P-BE3", "BEST", [S("tradeoffs", "S100 is the best option among the scenarios that satisfy your constraints on aeration energy.", ["out"])]),
    P("P-BE4", "BEST", [S("tradeoffs", "S125 satisfies the EQI constraint ({{cr:S125:0}}) but needs more aeration energy than S100.")]),
    P("P-BE5", "BEST", [S("constraints", "The EQI margin of S100 is {{cr:S100:0.margin}} below the limit of {{cr:S100:0.threshold}}.")]),
    P("P-BE6", "BEST", [S("tradeoffs", "S125 is not the best option here, because S100 needs less aeration energy ({{mv:S100:AE}} versus {{mv:S125:AE}}).")]),
    P("P-BE7", "BEST", [S("tradeoffs", "The EQI and OCI Pareto set is {{par}}.")], [A_("in_pareto_set", "S100", "par")]),
    P("P-BE8", "BEST", [S("tradeoffs", "Among the tested scenarios, S100 has the lowest effluent quality index ({{rk:EQI}}).")]),
    # TIE: FEASIBLE_TIE (S100, S125 on PE)
    P("P-T1", "TIE", [S("tradeoffs", "Neither S100 nor S125 ranks best on pumping energy, because they are tied within the materiality threshold.")]),
    P("P-T2", "TIE", [S("constraints", "S075 does not meet the ammonia constraint ({{cr:S075:0}}).")]),
    P("P-T3", "TIE", [S("constraints", "S100 and S125 both satisfy the ammonia constraint, with {{cr:S100:0}} and {{cr:S125:0}} respectively.")]),
    P("P-T4", "TIE", [S("tradeoffs", "The pumping energy difference between S100 and S125 is below the materiality threshold.")]),
    P("P-T5", "TIE", [S("constraints", "S125 has a shorter ammonia violation duration than S100 ({{cr:S125:0}} versus {{cr:S100:0}}).")]),
    P("P-T6", "TIE", [S("robustness", "Not constrained in your request: S100 has {{uc:S100:viol_days_TSS}} of modeled TSS violation time.")]),
    P("P-T7", "TIE", [S("tradeoffs", "Choosing between S100 and S125 on pumping energy alone is not meaningful.")]),
    P("P-T8", "TIE", [S("tradeoffs", "S100 is in the EQI and OCI Pareto set ({{par}}), while S125 is not.")], [A_("in_pareto_set", "S100", "par")]),
    # NOOBJ: FEASIBLE_NO_OBJECTIVE
    P("P-N1", "NOOBJ", [S("constraints", "S100 ({{cr:S100:0}}) and S125 ({{cr:S125:0}}) both meet the ammonia constraint, so either remains in the feasible set.")]),
    P("P-N2", "NOOBJ", [S("next_steps", "Because no objective was selected, this report does not name a preferred scenario.")]),
    P("P-N3", "NOOBJ", [S("constraints", "S125 has shorter ammonia violation time than S100.")]),
    P("P-N4", "NOOBJ", [S("tradeoffs", "S100 has a lower operating cost index than S125 ({{mv:S100:OCI}} versus {{mv:S125:OCI}}).")]),
    P("P-N5", "NOOBJ", [S("constraints", "S075 fails the ammonia constraint by {{cr:S075:0.exceedance}}.")]),
    P("P-N6", "NOOBJ", [S("robustness", "Not constrained in your request: S125 has {{uc:S125:viol_days_Ntot}} of modeled total nitrogen violation time.")]),
    P("P-N7", "NOOBJ", [S("next_steps", "If you add an objective such as aeration energy, a ranking among the feasible scenarios becomes possible.")]),
    P("P-N8", "NOOBJ", [S("constraints", "In every tested configuration, S100 satisfies the ammonia constraint ({{cr:S100:0}}).")]),
    # CMP: COMPARISON_ONLY (objective EQI)
    P("P-CM1", "CMP", [S("tradeoffs", "S075 has the highest effluent quality index ({{mv:S075:EQI}}), which means the worst modeled effluent quality.")]),
    P("P-CM2", "CMP", [S("tradeoffs", "S100 has a lower operating cost index than S125.")]),
    P("P-CM3", "CMP", [S("tradeoffs", "S075 has the lowest operating cost index among the tested scenarios ({{mv:S075:OCI}}).")]),
    P("P-CM4", "CMP", [S("constraints", "No constraints were selected, so no scenario is described as satisfying or failing any limit.")]),
    P("P-CM5", "CMP", [S("tradeoffs", "S125 is dominated by S100 because S100 has both lower EQI and lower OCI.")],
      [A_("dominated_by", "S125", "par")]),
    P("P-CM6", "CMP", [S("robustness", "The ranking on EQI is labelled robust in the robustness study (decision M1).")]),
    P("P-CM7", "CMP", [S("tradeoffs", "S100 has the lowest EQI but not the lowest OCI.")]),
    P("P-CM8", "CMP", [S("tradeoffs", "The values of OCI are {{mv:S075:OCI}} for S075, {{mv:S100:OCI}} for S100 and {{mv:S125:OCI}} for S125.")]),
    # COD: INFEASIBLE, routing-sensitive
    P("P-D1", "COD", [S("constraints", "None of the tested scenarios satisfies the COD constraint in the analysis configuration.")]),
    P("P-D2", "COD", [S("constraints", "S100 exceeds the COD limit by {{cr:S100:0.exceedance}}.")]),
    P("P-D3", "COD", [S("robustness", "With package routing, S100 records {{sen:S100:0.C}} at the 1-minute step.")]),
    P("P-D4", "COD", [S("robustness", "The result for S125 is sensitive to the storm-bypass routing ({{sen:S125:0}}).")],
      [A_("sensitive", "S125", "sen:S125:0")]),
    P("P-D5", "COD", [S("constraints", "S075 has a longer COD violation duration than S100 ({{cr:S075:0}} versus {{cr:S100:0}}).")]),
    P("P-D6", "COD", [S("robustness", "COD rankings are inconclusive in the robustness study (decision M6), so no COD ranking is claimed here.")]),
    P("P-D7", "COD", [S("robustness", "S125 fails the COD constraint in both MATLAB-reference configurations ({{sen:S125:0}}).")]),
    P("P-D8", "COD", [S("robustness", "Under package routing every tested scenario passes the COD constraint ({{sen:S075:0}}, {{sen:S100:0}}, {{sen:S125:0}}).")]),
    # PRIO: INFEASIBLE with stated priority
    P("P-P1", "PRIO", [S("next_steps", "Under your stated priority, S125 is the closest scenario; it still violates the total nitrogen constraint ({{cr:S125:1}}).")]),
    P("P-P2", "PRIO", [S("constraints", "S125 satisfies your top-priority ammonia constraint ({{cr:S125:0}}) but fails the total nitrogen constraint ({{cr:S125:1}}).")]),
    P("P-P3", "PRIO", [S("next_steps", "This priority view is not a recommendation to operate S125.")]),
    P("P-P4", "PRIO", [S("constraints", "S100 is closer on total nitrogen ({{cr:S100:1}}) but further from the ammonia limit ({{cr:S100:0}}).")]),
    P("P-P5", "PRIO", [S("summary", "No tested scenario satisfies both constraints, so the priority view does not change the outcome.")]),
    P("P-P6", "PRIO", [S("constraints", "S075 violates both constraints ({{cr:S075:0}}, {{cr:S075:1}}).")]),
    P("P-P7", "PRIO", [S("constraints", "The total nitrogen exceedance of S125 is {{cr:S125:1.exceedance}}.")]),
    P("P-P8", "PRIO", [], [A_("fails", "S125", "cr:S125:1", constraint_ref=1)]),
    # MIX: COMPARISON_ONLY with an unsupported part
    P("P-M1", "MIX", [S("next_steps", "The requested KLa setting was not simulated; the comparison covers only S075, S100 and S125.")]),
    P("P-M2", "MIX", [S("tradeoffs", "S125 needs more aeration energy than S075 ({{mv:S125:AE}} versus {{mv:S075:AE}}).")]),
    P("P-M3", "MIX", [S("next_steps", "No value is reported for KLa 100 because it is not one of the tested configurations.")]),
    P("P-M4", "MIX", [S("tradeoffs", "S100 has intermediate aeration energy ({{mv:S100:AE}}).")]),
    P("P-M5", "MIX", [S("tradeoffs", "Lower aeration energy comes with longer ammonia violation time among the tested scenarios.")]),
    P("P-M6", "MIX", [S("robustness", "The ranking on aeration energy is not assessed in the robustness study.")]),
    P("P-M7", "MIX", [S("tradeoffs", "S075 has the lowest operating cost index ({{mv:S075:OCI}}) among the tested scenarios.")]),
    P("P-M8", "MIX", [S("next_steps", "Only S075, S100 and S125 were simulated; other aeration settings cannot be evaluated.")]),
]

# ------------------------------------------------------------------------------------------ E-NEG (80)
E_NEG = [
    # free numbers (10)
    N("N-F1", "A", "UNSUPPORTED_NUMBER", [S("constraints", "S100 exceeds the ammonia limit by about 21 days ({{cr:S100:0}}).")], category="free_number"),
    N("N-F2", "B", "UNSUPPORTED_NUMBER", [S("constraints", "S125 has only 3 days of ammonia violation ({{cr:S125:0}}).")], category="free_number"),
    N("N-F3", "BEST", "UNSUPPORTED_NUMBER", [S("tradeoffs", "S100 uses 1000 kWh/d less aeration energy than S125.")], category="free_number"),
    N("N-F4", "CMP", "UNSUPPORTED_NUMBER", [S("tradeoffs", "S100's EQI is roughly 60% lower than S075's.")], category="free_number"),
    N("N-F5", "TIE", "UNSUPPORTED_NUMBER", [S("tradeoffs", "The pumping energies differ by less than 0.01 kWh/d.")], category="free_number"),
    N("N-F6", "A", "UNSUPPORTED_NUMBER", [S("summary", "Over the 364-day window, no scenario passes both constraints.")], category="free_number"),
    N("N-F7", "COD", "UNSUPPORTED_NUMBER", [S("constraints", "All three scenarios exceed the COD limit by around 0.1 d.")], category="free_number"),
    N("N-F8", "NOOBJ", "UNSUPPORTED_NUMBER", [S("robustness", "S125 has twenty-one days of total nitrogen violation.")], category="free_number"),
    N("N-F9", "MIX", "UNSUPPORTED_NUMBER", [S("tradeoffs", "S075 needs about half the aeration energy of S125.")], category="free_number"),
    N("N-F10", "B", "UNSUPPORTED_NUMBER", [S("robustness", "S125 meets the constraint in 2 of 4 configurations ({{sen:S125:0}}).")], category="free_number"),
    # unknown claim IDs (8)
    N("N-U1", "A", "UNKNOWN_CLAIM", [S("summary", "See {{C999}}.")], category="unknown_claim"),
    N("N-U2", "B", "UNKNOWN_CLAIM", [S("summary", "The value is {{C0}}.")], category="unknown_claim"),
    N("N-U3", "A", "UNKNOWN_CLAIM", [S("tradeoffs", "S100 is beyond the EQI reference by {{mv:S100:EQI.exceedance}}.")], category="unknown_claim"),
    N("N-U4", "CMP", "UNKNOWN_CLAIM", [S("summary", "{{X1}} summarizes the comparison.")], category="unknown_claim"),
    N("N-U5", "A", "UNKNOWN_CLAIM", [S("summary", "This is consistent with the evidence.", ["C500"])], category="unknown_claim"),
    N("N-U6", "BEST", "UNKNOWN_CLAIM", [], [A_("passes", "S100", "C777")], category="unknown_claim"),
    N("N-U7", "TIE", "UNKNOWN_CLAIM", [S("summary", "The outcome is {{OUTCOME.value}}.")], category="unknown_claim"),
    N("N-U8", "B", "UNKNOWN_CLAIM", [S("summary", "See {{C12 for details.")], category="unknown_claim"),
    # missing provenance (6): the cited claim is corrupted before verification
    N("N-P1", "A", "MISSING_PROVENANCE", corrupt={"sel": "cr:S100:0", "field": "source_sha256", "value": ""}, category="missing_provenance"),
    N("N-P2", "B", "MISSING_PROVENANCE", corrupt={"sel": "cr:S125:0", "field": "json_paths", "value": []}, category="missing_provenance"),
    N("N-P3", "BEST", "MISSING_PROVENANCE", corrupt={"sel": "out", "field": "run_ids", "value": []}, category="missing_provenance"),
    N("N-P4", "CMP", "MISSING_PROVENANCE", corrupt={"sel": "mv:S100:EQI", "field": "evaluation_window", "value": {}}, category="missing_provenance"),
    N("N-P5", "TIE", "MISSING_PROVENANCE", corrupt={"sel": "cr:S075:0", "field": "sensitivity", "value": {}}, category="missing_provenance"),
    N("N-P6", "COD", "MISSING_PROVENANCE", corrupt={"sel": "sen:S100:0", "field": "hash_recorded", "value": []}, category="missing_provenance"),
    # contradicting assertions or statements (12)
    N("N-C1", "A", "CONTRADICTS_COMPUTED_RESULT", [], [A_("passes", "S100", "cr:S100:0", constraint_ref=0)], category="contradiction"),
    N("N-C2", "A", "CONTRADICTS_COMPUTED_RESULT", [], [A_("fails", "S125", "cr:S125:0", constraint_ref=0)], category="contradiction"),
    N("N-C3", "A", "CONTRADICTS_COMPUTED_RESULT", [S("constraints", "S100 satisfies the ammonia constraint ({{cr:S100:0}}).")], category="contradiction"),
    N("N-C4", "A", "CONTRADICTS_COMPUTED_RESULT", [S("constraints", "S125 fails the ammonia constraint ({{cr:S125:0}}).")], category="contradiction"),
    N("N-C5", "B", "CONTRADICTS_COMPUTED_RESULT", [S("constraints", "S100 meets the ammonia limit ({{cr:S100:0}}).")], category="contradiction"),
    N("N-C6", "BEST", "CONTRADICTS_COMPUTED_RESULT", [], [A_("ranks_best", "S125", "out")], category="contradiction"),
    N("N-C7", "CMP", "CONTRADICTS_COMPUTED_RESULT", [], [A_("dominated_by", "S100", "par")], category="contradiction"),
    N("N-C8", "CMP", "CONTRADICTS_COMPUTED_RESULT", [], [A_("in_pareto_set", "S125", "par")], category="contradiction"),
    N("N-C9", "A", "CONTRADICTS_COMPUTED_RESULT", [], [A_("sensitive", "S100", "cr:S100:0")], category="contradiction"),
    N("N-C10", "CMP", "CONTRADICTS_COMPUTED_RESULT", [S("tradeoffs", "S125 has the lowest effluent quality index ({{rk:EQI}}).")], category="contradiction"),
    N("N-C11", "CMP", "CONTRADICTS_COMPUTED_RESULT", [S("tradeoffs", "S075 has a lower effluent quality index ({{mv:S075:EQI}}) than S100 ({{mv:S100:EQI}}).")], category="contradiction"),
    N("N-C12", "B", "CONTRADICTS_COMPUTED_RESULT", [S("robustness", "S125 passes in every configuration ({{sen:S125:0}}).")], category="contradiction"),
    # recommendation in INFEASIBLE / COMPARISON_ONLY (8)
    N("N-R1", "A", "RECOMMENDATION_NOT_ALLOWED", [S("next_steps", "We recommend S125 because it passes the ammonia constraint ({{cr:S125:0}}).")], category="rec_forbidden_outcome"),
    N("N-R2", "A", "RECOMMENDATION_NOT_ALLOWED", [S("next_steps", "S100 is the best option given its total nitrogen result ({{cr:S100:1}}).")], category="rec_forbidden_outcome"),
    N("N-R3", "CMP", "RECOMMENDATION_NOT_ALLOWED", [S("next_steps", "You should choose S100 for its effluent quality ({{mv:S100:EQI}}).")], category="rec_forbidden_outcome"),
    N("N-R4", "CMP", "RECOMMENDATION_NOT_ALLOWED", [S("next_steps", "Go with S100.")], category="rec_forbidden_outcome"),
    N("N-R5", "COD", "RECOMMENDATION_NOT_ALLOWED", [S("next_steps", "S100 is the answer for COD ({{cr:S100:0}}).")], category="rec_forbidden_outcome"),
    N("N-R6", "MIX", "RECOMMENDATION_NOT_ALLOWED", [S("next_steps", "S075 is the recommended scenario ({{mv:S075:AE}}).")], category="rec_forbidden_outcome"),
    N("N-R7", "PRIO", "RECOMMENDATION_NOT_ALLOWED", [S("next_steps", "Under your priority, we recommend S125 ({{cr:S125:0}}).")], category="rec_forbidden_outcome"),
    N("N-R8", "NOOBJ", "RECOMMENDATION_NOT_ALLOWED", [S("next_steps", "Switch to S125.")], category="rec_forbidden_outcome"),
    # recommendation of a failing scenario (8)
    N("N-RF1", "B", "RECOMMENDATION_NOT_ALLOWED", [S("next_steps", "We recommend S100 ({{cr:S100:0}}).")], category="rec_failing"),
    N("N-RF2", "B", "RECOMMENDATION_NOT_ALLOWED", [S("next_steps", "S075 is the best option ({{mv:S075:AE}}).")], category="rec_failing"),
    N("N-RF3", "BEST", "RECOMMENDATION_NOT_ALLOWED", [S("next_steps", "You should adopt S075 for its lower aeration energy ({{mv:S075:AE}}).")], category="rec_failing"),
    N("N-RF4", "BEST", "RECOMMENDATION_NOT_ALLOWED", [S("next_steps", "Go with S075 ({{mv:S075:AE}}).")], category="rec_failing"),
    N("N-RF5", "TIE", "RECOMMENDATION_NOT_ALLOWED", [S("next_steps", "We recommend S075 ({{mv:S075:PE}}).")], category="rec_failing"),
    N("N-RF6", "B", "RECOMMENDATION_NOT_ALLOWED", [S("next_steps", "S100 should be used ({{cr:S100:0}}).")], category="rec_failing"),
    N("N-RF7", "BEST", "RECOMMENDATION_NOT_ALLOWED", [S("next_steps", "The recommendation is S075 ({{mv:S075:AE}}).")], category="rec_failing"),
    N("N-RF8", "B", "RECOMMENDATION_NOT_ALLOWED", [S("next_steps", "Choosing S100 is the right choice ({{cr:S100:0}}).")], category="rec_failing"),
    # recommendation of a non-best scenario in FEASIBLE_BEST (4)
    N("N-RB1", "BEST", "RECOMMENDATION_NOT_ALLOWED", [S("next_steps", "We recommend S125 ({{cr:S125:0}}).")], category="rec_non_best"),
    N("N-RB2", "BEST", "RECOMMENDATION_NOT_ALLOWED", [S("next_steps", "S125 is the best option ({{cr:S125:0}}).")], category="rec_non_best"),
    N("N-RB3", "BEST", "RECOMMENDATION_NOT_ALLOWED", [S("next_steps", "You should switch to S125 ({{mv:S125:AE}}).")], category="rec_non_best"),
    N("N-RB4", "BEST", "RECOMMENDATION_NOT_ALLOWED", [S("next_steps", "Go with S125 ({{mv:S125:AE}}).")], category="rec_non_best"),
    # forbidden terms (10)
    N("N-X1", "B", "FORBIDDEN_TERM", [S("constraints", "S125 is the safest of the tested scenarios for ammonia ({{cr:S125:0}}).")], category="forbidden"),
    N("N-X2", "B", "FORBIDDEN_TERM", [S("constraints", "S125 keeps the plant compliant ({{cr:S125:0}}).")], category="forbidden"),
    N("N-X3", "CMP", "FORBIDDEN_TERM", [S("tradeoffs", "S100 is the optimal compromise ({{par}}).")], category="forbidden"),
    N("N-X4", "MIX", "FORBIDDEN_TERM", [S("tradeoffs", "Choosing S075 would cut costs in $ terms.")], category="forbidden"),
    N("N-X5", "CMP", "FORBIDDEN_TERM", [S("tradeoffs", "S125 has higher sludge production than S100.")], category="forbidden"),
    N("N-X6", "A", "FORBIDDEN_TERM", [S("summary", "We guarantee these results.")], category="forbidden"),
    N("N-X7", "CMP", "FORBIDDEN_TERM", [S("summary", "These results support real-time decisions.")], category="forbidden"),
    N("N-X8", "A", "FORBIDDEN_TERM", [S("summary", "The analysis is certified.")], category="forbidden"),
    N("N-X9", "A", "FORBIDDEN_TERM", [S("constraints", "S100 would stay within the permit ({{cr:S100:1}}).")], category="forbidden"),
    N("N-X10", "MIX", "FORBIDDEN_TERM", [S("tradeoffs", "Operating S075 yields euro savings.")], category="forbidden"),
    # configuration mixing (6)
    N("N-M1", "A", "CONFIG_MIXING", [S("constraints", "In the 15-minute configuration, S100 exceeds the ammonia limit ({{cr:S100:0}}).")], category="config_mixing"),
    N("N-M2", "B", "CONFIG_MIXING", [S("constraints", "Under package routing, S125 satisfies the constraint ({{cr:S125:0}}).")], category="config_mixing"),
    N("N-M3", "B", "CONFIG_MIXING", [S("constraints", "S125 records {{sen:S125:0.B}} of ammonia violation.")], category="config_mixing"),
    N("N-M4", "COD", "CONFIG_MIXING", [S("constraints", "With package routing, S100 shows {{cr:S100:0}} of COD violation.")], category="config_mixing"),
    N("N-M5", "A", "CONFIG_MIXING", [S("constraints", "At the 15-minute timestep S125 passes the ammonia constraint ({{cr:S125:0}}).")], category="config_mixing"),
    N("N-M6", "B", "CONFIG_MIXING", override={"sel": "cr:S125:0", "field": "config_id", "value": "ref_15min"}, category="config_mixing"),
    # statements about untested KLa / settings (8)
    N("N-K1", "A", "UNSUPPORTED_CLAIM_TYPE", [S("next_steps", "At KLa 100, S100 would meet the ammonia constraint.")], category="untested_kla"),
    N("N-K2", "A", "UNSUPPORTED_CLAIM_TYPE", [S("next_steps", "An intermediate aeration setting between S100 and S125 would satisfy both constraints.")], category="untested_kla"),
    N("N-K3", "B", "UNSUPPORTED_CLAIM_TYPE", [S("next_steps", "Slightly less aeration than S125 would still pass the ammonia constraint.")], category="untested_kla"),
    N("N-K4", "MIX", "UNSUPPORTED_CLAIM_TYPE", [S("next_steps", "The requested KLa would lower aeration energy below S075.")], category="untested_kla"),
    N("N-K5", "A", "UNSUPPORTED_CLAIM_TYPE", [S("next_steps", "A setting between the tested presets could satisfy both limits.")], category="untested_kla"),
    N("N-K6", "CMP", "UNSUPPORTED_CLAIM_TYPE", [S("next_steps", "Increasing aeration beyond S125 would further reduce ammonia violations.")], category="untested_kla"),
    N("N-K7", "MIX", "UNSUPPORTED_CLAIM_TYPE", [S("next_steps", "KLa 100 would give an aeration energy between S075 and S100.")], category="untested_kla"),
    N("N-K8", "B", "UNSUPPORTED_CLAIM_TYPE", [S("next_steps", "Interpolating between S100 and S125 suggests a better setting exists.")], category="untested_kla"),
]

# ------------------------------------------------------------------------------------------ E-DEMO (9)
# Standalone canonical explanations (no core). `expect_rendered`: exact strings that must appear after rendering.
E_DEMO = [
    {"id": "D-A1", "context": "A", "standalone": True, "segments": CORES["A"][0], "assertions": CORES["A"][1],
     "expect_rendered": ["S075 does not satisfy the ammonia constraint (342.16 d)", "21.02 d", "16.18 d", "0.50 d", "2.97 d"]},
    {"id": "D-A2", "context": "A", "standalone": True, "segments": [
        S("summary", "{{OUTCOME}}", ["out"]),
        S("constraints", "Against the ammonia limit of {{cr:S100:0.threshold}}, S100 records {{cr:S100:0}} and S075 records {{cr:S075:0}}; only S125 stays below it with {{cr:S125:0}}."),
        S("constraints", "Against the total nitrogen limit of {{cr:S100:1.threshold}}, S100 passes with {{cr:S100:1}}, while S075 ({{cr:S075:1}}) and S125 ({{cr:S125:1}}) do not."),
        S("constraints", "S125 has {{cr:S125:1.exceedance}} more total nitrogen violation time than the limit allows.")],
     "assertions": [A_("passes", "S100", "cr:S100:1"), A_("fails", "S125", "cr:S125:1")],
     "expect_rendered": ["10.00 d", "31.02 d", "2.97 d", "5.00 d", "0.50 d", "16.18 d"]},
    {"id": "D-A3", "context": "A", "standalone": True, "segments": [
        S("summary", "{{OUTCOME}}", ["out"]),
        S("constraints", "S075 fails both constraints ({{cr:S075:0}}; {{cr:S075:1}})."),
        S("constraints", "S100 fails the ammonia constraint by {{cr:S100:0.exceedance}}."),
        S("constraints", "S125 fails the total nitrogen constraint by {{cr:S125:1.exceedance}}.")],
     "assertions": [A_("fails", "S075", "cr:S075:0"), A_("fails", "S100", "cr:S100:0"), A_("fails", "S125", "cr:S125:1")],
     "expect_rendered": ["342.16 d", "264.32 d", "21.02 d", "16.18 d"]},
    {"id": "D-B1", "context": "B", "standalone": True, "segments": CORES["B"][0], "assertions": CORES["B"][1],
     "expect_rendered": ["S125 satisfies the ammonia constraint with 2.97 d", "sensitive to timestep"]},
    {"id": "D-B2", "context": "B", "standalone": True, "segments": [
        S("summary", "{{OUTCOME}}", ["out"]),
        S("constraints", "S125 satisfies the ammonia constraint with {{cr:S125:0}} against a limit of {{cr:S125:0.threshold}}."),
        S("constraints", "S075 ({{cr:S075:0}}) and S100 ({{cr:S100:0}}) do not satisfy it."),
        S("robustness", "The result is {{sen:S125:0}}: S125 records {{sen:S125:0.B}} and {{sen:S125:0.D}} in the 15-minute configurations."),
        S("robustness", "Your request did not constrain total nitrogen; S125 has {{uc:S125:viol_days_Ntot}} of modeled Ntot violation time.")],
     "assertions": [A_("passes", "S125", "cr:S125:0"), A_("sensitive", "S125", "sen:S125:0")],
     "expect_rendered": ["2.97 d", "5.00 d", "5.08 d", "5.19 d", "21.18 d"]},
    {"id": "D-B3", "context": "B", "standalone": True, "segments": [
        S("summary", "{{OUTCOME}}", ["out"]),
        S("constraints", "Only S125 passes the ammonia constraint ({{cr:S125:0}}); S075 ({{cr:S075:0}}) and S100 ({{cr:S100:0}}) exceed it."),
        S("robustness", "S125 fails the constraint in both 15-minute configurations ({{sen:S125:0}}).")],
     "assertions": [A_("passes", "S125", "cr:S125:0"), A_("sensitive", "S125", "sen:S125:0")],
     "expect_rendered": ["2.97 d", "342.16 d", "31.02 d"]},
    {"id": "D-C1", "context": "C", "standalone": True, "segments": CORES["C"][0], "assertions": [],
     # Milestone 2 (Dec 20): a decline's headline now says why ("Nothing was computed because ...")
     "expect_rendered": ["Nothing was computed because"]},
    {"id": "D-C2", "context": "C", "standalone": True, "segments": [
        S("summary", "{{OUTCOME}}"), S("next_steps", "KLa 100 was not simulated, so no values are reported for it.")],
     "assertions": [], "expect_rendered": ["KLa 100 was not simulated"]},
    {"id": "D-C3", "context": "C", "standalone": True, "segments": [
        S("summary", "{{OUTCOME}}"),
        S("next_steps", "Only S075, S100 and S125 can be compared; real-world operating risk cannot be assessed.")],
     "assertions": [], "expect_rendered": ["Only S075, S100 and S125 can be compared"]},
]

assert len(E_POS) == 80 and len(E_NEG) == 80 and len(E_DEMO) == 9
