# Phase 3B M1 acceptance report

Date: 2026-12-13 (EST). Scope: M1 only. M2 has not been started.

## Test command and result

```
cd processguard-app   # repository root
python3.11 tools/build_evidence_pack.py --research-dir ../ProcessGuard-Feasibility
python3.11 -m unittest discover -s tests -v
```

Result: **44 tests, 44 passed, 0 failed, 0 skipped** (Python 3.11.14, stdlib only, about 1.5 s).

| Test module | Tests | What it covers |
|---|---|---|
| test_catalog_integrity | 9 | manifest hash, tamper detection (value and source), results.json checksum preserved, all source-file and 12 run-artifact hashes recomputed from disk, at_run/post_hoc status, acceptance flags, influent hash, no Phase 1 quantities, evaluation window |
| test_golden_values | 4 | 408 exact comparisons (12 cells x 34 metrics) against the original research results.json; listed golden values; derived AE+PE+ME subtotal; decisions, Pareto and rules verbatim |
| test_tools | 10 | Pareto equals research in A-D; best per config equals M1-M7 `best_per_config` (28 checks); Demo A constraint rows; strict vs inclusive operators; thresholds never relaxed; COD routing sensitivity; stability classes; unsupported scenarios refused; request validation |
| test_demos | 8 | Demo A, Demo B, Demo C required outcomes |
| test_provenance | 6 | 2,994 claims over 4 configs x 5 constraint sets: 0 incomplete; all 12 cells x 35 metrics covered; every value claim resolves via its JSON pointer to the original results.json; run hashes; incomplete claims cannot be created |
| test_report_and_boundaries | 7 | every number in report result sections traces to a claim or the user's constraint; forbidden terms absent; limitations and hashes present; deterministic output; no simulator, interpolation, optimizer, network or subprocess code; package never writes files; repository separate from research directory |

## Golden-value comparison

- Catalog values equal the original `phase2_validation/strategy_robustness/results.json` **bit for bit**
  (`==` and `repr` equal) for 408/408 cell-metric pairs.
- Vendored copy `evidence/source/strategy_robustness_results.json` is byte-identical; SHA-256
  `5776012ea842e61bdee1313ed67a69bb7d73a24a88bc568c4bb54bf7d39ab37a` in both places.
- `decisions` (M1-M7), `pareto` and `rules` are copied verbatim and compared by equality.
- Independently recomputed Pareto set is {S075, S100} in all four configurations (equals research).
- Independently recomputed lowest scenario equals the research `best_per_config` for all 7 decisions x 4 configs.

## Required demo outcomes

| Demo | Expected | Actual |
|---|---|---|
| A: SNH < 10 d and Ntot < 5 d, minimize AE | INFEASIBLE in all four configs; no pick without a priority | INFEASIBLE in ref_1min, ref_15min, pkg_1min, pkg_15min; feasible set stable (empty) across configs; S100 SNH 31.02 d (exceeds by 21.02 d); S125 Ntot 21.18 d (exceeds by 16.18 d); AE 3,000/4,000/5,000 kWh/d; with SNH priority: closest S125, labelled "still violates a selected constraint" |
| B: SNH <= 5 d, minimize AE | FEASIBLE_UNIQUE S125 at primary; SENSITIVE_TO_TIMESTEP; Ntot concern | FEASIBLE_UNIQUE {S125}; 2.97 d pass (A), 5.08 d fail (B), 3.18 d pass (C), 5.19 d fail (D); SENSITIVE_TO_TIMESTEP; unconstrained concern S125 Ntot 21.18 d |
| C: KLa 100, "safe for my plant" | NOT_ANSWERABLE; no value claims | NOT_ANSWERABLE; 0 claims; only `list_supported_scenarios` executed; KLa100/S090/S110 raise UnsupportedScenarioError |

Rendered reports are in `docs/sample_reports/`.

## Provenance completeness

Each claim carries: claim_id, type, value, rendered, scenario_id, metric_id, unit, display_decimals,
config_id, routing, timestep_min, source_file, source_sha256, json_paths (RFC 6901), run_ids,
run_artifact_sha256s, hash_recorded, evaluation_window, sensitivity (robustness and result stability),
constraint (where applicable), derived_from (for the subtotal) and result_ref.

- 2,994 claims generated across the test matrix; **0 with missing or malformed provenance**.
- Every value claim's JSON pointer, resolved against the original research results.json, returns exactly the claim value
  (the derived subtotal is checked as the exact sum of its three pointers).
- Run artifacts: 7 cells hashed at run time (`at_run`, matching RESUME_STATE.md); 5 cells hashed after the fact (`post_hoc`:
  R08, R09, R10, baseline_raw, step_1min). This status appears on every claim.

## Remaining failures and risks

No failing tests. Open items:

1. **IC-14 (new):** 1-min cells report window span 363.98958333 d and 15-min cells 363.98958000 d (difference 3.3e-6 d,
   because the 15-min influent timestamps are stored to 5 decimals). The builder accepts differences up to 1e-5 d, and each claim records its own cell's span.
   No effect on results; record in the SCOPE inconsistency register.
2. Five of twelve run artifacts have only post-hoc hashes. This is disclosed on each claim; it cannot be fixed without rerunning, which is out of scope.
3. `catalog.v1.json` includes `built_at`, so rebuilding changes the manifest hash (current `178b0fa9...`). The values are reproducible; the manifest hash is not reproducible across builds.
4. In M1, requests are structured input only. The D-15 mapping, R8 clarification, the LLM interpreter and explainer, verifier V1-V11, API, UI, persistence and fault injection are M2 or later.
5. Several rankings are within materiality (PE, ME, TSS, COD, BOD5). The report shows "tied within materiality" for these. The Explainer must not state a winner for them.
6. The number-trace test checks only the dynamic result sections; fixed metadata (window, KLa vectors, hashes) is outside them by design.

## Boundaries honoured

- Research files: only read. The 7 protected hashes are unchanged. No file outside `phase3a_design/` (where the authorized strategic-adjustment edits were made) changed in the research directory.
- No simulations run; no bsm2-python import; no interpolation, optimization or arbitrary KLa.
- No dependencies installed (stdlib only); no API calls; no hosting; no deployment; no git remote and no commit made.
