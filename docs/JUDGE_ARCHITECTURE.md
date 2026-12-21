# ProcessGuard for judges: how it works and why you can trust its numbers

## The idea in one sentence

Language models read the question and write the prose; code decides every outcome and supplies every number; an
independent verifier checks the prose against the numbers before anyone sees it.

## The pipeline

```
question
  -> 1 Interpret   a model (DeepSeek) or the offline rules reader turns words into a structured request
  -> 2 Validate    code: rules R1 to R13, the same for both readers
  -> 3 Compute     code: a deterministic planner and tools read the stored simulation results
  -> 4 Decide      code: feasibility, rankings, ties, sensitivity; every value frozen as a claim with its source
  -> 5 Explain     a model (or a template) writes prose that may only refer to claims
  -> 6 Verify      code: every number and outcome word must match a claim, or a deterministic report is shown
answer, every number clickable back to file, JSON path and SHA-256
```

## What the validator guarantees (both readers)

- No invented thresholds: every limit must appear in the user's words (R2, R3).
- No silent substitution of scenarios: the run covers exactly the scenarios the user named (R10).
- No silent rewriting of scenario ids: a token like `k100`, `L1`, `K0075`, `LO3`, `Q0115` or `Q-135` gets the question
  "Q0115 is not an ID in this dataset. Did you mean Q115?", and nothing is computed until the user confirms an id
  (R13, added Dec 21). A model that guesses the id anyway gets the same question, never a run. An id with no safe match
  (`R115`, or an id from another file) is declined with the list of ids the data holds and a request for the right one.
- No substituted statistics: a 95th percentile is never answered with a mean; a median or peak is declined (R11).
- No unit conversion: a limit in hours, MWh/d or mg/m3 is asked about, never converted (R6).
- No answers beyond the data: unsimulated settings, forecasts, money, gases, pathogens, weather-specific or seasonal
  results are declined by name (R12).
- One policy for every outcome: decline before ask, ask before a partial answer (R12, completeness).

## Lookups and rankings (Dec 21)

A shared step after either reader (`processguard/question.py`) reads three things from the question itself, so the
rules-only reader and DeepSeek reach the same verdict:

- **Lookups:** any metric the file holds, named in plain words (flow-weighted means, 95th percentiles, sludge and
  methane production, pumping, mixing, heating, external carbon, violation days, events and percentages), for
  exactly the scenarios named. A named metric the file lacks declines the whole request.
- **Rankings:** "rank by", "lowest", "fewest", "wins on", "better on", "highest first", "the fewest and the most".
  Every ranked metric is lower-is-better; the report states the direction and lists the full order. Two candidate
  metrics, or a pollutant with no statistic ("the least ammonia"), get a specific question instead of a guess.
- **Exact ids:** as above; the user's confirmation in the structured builder answers it.

## Evidence

- Every claim records value, unit, source file, JSON path and the SHA-256 of the source.
- `tools/verify_bundle.py` recomputes an answer offline from its evidence bundle, with no model and no network.
- 840 automated tests pass on the final code. 20 more, in three evaluation-gate files, read files kept outside this
  repository (the held-out set and its probe evidence) and fail without them; they fail the same way on main 1483b2e.

## How it was tested, honestly

| Test | When | Rules-only | DeepSeek |
|---|---|---|---|
| 60 held-out questions, built-in runs | Dec 14, run once | not run | 26 of 30 answerable fully right, 0 untraced numbers |
| 50 challenge questions on uploaded runs | Dec 20, run once | 35 of 50 | 32 of 50 |
| 80 sealed fresh questions on uploaded runs | Dec 21, run once, before the sprint | 32 of 80 | 35 of 80 |
| 41 practice questions (seen while fixing) | Dec 21, after the sprint | 34 of 41 (36 on behavior) | 29 and 27 of 41 over two runs (34 and 30 on behavior) |

On the 80 sealed questions, both readers made 0 invented or untraced numbers, 0 unit conversions, 0 safety or
compliance claims and 0 answers changed by planted instructions; the remaining hard misses (ids read without a note,
unsupported requests computed, extra scenarios run) were the target of the Dec 21 sprint. On the practice questions,
neither reader has one after it; that is measured on questions seen while fixing, so it is not an independent result.
The sealed set is never rerun; its misses are published per question in
`evals/byo2/results/BOTH_READERS_PER_QUESTION.txt`, and the sprint was developed only on the practice set and new
regression tests.

## Live demo version

The live demo runs main 1483b2e (Dec 19). Uploads, lookups, two-way rankings and the exact-id question are in this
repository (branch sprint-lri) and reach the live demo with its next redeploy.

## What it does not do

It screens stored simulation results; it does not run the simulator, interpolate, optimise, forecast, give money
figures, or assess safety or permit compliance for a real plant.
