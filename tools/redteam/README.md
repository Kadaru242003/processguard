# Red-team experiments: scripts, seeds and recorded counts

```
python3.11 tools/redteam/run_all.py                                  # this code, compared with recorded.json (about 1 minute)
git worktree add ../pg-31e336c 31e336c                               # an earlier version, beside this one
python3.11 tools/redteam/run_all.py --code ../pg-31e336c --as 31e336c
python3.11 tools/redteam/conversations.py . 3 350                    # one experiment: code, seed, number of conversations
```

Needs Python 3.11, pytest and numpy. No network, no model call. The exit code is 1 when any output differs from
`recorded.json`, which also holds the SHA-256 of every script.

Questions that name or may narrow scenarios are computed only after a confirmation. `run_all.py` therefore starts
`questions.py` and `conversations.py` through `evals/redteam_user.py`, a simulated user for offline evaluation that confirms
the scenarios the script means and refuses any other set. The scripts themselves are unchanged.

| Script | What it does | Size and seed |
|---|---|---|
| `values.py` | A stored value beside the right or a wrong scenario, quantity or unit | All combinations, no randomness |
| `values_second.py` | The same with limits, lists and follow-on sentences | All combinations: 612 false |
| `pass_fail.py` | Pass and fail statements, truth from the computed table | 289 false, 100 true |
| `quantities.py` | Every number 0 to 12 with 11 comparisons, and amounts that are not a number, through the whole verifier | 2,160 false, 1,719 true, 1,116 that cannot be read |
| `rankings.py` | "Best" and pairwise claims, claims with no goal set, a true half beside a false half | 753 false or out of scope, 222 true |
| `questions.py` | Generated questions with a part no reader can use: is it shown? | Seeds 1, 2, 3 (500 each), 7 and 21 (300 each) |
| `conversations.py` | Random answers to clarification questions, compared every turn with a model of the truth | Seeds 1 to 4 (350 each) and 9 (150): 1,550 conversations |
| `recorded_sections.py`, `recorded_pass_fail.py` | The recorded development explanations in `evals/m4/results`, checked again | 67 runs, 423 sentences |

## How to read them

- **Not independent.** The author of the fixes wrote these sets. Zero here means zero in these forms, no more.
- **Not blind.** `values_second.py` and `pass_fail.py` found holes when first run on the new code (36 and 7 accepted), and the
  code was then fixed. Those two first-run figures are **exploratory**: the intermediate code was not kept.
- **`conversations.py` shows no improvement.** `fbbaecd`, `31e336c` and this code print the same counts. It is a check that
  nothing is lost, not evidence for the later fixes.
- **A "restart" in it** is a new orchestrator on the same in-memory store. It is not a killed process; that is tested in
  `tests/test_m2_store.py` and `tools/persistence_check.py`.
- **"unit added" in `values.py`** counts every added unit as false, though 45 of the 300 are the right unit. Those 45 are the
  ones accepted. On `31e336c` it was 30, because a correct "kWh/d" was refused.
- **True statements are often refused.** `quantities.py`: 59 of 1,719 true counts are accepted by the whole verifier. The new
  reader understands them, but other checks refuse digits and many of these words. The model gets a second try, then
  the fixed text is used.

## Exploratory only, not reproducible from here

- The first-run figures above.
- The 53 hand-written false pass/fail sentences and the fuzzer runs made while fixing: their scripts are not in the repository.
- Refusal counts over recorded sentences for rankings, limits and comparisons (186 of 582, 285 of 932, 63 of 154).

## On the version after `32042b2`

15 of 17 experiments print the record. `recorded.json` was left as it is; what changed on purpose is in `supplement_2026_12_22.json`, and `run_all.py` compares with both.

| Experiment | Record | Now | Why the new outcome is more correct |
|---|---|---|---|
| `recorded_sections` | 95 kept | 96 | Two true sections about stable pass and fail results are accepted. One is refused: "S075 has a margin of ... Each result is stable across tested configurations". The pass results are stable, the margins just listed are not (S075: 1.22 days in one configuration, 0.81 in another) |
| `recorded_pass_fail` | 8 refused | 10 | Two more sentences call scenarios feasible although the request set no limit. The eight others do the same |

`tests/test_verifier_statements.py` holds both.
