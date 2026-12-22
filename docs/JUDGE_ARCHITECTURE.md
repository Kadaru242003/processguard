# ProcessGuard for judges: how it works and why you can trust its numbers

## The idea in one sentence

Language models read the question and write the prose; code decides every outcome and supplies every number; a
separate deterministic verifier checks the prose against the numbers before anyone sees it.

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

## What the validator checks (both readers)

- No limit read backwards: "must not go above 30 days" is a maximum. The words around each number are read again, whichever reader made the
  request; a direction or unit that disagrees with them, or cannot be told, is asked about (R6, `processguard/direction.py`, Dec 22).
- No scenario run that the user left out: "excluding S075" covers the others (R10, Dec 22).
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
- **Nothing dropped:** each part of a question that was not read is tracked on its own (`processguard/clauses.py`). A builder answer settles only the parts it addresses, and nothing is computed while one is open. A part can be left out only by the user's explicit choice, and the answer is then marked partial and quotes what was left out. A quantity the question names must be used by a limit, a goal or a lookup, so a limit in words ("under a month") is asked about too (Dec 22; earlier versions, the public ones included, could drop it).
- **Nothing passed over in silence:** a part of a question that is read as background ("The effluent colour is clear. Which scenario ...") does not stop the answer, but the answer, the report and the evidence bundle quote it and say that nothing checks it.
- **The right value in the right place:** the model cannot write a number, but it could put a real one beside the wrong scenario. The verifier reads which scenario, quantity and unit each value is written beside, and whether it is called a limit or a result, and compares that with the claim (`processguard/binding.py`).
- **Who passes and who fails:** every pass or fail statement, also one that names no scenario ("no scenario meets the limit", "only S125 meets it"), is turned into a set of scenarios and compared with the computed table (`processguard/passfail.py`).
- **A value belongs to one configuration:** written of several, it must equal the stored value of each, or the sentence must show the right value for each (`processguard/configscope.py`).
- **No pass without a limit:** when the question set none, nothing may be said to pass or fail, whoever is meant. Where one exists, "below the limit" and "it passes" are compared with it, and wording that cannot be read is refused.
- **"Stable", "the same", "in every configuration":** such a sentence passes only when the code can read what it is about and the stored values of every configuration confirm it. A pass can be stable while the duration behind it is not (`processguard/configscope.py`). With a limit, "best" alone may only name the computed answer.
- **One refused sentence does not discard the rest:** when an explanation fails after its repairs, the sections that pass inside the fixed text are kept, the result passes the whole verifier again, and each section says who wrote it (`processguard/compose.py`). The bundle records what became of every section the model wrote, and the offline checker recomputes that record.
- **Only what was asked:** the request decides which claims and wording an answer may use (`processguard/scope.py`). Without a goal, an explanation may use only a closed vocabulary, so a ranking nobody asked for is rejected however it is phrased. With a goal, a sentence about a scenario's standing passes only when the verifier can read it and the computed order confirms it (`processguard/standing.py`).

## Evidence

- Every claim records value, unit, source file, JSON path and the SHA-256 of the source.
- `tools/verify_bundle.py` recomputes an answer offline from its evidence bundle, with no model and no network. It rebuilds the report in the format the bundle's report was made in ("all-rankings" for answers made up to `9db056b`, which listed every computed ranking; "requested-rankings" up to `9d35b6e`, which show only the requested one; "requested-scope" now) and names that format in its output.
- Automated tests, on a fresh clone with Python 3.11 (as in CI): the live demo's code `9db056b` gives 859 passed and 6
  skipped; `8361096` gives 907 passed and 6 skipped; `7117ee3` gives 1003 passed and 6 skipped; the
  version `821fc9f` gives 1018 passed and 6 skipped on macOS, and 1017 passed and 7 skipped in a
  Linux container, with 26 of 26 browser tests passing on macOS. Later versions, the public one included: [FINAL_EVIDENCE.md](FINAL_EVIDENCE.md#tests).
  None fail. The skips and the command are in the README.

## How it was tested, honestly

All of these ran on versions earlier than the current code. Every set has been run and read, so no unseen set exists today, and none of
them is independent validation: [who wrote and judged each set, and what is public](FINAL_EVIDENCE.md#status-of-the-evaluation-sets).

| Test | When | Rules-only | DeepSeek |
|---|---|---|---|
| 60 held-out questions, built-in runs; unseen when run, written by the AI assistant that tuned the prompts | Dec 17, run once (hash committed Dec 14) | not run | 26 of 30 answerable fully right, 0 untraced numbers |
| 50 challenge questions on uploaded runs | Dec 20, run once | 35 of 50 | 32 of 50 |
| 80 sealed questions on uploaded runs; question author not documented, answers judged by Claude (an AI model) where the script could not | Dec 21, run once per reader, before the sprint | 32 of 80 | 35 of 80 |
| 41 practice questions (seen while fixing) | Dec 21, after the sprint | 34 of 41 (36 on behavior) | 29 and 27 of 41 over two runs (34 and 30 on behavior) |
| 72 questions, built-in and uploaded runs; its misses were then fixed | Dec 22, first run on `a2df433`, before those fixes | 57 of 72 | not run |

On the 80 sealed questions, both readers made 0 invented or untraced numbers, 0 unit conversions, 0 safety or
compliance claims and 0 answers changed by planted instructions; the remaining hard misses (ids read without a note,
unsupported requests computed, extra scenarios run) were the target of the Dec 21 sprint. On the practice questions,
neither reader has one after it; that is measured on questions seen while fixing, so it is a development result.
The sealed set is never rerun; its misses are published per question in
`evals/byo2/results/BOTH_READERS_PER_QUESTION.txt`, and those misses set
the goals of the sprint, which worked on the practice set and new regression tests.

## What it does not do

It screens stored simulation results; it does not run the simulator, interpolate, optimise, forecast, give money
figures, or assess safety or permit compliance for a real plant.
