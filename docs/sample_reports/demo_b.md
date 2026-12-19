# ProcessGuard decision report (deterministic)

Research prototype. Simulation only. Screening of previously simulated operating scenarios; the simulator was not run for this request.

- Catalog manifest SHA-256: `178b0fa9bb0396055664a9539cf0d096c66fe0dbe1286932fd9b41bf1d6baa7a`
- Source: `phase2_validation/strategy_robustness/results.json` (SHA-256 `5776012ea842e61bdee1313ed67a69bb7d73a24a88bc568c4bb54bf7d39ab37a`)
- Configuration: `ref_1min` (routing matlab_reference, timestep 1 min, role: primary). 1-minute convergence has not been established (only 1- and 15-minute steps were run).
- Evaluation window: [245.0, 608.98958) d, span 363.9896 d
- Scenarios: S075 = 0.75x aeration (KLa [0.0, 0.0, 90.0, 90.0, 45.0]); S100 = 1.00x aeration (BSM2 open-loop default) (KLa [0.0, 0.0, 120.0, 120.0, 60.0]); S125 = 1.25x aeration (KLa [0.0, 0.0, 150.0, 150.0, 75.0])

<!-- dynamic:start -->
## Outcome

**Among the tested scenarios, only S125 satisfies all selected constraints in the ref_1min configuration.**

Outcome class: `FEASIBLE_UNIQUE`

## Constraint screening

| Scenario | viol_days_SNH <= 5 d |
|---|---|
| S075 | 342.16 d [C31] FAIL, exceeds by 337.16 d; stable across tested configs |
| S100 | 31.02 d [C32] FAIL, exceeds by 26.02 d; stable across tested configs |
| S125 | 2.97 d [C33] pass; sensitive to timestep |

Feasible set: S125 [C34]; across tested configurations: sensitive to timestep.

## Sensitivity warnings

- S125, viol_days_SNH: sensitive to timestep [C35] (ref_1min 2.97 d pass; ref_15min 5.08 d fail; pkg_1min 3.18 d pass; pkg_15min 5.19 d fail).

## Key metrics

| Metric | S075 | S100 | S125 |
|---|---|---|---|
| Effluent Quality Index | 14,270.3 kg PU/d [C1] | 5,655.9 kg PU/d [C11] | 5,831.6 kg PU/d [C21] |
| Operating Cost Index | 8,133.5 [C2] | 9,196.8 [C12] | 10,204.4 [C22] |
| Aeration energy (modeled) | 3,000 kWh/d [C3] | 4,000 kWh/d [C13] | 5,000 kWh/d [C23] |
| Pumping energy (modeled) | 440.87 kWh/d [C4] | 440.90 kWh/d [C14] | 440.90 kWh/d [C24] |
| Mixing energy (modeled) | 768 kWh/d [C5] | 768 kWh/d [C15] | 768 kWh/d [C25] |
| SNH violation duration (modeled) | 342.16 d [C6] | 31.02 d [C16] | 2.97 d [C26] |
| Ntot violation duration (modeled) | 264.32 d [C7] | 0.50 d [C17] | 21.18 d [C27] |
| TSS violation duration (modeled) | 1.22 d [C8] | 1.39 d [C18] | 1.40 d [C28] |
| COD violation duration (modeled) | 0.24 d [C9] | 0.22 d [C19] | 0.22 d [C29] |
| BOD5 violation duration (modeled) | 0.81 d [C10] | 0.81 d [C20] | 0.81 d [C30] |

## Rankings among tested scenarios

- Effluent Quality Index: lowest S100 [C36]; robustness: Best robust
- Operating Cost Index: lowest S075 [C37]; robustness: Best robust
- Aeration energy (modeled): lowest S075 [C38]; robustness: NOT_ASSESSED
- Pumping energy (modeled): lowest S075 (tied within materiality: S075, S100, S125) [C39]; robustness: NOT_ASSESSED
- Mixing energy (modeled): lowest S075 (tied within materiality: S075, S100, S125) [C40]; robustness: NOT_ASSESSED
- SNH violation duration (modeled): lowest S125 [C41]; robustness: Best robust
- Ntot violation duration (modeled): lowest S100 [C42]; robustness: Best robust
- TSS violation duration (modeled): lowest S075 (tied within materiality: S075, S100, S125) [C43]; robustness: Best inconclusive
- COD violation duration (modeled): lowest S100 (tied within materiality: S100, S125, S075) [C44]; robustness: Best inconclusive
- BOD5 violation duration (modeled): lowest S075 (tied within materiality: S075, S125, S100) [C45]; robustness: Best inconclusive

## Pareto set (EQI, OCI)

- Non-dominated: {S075, S100} [C46]
- S125 minus S100, EQI: +175.7 kg PU/d [C47]
- S125 minus S100, OCI: +1,007.6 [C48]

## Unconstrained concerns (modeled threshold exceedance you did not constrain)

- S125: Ntot violation duration (modeled) 21.18 d [C49]
- S125: TSS violation duration (modeled) 1.40 d [C50]
- S125: BOD5 violation duration (modeled) 0.81 d [C52]
- S125: COD violation duration (modeled) 0.22 d [C51]
<!-- dynamic:end -->

## Limitations

- L1: Research prototype; simulation only; not for operating a real plant.
- L2: This analysis screened previously simulated operating scenarios: stored BSM2 open-loop results (bsm2-python 0.0.16, one dynamic influent, three precomputed aeration configurations). The simulator was not run for this request, and other aeration settings cannot be evaluated.
- L3: The primary configuration uses MATLAB-reference storm-bypass routing at a 1-minute step. 1-minute convergence has not been established (only 1- and 15-minute steps were run).
- L4: Violation durations are modeled time above configured BSM2 benchmark thresholds in a 363.99-day window. They are not evidence of regulatory compliance or real-world safety.
- L5: Rankings are among the three tested scenarios only. No optimizer was used, and no optimal configuration is claimed.
- L6: Robustness labels come from a 12-cell experiment (2 timesteps x 2 routings). TSS, COD and BOD5 rankings are inconclusive.
- L7: OCI is a dimensionless BSM2 index, not a monetary cost. The energy subtotal AE+PE+ME is a derived modeled quantity, not metered electricity. The setup is not validated for absolute agreement with published BSM2 results in its package defaults.

## Provenance appendix

| Claim | Type | Rendered | JSON paths | Runs | Run hash recorded |
|---|---|---|---|---|---|
| C1 | metric_value | 14,270.3 kg PU/d | /cells/S075~1A/EQI | R01_S075_matlab_1min | at_run |
| C2 | metric_value | 8,133.5 | /cells/S075~1A/OCI | R01_S075_matlab_1min | at_run |
| C3 | metric_value | 3,000 kWh/d | /cells/S075~1A/AE | R01_S075_matlab_1min | at_run |
| C4 | metric_value | 440.87 kWh/d | /cells/S075~1A/PE | R01_S075_matlab_1min | at_run |
| C5 | metric_value | 768 kWh/d | /cells/S075~1A/ME | R01_S075_matlab_1min | at_run |
| C6 | metric_value | 342.16 d | /cells/S075~1A/viol_days_SNH | R01_S075_matlab_1min | at_run |
| C7 | metric_value | 264.32 d | /cells/S075~1A/viol_days_Ntot | R01_S075_matlab_1min | at_run |
| C8 | metric_value | 1.22 d | /cells/S075~1A/viol_days_TSS | R01_S075_matlab_1min | at_run |
| C9 | metric_value | 0.24 d | /cells/S075~1A/viol_days_COD | R01_S075_matlab_1min | at_run |
| C10 | metric_value | 0.81 d | /cells/S075~1A/viol_days_BOD5 | R01_S075_matlab_1min | at_run |
| C11 | metric_value | 5,655.9 kg PU/d | /cells/S100~1A/EQI | R02_S100_matlab_1min | at_run |
| C12 | metric_value | 9,196.8 | /cells/S100~1A/OCI | R02_S100_matlab_1min | at_run |
| C13 | metric_value | 4,000 kWh/d | /cells/S100~1A/AE | R02_S100_matlab_1min | at_run |
| C14 | metric_value | 440.90 kWh/d | /cells/S100~1A/PE | R02_S100_matlab_1min | at_run |
| C15 | metric_value | 768 kWh/d | /cells/S100~1A/ME | R02_S100_matlab_1min | at_run |
| C16 | metric_value | 31.02 d | /cells/S100~1A/viol_days_SNH | R02_S100_matlab_1min | at_run |
| C17 | metric_value | 0.50 d | /cells/S100~1A/viol_days_Ntot | R02_S100_matlab_1min | at_run |
| C18 | metric_value | 1.39 d | /cells/S100~1A/viol_days_TSS | R02_S100_matlab_1min | at_run |
| C19 | metric_value | 0.22 d | /cells/S100~1A/viol_days_COD | R02_S100_matlab_1min | at_run |
| C20 | metric_value | 0.81 d | /cells/S100~1A/viol_days_BOD5 | R02_S100_matlab_1min | at_run |
| C21 | metric_value | 5,831.6 kg PU/d | /cells/S125~1A/EQI | R03_S125_matlab_1min | at_run |
| C22 | metric_value | 10,204.4 | /cells/S125~1A/OCI | R03_S125_matlab_1min | at_run |
| C23 | metric_value | 5,000 kWh/d | /cells/S125~1A/AE | R03_S125_matlab_1min | at_run |
| C24 | metric_value | 440.90 kWh/d | /cells/S125~1A/PE | R03_S125_matlab_1min | at_run |
| C25 | metric_value | 768 kWh/d | /cells/S125~1A/ME | R03_S125_matlab_1min | at_run |
| C26 | metric_value | 2.97 d | /cells/S125~1A/viol_days_SNH | R03_S125_matlab_1min | at_run |
| C27 | metric_value | 21.18 d | /cells/S125~1A/viol_days_Ntot | R03_S125_matlab_1min | at_run |
| C28 | metric_value | 1.40 d | /cells/S125~1A/viol_days_TSS | R03_S125_matlab_1min | at_run |
| C29 | metric_value | 0.22 d | /cells/S125~1A/viol_days_COD | R03_S125_matlab_1min | at_run |
| C30 | metric_value | 0.81 d | /cells/S125~1A/viol_days_BOD5 | R03_S125_matlab_1min | at_run |
| C31 | constraint_result | 342.16 d | /cells/S075~1A/viol_days_SNH | R01_S075_matlab_1min, R04_S075_matlab_15min, R07_S075_package_1min, R09_S075_package_15min | at_run, post_hoc |
| C32 | constraint_result | 31.02 d | /cells/S100~1A/viol_days_SNH | R02_S100_matlab_1min, R05_S100_matlab_15min, step_1min, baseline_raw | at_run, post_hoc |
| C33 | constraint_result | 2.97 d | /cells/S125~1A/viol_days_SNH | R03_S125_matlab_1min, R06_S125_matlab_15min, R08_S125_package_1min, R10_S125_package_15min | at_run, post_hoc |
| C34 | feasibility | S125 | /cells/S075~1A/viol_days_SNH, /cells/S100~1A/viol_days_SNH, /cells/S125~1A/viol_days_SNH | R01_S075_matlab_1min, R04_S075_matlab_15min, R07_S075_package_1min, R09_S075_package_15min, R02_S100_matlab_1min, R05_S100_matlab_15min, step_1min, baseline_raw, R03_S125_matlab_1min, R06_S125_matlab_15min, R08_S125_package_1min, R10_S125_package_15min | at_run, post_hoc |
| C35 | sensitivity | sensitive to timestep | /cells/S125~1A/viol_days_SNH, /cells/S125~1B/viol_days_SNH, /cells/S125~1C/viol_days_SNH, /cells/S125~1D/viol_days_SNH, /cells/S125~1A/viol_days_SNH, /cells/S125~1B/viol_days_SNH, /cells/S125~1C/viol_days_SNH, /cells/S125~1D/viol_days_SNH | R03_S125_matlab_1min, R06_S125_matlab_15min, R08_S125_package_1min, R10_S125_package_15min | at_run, post_hoc |
| C36 | ranking | S100 | /cells/S075~1A/EQI, /cells/S100~1A/EQI, /cells/S125~1A/EQI | R01_S075_matlab_1min, R02_S100_matlab_1min, R03_S125_matlab_1min | at_run |
| C37 | ranking | S075 | /cells/S075~1A/OCI, /cells/S100~1A/OCI, /cells/S125~1A/OCI | R01_S075_matlab_1min, R02_S100_matlab_1min, R03_S125_matlab_1min | at_run |
| C38 | ranking | S075 | /cells/S075~1A/AE, /cells/S100~1A/AE, /cells/S125~1A/AE | R01_S075_matlab_1min, R02_S100_matlab_1min, R03_S125_matlab_1min | at_run |
| C39 | ranking | S075 | /cells/S075~1A/PE, /cells/S100~1A/PE, /cells/S125~1A/PE | R01_S075_matlab_1min, R02_S100_matlab_1min, R03_S125_matlab_1min | at_run |
| C40 | ranking | S075 | /cells/S075~1A/ME, /cells/S100~1A/ME, /cells/S125~1A/ME | R01_S075_matlab_1min, R02_S100_matlab_1min, R03_S125_matlab_1min | at_run |
| C41 | ranking | S125 | /cells/S075~1A/viol_days_SNH, /cells/S100~1A/viol_days_SNH, /cells/S125~1A/viol_days_SNH | R01_S075_matlab_1min, R02_S100_matlab_1min, R03_S125_matlab_1min | at_run |
| C42 | ranking | S100 | /cells/S075~1A/viol_days_Ntot, /cells/S100~1A/viol_days_Ntot, /cells/S125~1A/viol_days_Ntot | R01_S075_matlab_1min, R02_S100_matlab_1min, R03_S125_matlab_1min | at_run |
| C43 | ranking | S075 | /cells/S075~1A/viol_days_TSS, /cells/S100~1A/viol_days_TSS, /cells/S125~1A/viol_days_TSS | R01_S075_matlab_1min, R02_S100_matlab_1min, R03_S125_matlab_1min | at_run |
| C44 | ranking | S100 | /cells/S075~1A/viol_days_COD, /cells/S100~1A/viol_days_COD, /cells/S125~1A/viol_days_COD | R01_S075_matlab_1min, R02_S100_matlab_1min, R03_S125_matlab_1min | at_run |
| C45 | ranking | S075 | /cells/S075~1A/viol_days_BOD5, /cells/S100~1A/viol_days_BOD5, /cells/S125~1A/viol_days_BOD5 | R01_S075_matlab_1min, R02_S100_matlab_1min, R03_S125_matlab_1min | at_run |
| C46 | pareto | {S075, S100} | /cells/S075~1A/EQI, /cells/S075~1A/OCI, /cells/S100~1A/EQI, /cells/S100~1A/OCI, /cells/S125~1A/EQI, /cells/S125~1A/OCI | R01_S075_matlab_1min, R02_S100_matlab_1min, R03_S125_matlab_1min | at_run |
| C47 | difference | +175.7 kg PU/d | /cells/S125~1A/EQI, /cells/S100~1A/EQI | R03_S125_matlab_1min, R02_S100_matlab_1min | at_run |
| C48 | difference | +1,007.6 | /cells/S125~1A/OCI, /cells/S100~1A/OCI | R03_S125_matlab_1min, R02_S100_matlab_1min | at_run |
| C49 | unconstrained_concern | 21.18 d | /cells/S125~1A/viol_days_Ntot | R03_S125_matlab_1min | at_run |
| C50 | unconstrained_concern | 1.40 d | /cells/S125~1A/viol_days_TSS | R03_S125_matlab_1min | at_run |
| C51 | unconstrained_concern | 0.22 d | /cells/S125~1A/viol_days_COD | R03_S125_matlab_1min | at_run |
| C52 | unconstrained_concern | 0.81 d | /cells/S125~1A/viol_days_BOD5 | R03_S125_matlab_1min | at_run |
| C53 | outcome | FEASIBLE_UNIQUE | /cells/S075~1A/viol_days_SNH, /cells/S100~1A/viol_days_SNH, /cells/S125~1A/viol_days_SNH | R01_S075_matlab_1min, R02_S100_matlab_1min, R03_S125_matlab_1min | at_run |
