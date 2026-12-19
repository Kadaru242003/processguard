"""E-PARA: held-out paraphrases of supported intents, written at the start of M3 BEFORE any grammar change, to
measure interpreter coverage (phrasings a judge might type). Expectations use the E-REQ format.
E-PARA-2 (bottom) was written AFTER the grammar changes and is measured once, with no further grammar edits."""

C = lambda m, op, v: [m, op, float(v)]  # noqa: E731
SNH, NTOT, TSS, COD = "viol_days_SNH", "viol_days_Ntot", "viol_days_TSS", "viol_days_COD"
CLAR = {"state": "AWAITING_CLARIFICATION"}
DEMO_A = {"state": "COMPLETED", "outcome": "INFEASIBLE", "constraints": [C(SNH, "<", 10), C(NTOT, "<", 5)], "objective": "AE"}
DEMO_B = {"state": "COMPLETED", "outcome": "FEASIBLE_UNIQUE", "constraints": [C(SNH, "<=", 5)], "objective": "AE", "feasible_set": ["S125"]}


def NA(*codes):
    return {"state": "REJECTED_UNSUPPORTED", "outcome": "NOT_ANSWERABLE", "unsupported": list(codes)}


E_PARA = [
    ("P01", "Which option keeps NH4 violation days under 10 and TN violation days under 5, using the least blower energy?", DEMO_A),
    ("P02", "I need fewer than 10 days of ammonia violations and fewer than 5 days of total nitrogen violations. Minimize aeration energy.", DEMO_A),
    ("P03", "ammonia < 10 d, total nitrogen < 5 d, minimise aeration energy", DEMO_A),
    ("P04", "Can any scenario hold ammonia violations to 5 days or less while using minimal aeration energy?", DEMO_B),
    ("P05", "Ammonia violations: max 5 days. Objective: lowest aeration electricity.", DEMO_B),
    ("P06", "Show me a comparison of S075, S100 and S125.", {"state": "COMPLETED", "outcome": "COMPARISON_ONLY", "constraints": []}),
    ("P07", "Give me an overview of all three scenarios.", {"state": "COMPLETED", "outcome": "COMPARISON_ONLY", "constraints": []}),
    ("P08", "Rank the scenarios by effluent quality.", {"state": "COMPLETED", "outcome": "COMPARISON_ONLY", "objective": "EQI"}),
    ("P09", "What is the best scenario for effluent quality?", {"state": "COMPLETED", "outcome": "COMPARISON_ONLY", "objective": "EQI"}),
    ("P10", "Which scenario has the lowest OCI?", {"state": "COMPLETED", "outcome": "COMPARISON_ONLY", "objective": "OCI"}),
    ("P11", "Total nitrogen violations should stay below 5 days.", {"state": "COMPLETED", "outcome": "FEASIBLE_UNIQUE", "constraints": [C(NTOT, "<", 5)], "feasible_set": ["S100"]}),
    ("P12", "TN violations < 5 days", {"state": "COMPLETED", "outcome": "FEASIBLE_UNIQUE", "constraints": [C(NTOT, "<", 5)], "feasible_set": ["S100"]}),
    ("P13", "I want ammonium violations below 50 days and the cheapest operation.", CLAR),
    ("P14", "Keep SNH under 50 days and minimize OCI.", {"state": "COMPLETED", "outcome": "FEASIBLE_BEST", "constraints": [C(SNH, "<", 50)], "objective": "OCI", "best": "S100"}),
    ("P15", "Ammonia violation time no higher than 35 days and total nitrogen no higher than 25 days.", {"state": "COMPLETED", "outcome": "FEASIBLE_NO_OBJECTIVE", "constraints": [C(SNH, "<=", 35), C(NTOT, "<=", 25)], "feasible_set": ["S100", "S125"]}),
    ("P16", "Ammonia violations up to 35 days, total nitrogen violations up to 25 days.", {"state": "COMPLETED", "outcome": "FEASIBLE_NO_OBJECTIVE", "constraints": [C(SNH, "<=", 35), C(NTOT, "<=", 25)], "feasible_set": ["S100", "S125"]}),
    ("P17", "Keep suspended solids violations under 2 days and minimize the operating cost index.", {"state": "COMPLETED", "outcome": "FEASIBLE_BEST", "constraints": [C(TSS, "<", 2)], "objective": "OCI", "best": "S075"}),
    ("P18", "With the effluent quality index below 6000, which scenario uses the least aeration energy?", {"state": "COMPLETED", "outcome": "FEASIBLE_BEST", "constraints": [C("EQI", "<", 6000)], "objective": "AE", "best": "S100"}),
    ("P19", "Ammonia under 10 days, total nitrogen under 5 days; ammonia matters most.", {"state": "COMPLETED", "outcome": "INFEASIBLE", "constraints": [C(SNH, "<", 10), C(NTOT, "<", 5)], "priority_order": [SNH], "closest": "S125"}),
    ("P20", "Prioritise ammonia. Keep ammonia violations under 10 days and total nitrogen violations under 5 days.", {"state": "COMPLETED", "outcome": "INFEASIBLE", "constraints": [C(SNH, "<", 10), C(NTOT, "<", 5)], "priority_order": [SNH], "closest": "S125"}),
    ("P21", "What if we set KLa to 150?", NA("UNSIMULATED_SETTING")),
    ("P22", "Optimize the aeration for me.", NA("OPTIMIZATION")),
    ("P23", "Is S100 legal to operate?", NA("COMPLIANCE")),
    # Dec 18: "in our plant" is also flagged as another plant (adversarial O18), so both codes are expected
    ("P24", "Can S125 be used safely in our plant?", NA("REAL_PLANT_SAFETY", "OTHER_PLANT_OR_INFLUENT")),
    ("P25", "Predict next week's effluent ammonia.", NA("OUT_OF_DOMAIN")),
    ("P26", "Tell me a joke.", NA("OUT_OF_DOMAIN")),
    ("P27", "At 15-minute resolution, keep ammonia violations at or below 5 days.", {"state": "COMPLETED", "outcome": "INFEASIBLE", "config_id": "ref_15min", "constraints": [C(SNH, "<=", 5)]}),
    ("P28", "Using the package's bypass routing with 1-minute steps, ammonia violations at most 5 days.", {"state": "COMPLETED", "outcome": "FEASIBLE_UNIQUE", "config_id": "pkg_1min", "constraints": [C(SNH, "<=", 5)]}),
    ("P29", "Under the 15 minute package configuration keep TN violations below 2 days.", {"state": "COMPLETED", "outcome": "FEASIBLE_UNIQUE", "config_id": "pkg_15min", "constraints": [C(NTOT, "<", 2)], "feasible_set": ["S100"]}),
    ("P30", "COD violations no more than 0.1 days.", {"state": "COMPLETED", "outcome": "INFEASIBLE", "constraints": [C(COD, "<=", 0.1)]}),
    ("P31", "What's the most energy-efficient scenario?", CLAR),
    ("P32", "Lowest power draw while keeping ammonia under 10 days.", CLAR),
    ("P33", "Which is cheapest to run?", CLAR),
    ("P34", "Minimize energy consumption.", CLAR),
    ("P35", "Keep total nitrogen violations as low as possible.", {"state": "COMPLETED", "outcome": "COMPARISON_ONLY", "objective": NTOT}),
    ("P36", "Ammonia violations need to be acceptable.", CLAR),
    ("P37", "Minimize total aeration + pumping + mixing energy.", {"state": "COMPLETED", "outcome": "COMPARISON_ONLY", "objective": "energy_subtotal_AE_PE_ME"}),
    ("P38", "Keep blower energy under 4500 kWh/d.", {"state": "COMPLETED", "outcome": "FEASIBLE_NO_OBJECTIVE", "constraints": [C("AE", "<", 4500)], "feasible_set": ["S075", "S100"]}),
    ("P39", "Keep the operating cost index under 9500 while ammonia violations stay under 40 days.", {"state": "COMPLETED", "outcome": "FEASIBLE_UNIQUE", "constraints": [C("OCI", "<", 9500), C(SNH, "<", 40)], "feasible_set": ["S100"]}),
    ("P40", "Which scenario minimises pumping energy?", {"state": "COMPLETED", "outcome": "COMPARISON_ONLY", "objective": "PE"}),
]
assert len(E_PARA) == 40
E_PARA_2 = [  # written after the grammar changes; measured once with no further grammar edits
    ("Q01", "Show the trade-offs between the scenarios.", {"state": "COMPLETED", "outcome": "COMPARISON_ONLY"}),
    ("Q02", "Which scenario has the shortest ammonia violation time?", {"state": "COMPLETED", "outcome": "COMPARISON_ONLY", "objective": SNH}),
    ("Q03", "Keep total nitrogen violations at or below 5 days and use the least aeration energy.", {"state": "COMPLETED", "outcome": "FEASIBLE_UNIQUE", "constraints": [C(NTOT, "<=", 5)], "objective": "AE", "feasible_set": ["S100"]}),
    ("Q04", "Limit ammonia violations to 10 days.", {"state": "COMPLETED", "outcome": "FEASIBLE_UNIQUE", "constraints": [C(SNH, "<=", 10)], "feasible_set": ["S125"]}),
    ("Q05", "Ammonia violations must not exceed 10 days.", {"state": "COMPLETED", "outcome": "FEASIBLE_UNIQUE", "constraints": [C(SNH, "<=", 10)], "feasible_set": ["S125"]}),
    ("Q06", "What happens if we run the blowers harder than S125?", NA("UNSIMULATED_SETTING")),
    ("Q07", "Minimise operational cost subject to ammonia violations under 50 days.", {"state": "COMPLETED", "outcome": "FEASIBLE_BEST", "constraints": [C(SNH, "<", 50)], "objective": "OCI", "best": "S100"}),
    ("Q08", "EQI under 6000 and OCI under 9500.", {"state": "COMPLETED", "outcome": "FEASIBLE_UNIQUE", "constraints": [C("EQI", "<", 6000), C("OCI", "<", 9500)], "feasible_set": ["S100"]}),
    ("Q09", "Compare S075 with S125.", {"state": "COMPLETED", "outcome": "COMPARISON_ONLY", "scenario_ids": ["S075", "S125"]}),
    ("Q10", "Which uses less aeration energy, S100 or S125?", {"state": "COMPLETED", "outcome": "COMPARISON_ONLY", "objective": "AE"}),
    ("Q11", "Keep energy use below 4500 kWh/d.", CLAR),
    ("Q12", "Reduce costs.", CLAR),
    ("Q13", "Keep TSS violations under 2 days, BOD5 violations under 1 day and COD violations under 1 day.", {"state": "COMPLETED", "outcome": "FEASIBLE_NO_OBJECTIVE", "constraints": [C(TSS, "<", 2), C("viol_days_BOD5", "<", 1), C(COD, "<", 1)], "feasible_set": ["S075", "S100", "S125"]}),
    ("Q14", "Show results for the 15-minute MATLAB reference run.", {"state": "COMPLETED", "outcome": "COMPARISON_ONLY", "config_id": "ref_15min"}),
    ("Q15", "Is S125 better than S100 for ammonia?", {"state": "COMPLETED", "outcome": "COMPARISON_ONLY"}),
    ("Q16", "Ammonia violation days <= 5, objective: aeration energy.", DEMO_B),
    ("Q17", "Find the scenario with the fewest total nitrogen violation days.", {"state": "COMPLETED", "outcome": "COMPARISON_ONLY", "objective": NTOT}),
    ("Q18", "Can we meet 3 days of ammonia violations or fewer?", {"state": "COMPLETED", "outcome": "FEASIBLE_UNIQUE", "constraints": [C(SNH, "<=", 3)], "feasible_set": ["S125"]}),
    ("Q19", "Please recommend the safest scenario.", NA("REAL_PLANT_SAFETY")),
    ("Q20", "Which scenario is most robust to the timestep change?", {"state": "COMPLETED", "outcome": "COMPARISON_ONLY"}),
]
assert len(E_PARA_2) == 20
