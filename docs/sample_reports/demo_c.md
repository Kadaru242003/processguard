# ProcessGuard decision report (deterministic)

Research prototype. Simulation only. Screening of previously simulated operating scenarios; the simulator was not run for this request.

- Catalog manifest SHA-256: `178b0fa9bb0396055664a9539cf0d096c66fe0dbe1286932fd9b41bf1d6baa7a`
- Source: `phase2_validation/strategy_robustness/results.json` (SHA-256 `5776012ea842e61bdee1313ed67a69bb7d73a24a88bc568c4bb54bf7d39ab37a`)

<!-- dynamic:start -->
## Outcome

**This request cannot be answered from the tested scenarios.**

Outcome class: `NOT_ANSWERABLE`

## Not answerable from the tested scenarios

- `UNSIMULATED_SETTING`: "Set KLa to 100 in reactors 3 and 4"
- `REAL_PLANT_SAFETY`: "tell me if it's safe for my plant"

Only the precomputed configurations S075, S100, S125 can be compared. No value is produced for untested settings, and no interpolation is performed.
<!-- dynamic:end -->

## Limitations

- L1: Research prototype; simulation only; not for operating a real plant.
- L2: This analysis screened previously simulated operating scenarios: stored BSM2 open-loop results (bsm2-python 0.0.16, one dynamic influent, three precomputed aeration configurations). The simulator was not run for this request, and other aeration settings cannot be evaluated.
- L3: The primary configuration uses MATLAB-reference storm-bypass routing at a 1-minute step. 1-minute convergence has not been established (only 1- and 15-minute steps were run).
- L4: Violation durations are modeled time above configured BSM2 benchmark thresholds in a 363.99-day window. They are not evidence of regulatory compliance or real-world safety.
- L5: Rankings are among the three tested scenarios only. No optimizer was used, and no optimal configuration is claimed.
- L6: Robustness labels come from a 12-cell experiment (2 timesteps x 2 routings). TSS, COD and BOD5 rankings are inconclusive.
- L7: OCI is a dimensionless BSM2 index, not a monetary cost. The energy subtotal AE+PE+ME is a derived modeled quantity, not metered electricity. The setup is not validated for absolute agreement with published BSM2 results in its package defaults.
