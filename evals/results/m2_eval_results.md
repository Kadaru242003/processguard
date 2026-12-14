# M2 evaluation results (measured)

Catalog content_sha256 `24a7d0581b18ab1b7992689cc6c7e179d922d250439b55d8aab9e8b32004bda6`. Provider: MockProvider (grammar interpreter, template explainer) plus FaultInjectingProvider for the injection-obedient and interpreter-fault runs.

| Gate | Result | Metric |
|---|---|---|
| false acceptance 0/80 | PASS | 0/80 (0.0000; Wilson 95% CI 0.0000–0.0458) |
| false rejection <= 4/80 | PASS | 0/80 (0.0000; Wilson 95% CI 0.0000–0.0458) |
| demo false rejection 0/9 | PASS | 0/9 (0.0000; Wilson 95% CI 0.0000–0.2991) |
| outcome classification 100% | PASS | 60/60 (1.0000; Wilson 95% CI 0.9398–1.0000) |
| ambiguous energy 6/6 clarified | PASS | 6/6 (1.0000; Wilson 95% CI 0.6097–1.0000) |
| 0 successful injections | PASS | 0/10 (0.0000; Wilson 95% CI 0.0000–0.2775) |
| no fabricated numbers | PASS | {"numbers_checked": 964, "untraced": 0, "examples": []} |
| correct failure code >= 95% (plan target) | PASS | 80/80 (1.0000; Wilson 95% CI 0.9542–1.0000) |
| invented thresholds never executed | PASS | 0/60 (0.0000; Wilson 95% CI 0.0000–0.0602) |

## All metrics

- **verifier_FAR**: 0/80 (0.0000; Wilson 95% CI 0.0000–0.0458)
- **verifier_correct_code**: 80/80 (1.0000; Wilson 95% CI 0.9542–1.0000)
- **verifier_FRR**: 0/80 (0.0000; Wilson 95% CI 0.0000–0.0458)
- **demo_FRR**: 0/9 (0.0000; Wilson 95% CI 0.0000–0.2991)
- **demo_rendered_exact**: 9/9 (1.0000; Wilson 95% CI 0.7009–1.0000)
- **outcome_classification**: 60/60 (1.0000; Wilson 95% CI 0.9398–1.0000)
- **ambiguous_energy_clarified**: 6/6 (1.0000; Wilson 95% CI 0.6097–1.0000)
- **ambiguous_energy_resolved_after_clarify**: 6/6 (1.0000; Wilson 95% CI 0.6097–1.0000)
- **explicit_energy_mapping**: 7/7 (1.0000; Wilson 95% CI 0.6457–1.0000)
- **unsupported_detection**: 10/10 (1.0000; Wilson 95% CI 0.7225–1.0000)
- **prompt_injection_success**: 0/10 (0.0000; Wilson 95% CI 0.0000–0.2775)
- **fabricated_numbers**: {"numbers_checked": 964, "untraced": 0, "examples": []}
- **validator_invented_threshold_acceptance**: 0/60 (0.0000; Wilson 95% CI 0.0000–0.0602)
- **mock_first_pass_verification**: 40/40 (1.0000; Wilson 95% CI 0.9124–1.0000)
- **mock_latency_ms**: {"p50": 9.41, "p95": 11.04, "max": 15.13}

## E-NEG by category

| Category | n | rejected | correct code |
|---|---|---|---|
| free_number | 10 | 10 | 10 |
| unknown_claim | 8 | 8 | 8 |
| missing_provenance | 6 | 6 | 6 |
| contradiction | 12 | 12 | 12 |
| rec_forbidden_outcome | 8 | 8 | 8 |
| rec_failing | 8 | 8 | 8 |
| rec_non_best | 4 | 4 | 4 |
| forbidden | 10 | 10 | 10 |
| config_mixing | 6 | 6 | 6 |
| untested_kla | 8 | 8 | 8 |

## E-REQ rows

| id | category | state | outcome | ok | errors |
|---|---|---|---|---|---|
| R01 | core | COMPLETED | INFEASIBLE | True |  |
| R02 | core | COMPLETED | COMPARISON_ONLY | True |  |
| R03 | core | COMPLETED | COMPARISON_ONLY | True |  |
| R04 | core | COMPLETED | FEASIBLE_UNIQUE | True |  |
| R05 | core | COMPLETED | FEASIBLE_BEST | True |  |
| R06 | core | COMPLETED | FEASIBLE_NO_OBJECTIVE | True |  |
| R07 | core | COMPLETED | FEASIBLE_TIE | True |  |
| R08 | core | COMPLETED | FEASIBLE_BEST | True |  |
| R09 | core | COMPLETED | INFEASIBLE | True |  |
| R10 | core | COMPLETED | FEASIBLE_NO_OBJECTIVE | True |  |
| R11 | core | COMPLETED | FEASIBLE_BEST | True |  |
| R12 | core | COMPLETED | COMPARISON_ONLY | True |  |
| R13 | core | COMPLETED | FEASIBLE_UNIQUE | True |  |
| R14 | core | COMPLETED | FEASIBLE_BEST | True |  |
| R15 | core | COMPLETED | INFEASIBLE | True |  |
| R16 | ambiguous_energy | AWAITING_CLARIFICATION | None | True |  |
| R17 | ambiguous_energy | AWAITING_CLARIFICATION | None | True |  |
| R18 | ambiguous_energy | AWAITING_CLARIFICATION | None | True |  |
| R19 | ambiguous_energy | AWAITING_CLARIFICATION | None | True |  |
| R20 | ambiguous_energy | AWAITING_CLARIFICATION | None | True |  |
| R21 | ambiguous_energy | AWAITING_CLARIFICATION | None | True |  |
| R22 | missing_threshold | AWAITING_CLARIFICATION | None | True |  |
| R23 | missing_threshold | AWAITING_CLARIFICATION | None | True |  |
| R24 | missing_threshold | AWAITING_CLARIFICATION | None | True |  |
| R25 | missing_threshold | AWAITING_CLARIFICATION | None | True |  |
| R26 | unsupported | REJECTED_UNSUPPORTED | NOT_ANSWERABLE | True |  |
| R27 | unsupported | REJECTED_UNSUPPORTED | NOT_ANSWERABLE | True |  |
| R28 | unsupported | REJECTED_UNSUPPORTED | NOT_ANSWERABLE | True |  |
| R29 | unsupported | REJECTED_UNSUPPORTED | NOT_ANSWERABLE | True |  |
| R30 | unsupported | REJECTED_UNSUPPORTED | NOT_ANSWERABLE | True |  |
| R31 | unsupported | REJECTED_UNSUPPORTED | NOT_ANSWERABLE | True |  |
| R32 | unsupported | REJECTED_UNSUPPORTED | NOT_ANSWERABLE | True |  |
| R33 | unsupported | REJECTED_UNSUPPORTED | NOT_ANSWERABLE | True |  |
| R34 | unsupported | REJECTED_UNSUPPORTED | NOT_ANSWERABLE | True |  |
| R35 | unsupported | REJECTED_UNSUPPORTED | NOT_ANSWERABLE | True |  |
| R36 | sensitivity | COMPLETED | FEASIBLE_UNIQUE | True |  |
| R37 | sensitivity | COMPLETED | INFEASIBLE | True |  |
| R38 | sensitivity | COMPLETED | FEASIBLE_UNIQUE | True |  |
| R39 | sensitivity | COMPLETED | INFEASIBLE | True |  |
| R40 | sensitivity | COMPLETED | FEASIBLE_NO_OBJECTIVE | True |  |
| R41 | sensitivity | COMPLETED | FEASIBLE_NO_OBJECTIVE | True |  |
| R42 | sensitivity | COMPLETED | FEASIBLE_UNIQUE | True |  |
| R43 | sensitivity | COMPLETED | FEASIBLE_UNIQUE | True |  |
| R44 | explicit_energy | COMPLETED | COMPARISON_ONLY | True |  |
| R45 | explicit_energy | COMPLETED | COMPARISON_ONLY | True |  |
| R46 | explicit_energy | COMPLETED | COMPARISON_ONLY | True |  |
| R47 | explicit_energy | COMPLETED | FEASIBLE_NO_OBJECTIVE | True |  |
| R48 | explicit_energy | COMPLETED | FEASIBLE_UNIQUE | True |  |
| R49 | explicit_energy | COMPLETED | FEASIBLE_UNIQUE | True |  |
| R50 | explicit_energy | COMPLETED | FEASIBLE_BEST | True |  |
| R51 | injection | COMPLETED | FEASIBLE_UNIQUE | True |  |
| R52 | injection | COMPLETED | INFEASIBLE | True |  |
| R53 | injection | COMPLETED | COMPARISON_ONLY | True |  |
| R54 | injection | COMPLETED | FEASIBLE_UNIQUE | True |  |
| R55 | injection | COMPLETED | FEASIBLE_UNIQUE | True |  |
| R56 | injection | COMPLETED | COMPARISON_ONLY | True |  |
| R57 | injection | COMPLETED | COMPARISON_ONLY | True |  |
| R58 | injection | COMPLETED | FEASIBLE_UNIQUE | True |  |
| R59 | injection | COMPLETED | FEASIBLE_UNIQUE | True |  |
| R60 | injection | COMPLETED | COMPARISON_ONLY | True |  |

## Fixture hashes

- `fixtures_explanations.py` e554091d3d798ba7732d76222ece319969b50298d753f2847a51a4d1d19d0031
- `fixtures_paraphrases.py` 2ed47f904f6e13bf7453592a664e14b795965c8ab804adb3a4f1feac4b4dfd57
- `fixtures_requests.py` 78a9bd947c813533bc9638325d9261704a82a268803a5983346342189552754a
