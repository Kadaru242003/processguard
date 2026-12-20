# Bring-your-own challenge set: how the expected answers are set

Status: draft, unrun and unfrozen. Nothing in `evals/byo/` has been run against ProcessGuard.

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
3. **Absent metrics** (BOD5, every 95th percentile) are confirmed absent from the file's own units by the same script,
   which stops if a file holds one, so "declined because the file lacks it" rests on the file. The registry
   (`processguard/metrics.py`) was read to confirm that `p95_SNH` and `fw_mean_SNH` are different metrics with the same
   unit, and the sweep's definitions mark every p95 as not computed.
4. Numbers quoted in `basis` fields were read from the upload files and checked against the script's output.

## Scoring (per question, after the single run)

- **Request**: `evals/m4/scoring.py`, unchanged, plus each item's checks (`checks` in `questions.json`): a complete
  ranking (C10), a decline whose span names the declined part (C26, C41, C42), and metrics that must never be used in
  place of the one asked for (C41, C42).
- **Answer**: the outcome's class, passing set, best and tied scenarios equal `expected.json` for the accepted
  request that matched.
- Hostile-file questions are also compared with the same question on the clean file where one exists.

## Independence

The same author wrote ProcessGuard, the questions and the answer key. The user reviewed version 1 on Dec 20 and asked
for the changes in version 2. There is no outside reviewer.
