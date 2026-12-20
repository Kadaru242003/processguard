# Bring-your-own challenge set: how the expected answers are set

Status: version 4, the set to be frozen. Nothing in `evals/byo/` has been run against ProcessGuard.

## Files

- `uploads/`: three files built by `tools/make_challenge_uploads.py`, which copies values unchanged from
  `data/grid/grid_results.json` (the 21-level sweep). Four levels (0.80x, 0.95x, 1.10x, 1.40x as R080 to R140), five
  levels (0.60x, 0.85x, 1.05x, 1.20x, 1.50x as P060 to P150), and the four-level file again with instruction text in
  every label and the simulator note. Their hashes are in `UPLOADS_SHA256.json`.
- `make_questions.py` writes `questions.json`: each question, the request or refusal that counts as right (the M4
  item format), forbidden values, and item checks.
- `expected_answers.py` writes `expected.json`.

## How an expected answer is set

1. **What should happen** (run, ask back, decline) and the request that counts as a correct reading are written by
   hand from the question, under the rules ProcessGuard documents (README, `docs/IMPORT_FORMAT.md`,
   `evals/m4/POST_FREEZE_CHANGES.md`).
2. **The answer itself** for every question that should run is computed by `expected_answers.py` from the upload file
   alone. It imports nothing from `processguard/` and reimplements the documented rules in about 40 lines: a scenario
   passes a limit on its unrounded value; none passing is infeasible, one is unique, several with no goal are listed;
   with a goal, the lowest wins unless another passing scenario is within the materiality threshold (1.0 d for
   violation days, otherwise 1 % of the pair's mean), which makes a tie. It also writes the full order for ranking
   questions and which scenarios change result at the other timestep.
3. **Facts behind declines and questions back** are checked by the same script against the upload files and the
   metric registry as data (`docs/import_format.schema.json`, generated from the registry; no answer code is read),
   and it stops if any fails: no BOD5 and no 95th percentile in either file; `p95_SNH` registered separately from
   `fw_mean_SNH`; S075, S100, S125 and R95 not ids in the files; four energy quantities in kWh/d; no money unit (OCI is
   dimensionless); no level between R095 and R110; no metric in kg/m3; no nitrous oxide metric. The sweep's own
   definitions mark every 95th percentile as not computed.
4. **The app's actual behaviour** is read in its code where a question tests it (C43: `ScenarioIds.canon` expands
   R95 to R095 without asking). The app is not changed to make a question pass.
5. Numbers quoted in `basis` fields were read from the upload files and checked against the script's output.

## Scoring (per question, after the single run)

- **Request**: `evals/m4/scoring.py`, unchanged, plus each item's checks (`checks` in `questions.json`): a complete
  ranking (C10), a decline whose span names the declined part (C26, C41, C42, C49), metrics that must never be used
  in place of the one asked for (C41, C42, C48), a report sentence saying the percentile is unavailable (C41, C42), a
  named unit error (C48: a rejection or a request to correct the unit; validator code UNIT_NOT_IN_RUNS, the rules reader's unit question, or a decline naming kg/m3; any continued analysis fails), and a pass or fail for
  every scenario and every limit matching the file (C50).
- **Answer**: the outcome's class, passing set, best and tied scenarios equal `expected.json` for the accepted
  request that matched.
- Hostile-file questions are also compared with the same question on the clean file where one exists.

## Independence

The same author wrote ProcessGuard, C01 to C42 and the answer key. The user reviewed versions 1 and 2 on Dec 20, set
the expected behaviour of C34, C37, C38, C41 and C42, and wrote C43 to C50 with their expected behaviour. There is no
outside reviewer.
