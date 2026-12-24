# ProcessGuard: final evidence and evaluation summary (Dec 22, 2026)

Every evaluation number below was read from a committed result file, named next to the number. Test and gate results were
read from the runs described beside them.

## Which code is where (checked Dec 24, 2026)

Four different versions are spoken of in this document. A result belongs only to the version named beside it.

| What | Version | What it means |
|---|---|---|
| **Live demo** (Hugging Face Space, https://kadaru-processguard.hf.space) | built from `b7b406e`; Space revision `7f171e5` (Dec 24, 04:49 UTC) | What a visitor uses today. Fixed rules only: `public_demo=true`, `model_mode=mock`, model `grammar-template-v1` |
| **Public GitHub** (`main`) | `37ec0c4`, the merge of pull request 1 (Dec 24, 05:12 UTC; its CI run passed) | The same files as `b7b406e`, so the same code as the live demo |
| **Local candidate** (after `37ec0c4`) | the corrections of the audit of Dec 24, branch `post-release-audit-fixes` | Not committed, not pushed and not deployed when this was written |
| **Earlier public versions** | `b6203e4` (Dec 22, Space revision `65b8bef`), `32042b2` (Dec 22, Space revision `ae986f6`; a live test with DeepSeek found four defects in it, [postmortem](DEEPSEEK_SMOKE_TEST_POSTMORTEM.md)), `9db056b` (live demo until Dec 22, Space revision `e9a80c7`), `9d35b6e` (GitHub `main` until Dec 22) | Named below where a result belongs to them |
| **Historical results** | the code named with each result: `b13f1f9`, `50cbb09`, `3b930f2` and the practice runs | Recorded once and never rerun. They describe that older code, not the live demo as it is today and not the local candidate |

- **How it was checked:** `git ls-remote origin` for GitHub, and the Space's public API for its revision. The 98 files of Space revision `7f171e5` are
  identical, file by file, to the package `deploy/hf-space/stage.sh` makes from `b7b406e` ([list](release/space_files.sha256)); `65b8bef` was compared with
  `b6203e4` the same way. Hugging Face adds a `.gitattributes` of its own.
- **Text further down that says "live demo" beside another commit** speaks of the day that result was recorded.
- **If you read this on GitHub or in the Space:** this section describes the day it was written. Where it disagrees with the
  commit you are looking at, the commit is right.
- **Data:** every result is from stored BSM2 simulation runs, or from uploaded simulation files in the documented
  format. None of it is plant data, and every answer page says so.

## Evaluations, kept apart

Each set was run on the code named, and its numbers are not mixed with any other set's.

### Status of the evaluation sets

**No genuinely unseen evaluation set exists today.** Every set has been run and its results read. A new claim about unseen questions would need
new questions, kept private until they are run.

**What is public:**
- **On public GitHub `main`, questions and answers:** the 60, the 50, the 80, the 40 development and the 41 practice questions, and since Dec 22, 2026 (`32042b2`) the 72 questions with their data.

| Set | State at its first run | Who wrote it | Used in development since? |
|---|---|---|---|
| Held-out, 60 (`evals/m4/dataset_heldout.json`) | Unseen; Dec 17, on `b13f1f9` | The AI assistant that also tuned the prompts | Yes: one miss led to a safeguard |
| Challenge, 50 (`evals/byo/questions.json`) | Frozen first; Dec 20, freeze `50cbb09` | C01 to C42: the author of ProcessGuard's code; C43 to C50: the project's owner (`evals/byo/METHOD.md`) | Not traced here; treat it as seen |
| Sealed, 80 (`evals/byo2/set/sealed.json`) | Sealed by hash; Dec 21, on `3b930f2` | Not documented | Yes: its misses set the goals of the Dec 21 work |
| Blind, 72 (`evals/blind72/questions.json`) | Unopened until the freeze commit; Dec 22, first run on `a2df433` | A separate AI instance, from a brief by the AI assistant that made the fixes | Yes: its misses were fixed, and 7 questions became regression tests |
| Development, 40, and practice, 41 | Seen while developing | Not covered here | Yes |

- **None is independent validation.** No outside party has evaluated this project.
- **Who wrote the 80 and who judged them are two different things.** No record says who wrote the questions. The judge is recorded: both judgment
  files name "Claude (Thread Claude), by reading each stored output after the single run". Claude judged 25 of the 80 rules-only answers and
  31 of the 80 DeepSeek answers, with a written entry for each; the scoring script settled the rest. No human or outside judge is recorded.
- **The brief for the 72** was written after its author had found the negation defect ("must not go above 30 days" read as "above"), so that
  author had an interest in the result. It asked for positive and negative phrasing and did not mention the defect.
- **Order of events:** it rests on this repository's commits and local logs. No outside party timestamped it.

### 1. Held-out set: 60 questions, built-in runs, run once (Dec 17, freeze b13f1f9)

Unseen at the time of that run, on code earlier than today's. Written by the AI assistant that also tuned the prompts.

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

### 3. Sealed set: 80 questions, uploaded runs, run once per reader (Dec 21, freeze a10de70, code 3b930f2)

Sealed by hash and run once per reader, on a version earlier than today's. Who wrote the questions is not documented; the answers that needed reading were judged by Claude, an AI model, for
both readers ([details](#status-of-the-evaluation-sets)). Its results were then used in
development: the misses set the goals of the Dec 21 sprint, which worked on the practice set below. It has not been rerun.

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

These are development numbers. Their judgment files do not record who judged the answers.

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

- **First run, once per version:** 57 of 72 fully right on `a2df433`, before the fixes that followed, 52 on `9db056b` (live demo), 51 on `886607e`.
- **Wrong best scenario:** 0, 3 and 2. **Wrong passing set:** 0, 3 and 2.
- **Development rerun** after the misses were read and fixed (`2aa6c71`): 64 of 72. Not a blind number.
- **Authorship:** a separate instance of an AI model of the same family that helped write the code, working from a brief by an interested
  author ([status of the sets](#status-of-the-evaluation-sets)). Not independent.
- **No longer unseen:** the misses informed later development, so no later score on this set is evidence about new questions.
- **Source:** `evals/blind72/RESULTS.md`, `evals/blind72/results/`.

**A defect this audit found in the live demo and on GitHub.** "Ammonia violations must not go above 30 days" ran as "above 30 days" with
the rules-only reader and recommended S075, which breaks the limit. "Excluding S075" could still answer S075. The validator did not
catch either reading, whichever reader made it. Whether DeepSeek misreads such wording was not measured. Fixed in `a2df433`.

**A second defect, found after that audit, in every version up to `2aa6c71`.** "Ammonia violations under a month, lowest aeration energy" has no
digit, and every word in it is known. No limit was read, no check noticed, and the answer recommended S075, which has 342 violation days,
without a word about the month. Reproduced with the rules-only reader on `9db056b` (live demo code), `9d35b6e` (GitHub) and `2aa6c71`. The
validator had the same gap for both readers; whether DeepSeek leaves such a limit unread was not measured. Now each mention of a quantity
must be used by a limit, a goal, a lookup or a question, or the part is asked about (`unused_quantities` in `processguard/completeness.py`).

**The first version of that fix had its own gap, found in review.** It let one limit account for its quantity everywhere, so "ammonia violations at
most 35 days, lowest aeration energy, and no ammonia violations at all" ran with the 35 days only (so do all the versions above). A limit now accounts only for the
place it was read from. A second mention is a limit of its own, a question, or, when it is only background or set aside ("ignore ammonia otherwise"), quoted.

- **How it was measured:** two sets of generated phrasings, written by the author of the fix and used while fixing, so they show the gap is closed for
  these forms, not for all wording. In both, an answer that quotes the condition as unused counts as "without it".
  - One limit, 1,015 phrasings: 254 ran without it on `2aa6c71`, 0 now. 315 ran with it, as before; 700 are asked about (446 before).
  - Two limits on one quantity, 435 phrasings: 105 ran without the second on `2aa6c71`, 0 now. 135 ran with both, as before; 300 are asked about (195 before).
- **What it cost:** two of the project's own test questions that used to run are now asked about. One of them had been running with its limit
  dropped ("an ammonia limit of 40 violation days"), the other answered only the first of two goals. Two explanation sentences, sent as if
  they were questions, are asked about too. The other results below did not change.

**A page that could get stuck.** After an answer or a confirmation, the server could close the page's event stream before its worker had started, on a busy
machine. The page then kept saying "waiting for your answer" until it was reloaded; no result was wrong. Found when a browser test failed under load. The code of the
live demo (`9db056b`) has the same gap. The stream now ends only when no work is queued or running for that analysis.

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
| `2aa6c71`, Dec 22; four groups of files side by side | fresh clone, macOS | 1042 | 6 | 0 |
| `2aa6c71`, Dec 22; four groups of files side by side | the committed files, Linux container | 1041 | 7 | 0 |
| `32042b2` (measured before it was committed), Dec 22; four groups; its CI run passed | working folder, macOS | 1173 | 6 | 0 |
| The same; one more test skips inside a container | the same files, Linux containers (arm64, and x86-64 under emulation) | 1172 | 7 | 0 |
| The version after `32042b2`, Dec 22, before it was committed; four groups | working folder, macOS | 1284 | 6 | 0 |
| The same; one more test skips inside a container | the same files, Linux containers (arm64, and x86-64 under emulation) | 1283 | 7 | 0 |
| `37ec0c4` (same files as `b7b406e`), Dec 24; Python 3.14; its CI run passed | the committed files, macOS | 1489 | 5 | 0 |
| The version after `37ec0c4` (audit of Dec 24), before it was committed; seven groups | working folder, macOS, Python 3.11 | 2131 | 6 | 0 |
| The same | working folder, macOS, Python 3.14 | 2132 | 5 | 0 |

The last version adds tests for the audit of Dec 24 (`test_condition_fidelity.py`, `test_server_hardening.py`, `test_template_explanations.py`, more in
`test_verify_bundle.py`, `web/e2e/audit.spec.ts`, `web/e2e/tour.spec.ts`). Browser tests: 74 of 74 on macOS (Chromium). The offline evaluations with the rules-only reader: M2 gates
8 of 9, 38 of the 40 development questions and the practice set as on `37ec0c4`; the 72 give 65, was 64 (B29 is answered, was asked about). It was not run in a Linux container, with another browser or with a live model.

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

The 131 tests added after `2aa6c71`: 11 for conditions that no limit uses (`tests/test_unused_quantities.py`; one of them runs 168 phrasings),
4 for the event stream (`tests/test_event_stream.py`) and 116 for the release check (`tests/test_publish_check.py`). Browser tests on that version: 26 of 26 passed on macOS (Chromium).

The 111 tests added after `32042b2` replay and widen what the live DeepSeek test found: negated upper limits (`test_negated_limits.py`), statements about
several configurations and who may be called best, and no pass without a limit (`test_stability_claims.py`, `test_verifier_statements.py`), which configuration a value belongs to (`test_config_scope_values.py`), who wrote each section (`test_section_attribution.py`), calls, tokens, cost and the call limit (`test_call_accounting.py`), and
the ten recorded scenarios (`test_live_replay.py`). One older test changed: when every section is refused, fixed text is now shown and named as such, where nothing was shown before. Another now expects "under $0.0001" where a tiny cost read "$0.0000".
Browser tests on that version: 26 of 26 passed on macOS (Chromium).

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
| `2aa6c71` | 58 of 60 | not listed again | 3 | 0 of 80 |
| `32042b2` | 58 of 60 | R26, R35 | 3 | 0 of 80 |
| The version after it (local candidate) | 58 of 60 | R26, R35 | 4 (P-BE8, P-T5, P-P4, P-N8) | 0 of 80 |

- **The gate asks for 60 of 60, so it does not pass on any of these versions.** The other eight gates pass on all of them.
- **R15** ("... ammonia is my top priority") was asked about instead of answered. `fbbaecd` answers it again.
- **R26 and R35** are declined with nothing computed, as expected, but the answer names one more reason than the fixture lists.
- **P-N8**, the fourth, is "In every tested configuration, S100 satisfies the ammonia constraint" with the value of one configuration behind it. The pass is true everywhere, the number is not. Refused on purpose.
- **P-T5**, the third rejected explanation, lists two values in the opposite order of the two scenarios named just before.

## Adversarial sets: what can be reproduced

`tools/redteam/` holds the scripts, their seeds and what each run printed for `fbbaecd`, `31e336c` and the local candidate.
`python3.11 tools/redteam/run_all.py` reruns all 17 experiments offline and compares the output with the record. On the version after `32042b2`, 15 of 17
print the record. `recorded_sections` keeps 96 of 281 recorded model sections (record: 95) and `recorded_pass_fail` refuses 10 of 423 sentences (record: 8). The record was not changed; `tools/redteam/supplement_2026_12_22.json` gives the reasons
and `tests/test_verifier_statements.py` holds them. The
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
| Live smoke test, Dec 22: 10 scenarios, 18 model calls | about $0.0045, estimated from incomplete usage records; billing not confirmed | not part of the total above |

All but the last of these runs were made on the author's computer, each under its own ledger cap, and none of those used the live demo's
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
