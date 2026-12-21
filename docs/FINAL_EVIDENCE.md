# ProcessGuard: final evidence and evaluation summary (Dec 21, 2026)

Every number below was read from a committed result file. That file is named next to the number.

## Where things stand

- **Code:** branch sprint-lri. The final code commit is 27d9668 (the exact-id fix). The commits after it add only
  results and documents. The commit before the id fix is tagged `checkpoint-03941fc`.
- **Local only:** nothing is pushed, published or deployed.
- **Live demo:** https://kadaru-processguard.hf.space runs main 1483b2e (Dec 19). The upload page, lookups, two-way
  rankings and the exact-id question reach it only with a push and redeploy, which needs your yes. The README says this
  near the top.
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
- **Why DeepSeek's two runs differ: the model, not the code.** I fed run 2's recorded model readings through the code
  before the fix (03941fc) and after it (27d9668). All 41 questions behaved the same on both, and the replay matches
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

- **3b930f2 and main:** 36 of 40.
- **27d9668:** 38 of 40.
- **Untraced numbers:** 0 on both.
- **Independence:** this set was used while developing.
- **Command:** `python3.11 evals/m4/run_m4_eval.py --set dev --provider mock`. I ran it on 8019e6a (main 1483b2e),
  3b930f2 and the final code.

## Tests

On the final code, `python3.11 -m pytest tests` gives:
- 840 passed, 5 skipped.
- 20 failed, in `test_m4_eval_gate.py`, `test_m4_review2_fixes.py` and `test_m4_review_fixes.py`. They open the
  held-out set and its probe evidence, which are not in this repository. They fail the same way on main 1483b2e in the
  same environment. The README's "Run it" note says 4 tests skip without the research checkout. That was not what
  happened in this environment, so check it on your Mac before publishing.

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

These runs used your Hugging Face token on your Mac, each with its own ledger cap. They count toward the $300 overall
cap, and none of them used the live demo's budget.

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

## The six checks you asked for

1. **Numbers match committed results:** every figure in the README, the architecture page, the video script and this
   summary was compared with the result files named above.
2. **Both DeepSeek practice runs are disclosed:** in the README, the architecture page, this summary and the script's
   "What not to say".
3. **Sealed results are kept apart:** the sealed 80 have their own table everywhere, marked "run once, before the
   sprint". The practice numbers are always marked "seen while fixing".
4. **No simulation called plant data:** every page and the script say simulation results. One README sentence about
   the general problem was reworded from "plant data" to "plant simulation results".
5. **No capability claimed beyond the live demo:** the README and the architecture page now say which three features
   reach the live demo only with the redeploy. The video is recorded locally on the final code, so it does not depend
   on the redeploy.
6. **No demo question that fails:** every question in the recording plan was run on the final code and gave the result
   written there. The video uses the rules reader, which gives the same result on every take. No question in the
   video depends on DeepSeek's reading.
