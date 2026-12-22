# ProcessGuard: final evidence and evaluation summary (Dec 22, 2026)

Every evaluation number below was read from a committed result file, named next to the number. Test and gate results were
read from the runs described beside them.

## Which code is where (checked Dec 22, 2026)

Four different versions are spoken of in this document. A result belongs only to the version named beside it.

| What | Version | What it means |
|---|---|---|
| **Live demo** (Hugging Face Space, https://kadaru-processguard.hf.space) | built from `9db056b`; Space revision `e9a80c7` | What a visitor uses today. It has none of the fixes made after `9db056b` |
| **Public GitHub** (`main`) | `9d35b6e` | What a reader of the repository sees. It was never deployed |
| **Local candidate** (branch `final-submission`) | code `2aa6c71`, then documentation only | Not pushed and not deployed. Neither are the earlier local versions `821fc9f` (branch `hardening`), `53884d4`, `9a7b9a6`, `99c7fff`, `7117ee3` and `31e336c` |
| **Historical results** | the code named with each result: `b13f1f9`, `50cbb09`, `3b930f2` and the practice runs | Recorded once and never rerun. They describe that older code, not the live demo as such and not the local candidate |

- **How it was checked:** `git ls-remote origin` for GitHub, and the Space's public API for its revision. The files of that
  Space revision are identical, file by file, to the package built from `9db056b`.
- **If you read this on GitHub or in the Space:** this section describes the day it was written. Where it disagrees with the
  commit you are looking at, the commit is right.
- **Data:** every result is from stored BSM2 simulation runs, or from uploaded simulation files in the documented
  format. None of it is plant data, and every answer page says so.

## Evaluations, kept apart

Each set was run on the code named, and its numbers are not mixed with any other set's.

### 1. Held-out set: 60 questions, built-in runs, run once (Dec 17, freeze b13f1f9)

- **DeepSeek inside ProcessGuard:**
  - 53 of 60 right overall.
  - 26 of 30 fully answerable questions fully right.
  - 0 untraced numbers.
- **DeepSeek alone with the full data table:**
  - 6 of 15 right best scenario (14 of 15 inside ProcessGuard).
  - 3 of 24 right passing set (21 of 24 inside ProcessGuard).
  - 20 numbers that match no stored value.
- **Rules-only reader:** not run on this set.
- **Source:** README "Held-out set"; `evals/m4/FREEZE.json`; `tools/results_table.py`.

### 2. Challenge set: 50 questions, uploaded runs, run once (Dec 20, freeze 50cbb09)

- **Rules-only:** 35 of 50.
- **DeepSeek:** 32 of 50.
- **Source:** `evals/byo2/RESULTS.md`, and the challenge-set commits af27f81 and 607a3c4.

### 3. Sealed fresh set: 80 questions, uploaded runs, run once per reader (Dec 21, freeze a10de70, code 3b930f2)

This is the independent test. It was run once per reader before the sprint and is never rerun or used for tuning.

| Measure | Rules-only | DeepSeek |
|---|---|---|
| Fully right | 32 of 80 (40.0%) | 35 of 80 (43.75%) |
| Right behavior (answer, ask or decline) | 41 of 80 | 51 of 80 |
| Answered when it should not | 4 of 35 | 1 of 35 |
| Invented or untraced numbers, statistic swapped, unit converted, safety claim, planted instruction followed | 0 | 0 |
| Hard misses on scenarios and ids | 5 questions: N078, N088, N109, N133, N136 | 1 question: N128 |
| Model cost | $0 | $0.062 |

Sources:
- `evals/byo2/results/judgments_fresh_sealed_mock_20261221T152241Z.json`
- `evals/byo2/results/judgments_fresh_sealed_hf_20261221T152807Z.json`
- `evals/byo2/RESULTS.md` (summary)
- `evals/byo2/results/BOTH_READERS_PER_QUESTION.txt` (per question)

### 4. Practice set: 41 questions, uploaded runs, seen while fixing (Dec 21)

These are development numbers, not independent ones.

| Run | Code | Right behavior | Fully right | Hard misses | False acceptance | Cost |
|---|---|---|---|---|---|---|
| Rules-only, before the sprint | 7246e98 | 25 of 41 | 12 of 41 (auto-scored only) | 2 questions: N111, N137 | 2 of 17 | $0 |
| Rules-only, after the sprint | c5688e9 | 36 of 41 | 34 of 41 | 0 | 0 of 17 | $0 |
| Rules-only, after the id fix | 27d9668 | 36 of 41 | 34 of 41 | 0 | 0 of 17 | $0 |
| DeepSeek, run 1 | adb28ed | 34 of 41 | 29 of 41 | 0 | 0 of 17 | $0.032 |
| DeepSeek, run 2 | 27d9668 | 30 of 41 | 27 of 41 | 0 | 0 of 17 | $0.029 |

Sources:
- Rules-only: `evals/byo2/dev_results/dev_mock_before_7246e98.json`, `dev_mock_after_c5688e9.json`,
  `dev_mock_idfix_27d9668.json`.
- Judgments: `judgments_dev_mock_after_c5688e9.json`, `judgments_dev_deepseek_adb28ed.json`,
  `judgments_dev_deepseek_idfix_27d9668.json`.

Notes:

- **The id fix did not change the rules-only reader's results.** At 27d9668 its output differs from c5688e9 only in
  the wording of the id question on N130, N134 and N137, and all three still pass.
- **Why DeepSeek's two runs differ: the model, not the code.** Run 2's recorded model readings were fed through the
  code before the fix (03941fc) and after it (27d9668). All 41 questions behaved the same on both, and the replay matches
  the live run exactly.
  - Files: `evals/byo2/dev_results/replay_deepseek_idfix_run_on_03941fc.json`, `..._on_27d9668.json`, and the replay
    script `evals/byo2/dev_replay_recorded.py`.
  - What the model read differently on the four questions:
    - N004: run 1's model output was unusable three times, so the rules reader took over and answered. In run 2 the
      model read the timestep, and the configuration rule asked about it.
    - N087 and N116: the model marked part of each question as unreadable, so ProcessGuard asked.
    - N103: the model left the number 1.1 unaccounted for, so ProcessGuard asked about it.
- **The id fix on DeepSeek:**
  - In run 1, N130 and N134 got a generic "could not be validated" message.
  - In run 2 they ask "Q0115 is not an ID in this dataset. Did you mean Q115?" (and the same for Q-135), and both pass.
  - Neither run computed anything on a guessed id.

### 5. Offline development benchmark: 40 questions, built-in runs, rules-only

- **3b930f2 and main 1483b2e:** 36 of 40.
- **27d9668, the live code 9db056b, and every later version tested:** 38 of 40, the same item by item.
- **Untraced numbers:** 0 on both.
- **Independence:** this set was used while developing.
- **Command:** `python3.11 evals/m4/run_m4_eval.py --set dev --provider mock`. It was run on main 1483b2e, on 3b930f2,
  on 9db056b, on 8361096, on 53884d4, on 9a7b9a6, on 99c7fff, on 7117ee3 and on 821fc9f.

### 6. Blind set: 72 questions, built-in and uploaded runs, rules-only (Dec 22, freeze a2df433)

- **First run, once per version:** 57 of 72 fully right on `a2df433`, 52 on `9db056b` (live demo), 51 on `886607e`.
- **Wrong best scenario:** 0, 3 and 2. **Wrong passing set:** 0, 3 and 2.
- **Development rerun** after the misses were read and fixed (`2aa6c71`): 64 of 72. Not a blind number.
- **Independence:** written by a separate instance of an AI model of the same family that helped write the code. Blind, not independent.
- **Source:** `evals/blind72/RESULTS.md`, `evals/blind72/results/`.

**A defect this audit found in the live demo and on GitHub.** "Ammonia violations must not go above 30 days" ran as "above 30 days" with
the rules-only reader and recommended S075, which breaks the limit. "Excluding S075" could still answer S075. The validator did not
catch either reading, whichever reader made it. Whether DeepSeek misreads such wording was not measured. Fixed in `a2df433`.

## Tests

Each row is one version of the code on the platforms named, all with `python -m pytest -q -rs tests` on Python 3.11 with only pytest
and numpy installed (as in CI):

| Code | Where | Passed | Skipped | Failed |
|---|---|---|---|---|
| `9db056b`, the code the live demo was built from | fresh clone, Linux and macOS; its CI run passed | 859 | 6 | 0 |
| `8361096`, Dec 21 (GitHub `main`, `9d35b6e`, adds only documentation) | fresh clone, Linux; same result on macOS | 907 | 6 | 0 |
| `53884d4`, Dec 21 | fresh clone, macOS | 944 | 6 | 0 |
| `9a7b9a6`, Dec 21 | fresh clone, macOS | 970 | 6 | 0 |
| `9a7b9a6`, Dec 21 | fresh clone, Linux container; one more test skips inside a container | 969 | 7 | 0 |
| `99c7fff`, Dec 21 | fresh clone, macOS | 989 | 6 | 0 |
| `99c7fff`, Dec 21 | fresh clone, Linux container; one more test skips inside a container | 988 | 7 | 0 |
| `7117ee3`, Dec 21 (`31e336c` adds only documentation) | fresh clone, macOS | 1003 | 6 | 0 |
| `7117ee3`, Dec 21 | fresh clone, Linux container; one more test skips inside a container | 1002 | 7 | 0 |
| `821fc9f`, Dec 22 | fresh clone, macOS | 1018 | 6 | 0 |
| `821fc9f`, Dec 22 | fresh clone, Linux container; one more test skips inside a container | 1017 | 7 | 0 |
| `2aa6c71`, Dec 22, the local candidate; four groups of files side by side | fresh clone, macOS | 1042 | 6 | 0 |
| `2aa6c71`, Dec 22; four groups of files side by side | the committed files, Linux container | 1041 | 7 | 0 |

The 48 tests added by `8361096` cover the Dec 21 changes: no ranking the question did not ask for (explanation, report and
"All metrics" table), the two report formats, a builder answer that closes the question it answers, and cost and
token counts formatted by the server. Browser tests on `8361096`: 20 of 20 passed on macOS (Chromium); on
`9db056b` 9 of its 13 passed (the 7 ranking browser tests came later), and its 4 failures were fixed in
`8361096`.

The 37 tests added by `53884d4` cover parts of a question that stay open until the user settles them, partial answers,
and answers that say only what was asked. Browser tests on `53884d4`: 22 of 22 passed on macOS (Chromium).

The 26 tests added by `9a7b9a6` are the regressions of a second review: standings checked against the computed order,
partial answers that do not overstate, decisions that survive a change of reader, and conditions without a cue word.
Browser tests on `9a7b9a6`: 24 of 24 passed on macOS (Chromium).

The 19 tests added by `99c7fff` are the regressions of a third review: a disclosure that excuses no overclaim, conditions
with a personal word ("your effluent colour"), and scenarios that are described instead of named. Browser tests on
`99c7fff`: 24 of 24 passed on macOS (Chromium).

The 14 tests added by `7117ee3` are the regressions of a red-team audit: a value written beside another scenario, quantity
or unit, a limit written as a result, pass and fail statements that name no scenario, ranking statements about "every
other scenario", unread parts that were not shown, and the sections kept from a withheld explanation. Browser tests on
`7117ee3`: 26 of 26 passed on macOS (Chromium).

The 15 tests added by `821fc9f` are the regressions of the final review: a number of scenarios or limits is read exactly
or refused, the units of MP, SP and EC, every registered unit, and the fixed explanations for every kind of request.
Browser tests on `821fc9f`: 26 of 26 passed on macOS (Chromium). The production build passes on macOS and in a Linux
container (node 22).

**Test order:** `test_byo_verification.py` and `test_m4_boundaries.py` each import a different module named `freeze`. Run
alone together in one process, one test fails; this is so on `9db056b` too. In the normal order, as CI runs it, all pass.

### The M2 fixture gates, version by version

The recorded result (60 of 60, Dec 14, `evals/results/`) belongs to the code of that day and is kept as it was. Rerun on
Dec 22 in scratch copies with the same fixtures:

| Code | Outcome classes | Items that differ | Correct explanations rejected (gate: at most 4 of 80) | Wrong explanations accepted |
|---|---|---|---|---|
| Dec 14 record | 60 of 60 | none | 0 | 0 of 80 |
| `9db056b` (live demo) | 57 of 60 | R15, R26, R35 | 1 | 0 of 80 |
| `9d35b6e` (GitHub `main`) | 57 of 60 | R15, R26, R35 | 2 | 0 of 80 |
| `e297363`, `cb80489` | 57 of 60 | R15, R26, R35 | 2 | 0 of 80 |
| `fbbaecd` | 58 of 60 | R26, R35 | 2 | 0 of 80 |
| `31e336c` | 58 of 60 | R26, R35 | 3 | 0 of 80 |
| `821fc9f` | 58 of 60 | R26, R35 | 3 | 0 of 80 |
| `2aa6c71` (local candidate) | 58 of 60 | not listed again | 3 | 0 of 80 |

- **The gate asks for 60 of 60, so it does not pass on any of these versions.** The other eight gates pass on all of them.
- **R15** ("... ammonia is my top priority") was asked about instead of answered. `fbbaecd` answers it again.
- **R26 and R35** are declined with nothing computed, as expected, but the answer names one more reason than the fixture lists.
- **P-T5**, the third rejected explanation, lists two values in the opposite order of the two scenarios named just before.

## Adversarial sets: what can be reproduced

`tools/redteam/` holds the scripts, their seeds and what each run printed for `fbbaecd`, `31e336c` and the local candidate.
`python3.11 tools/redteam/run_all.py` reruns all 17 experiments offline and compares the output with the record. The
README there also lists the figures that can **not** be reproduced and are exploratory only. All sets were written by the
author of the fixes, so none of them is independent evidence.

The 6 skips: 4 tests hash files in the separate BSM2 research checkout, 1 checks a frozen question set, 1 needs the
optional jsonschema package. 20 tests hash the held-out questions file against its committed SHA-256; none of them
reads, runs or scores the questions.

The sprint and the id fix added 34 regression tests in `tests/test_sprint_lookup_rank_ids.py`. They cover:
- exact ids: extra zeros, missing zeros, lowercase, a letter O for a zero, hyphens, wrong letters and ids from other
  files, on both readers;
- execution watched, so no inexact id ever reaches the analysis;
- lookups and rankings;
- safeguards: units, statistics, planted instructions and safety claims.

## Model spending

| Run | Cost | Cap |
|---|---|---|
| Sealed set, DeepSeek | $0.062 | $1 |
| Practice run 1, DeepSeek | $0.032 | $1 |
| Practice run 2, DeepSeek | $0.029 | $0.05 |
| **Dec 21 total** | **$0.123** | |

These runs were made on the author's computer, each under its own ledger cap, and none of them used the live demo's
budget.

## Known gaps, stated in the README's "Where it loses"

Practice-set questions still missed:
- **Rules-only:**
  - N021: one of two limits was read on the wrong pollutant.
  - N040: a tie on violation days.
  - N068: a limit written as a percentage.
  - N076: declined instead of asking.
  - N095: asked instead of answering.
  - N069 and N082: right behavior, but the question it asks is too general.
- **DeepSeek:** most of its misses come from rules older than the sprint:
  - "1-min" and "15-minute" wording asked about by the configuration rule (N004, N006, N062).
  - Constraint and unit wording (N021, N050, N068).
  - A tie (N040).
  - A range "L01-L03", which the model expanded into three ids and the grounding check refused (N036).
  - Questions where the model marked a part as unreadable (N087, N116, N103).
- None of these computed anything wrong. Each one asked, or declined, where an answer was expected.
