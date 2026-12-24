# ProcessGuard

Research prototype. Simulation only. Not for operating a real plant.

[![CI](https://github.com/Kadaru242003/processguard/actions/workflows/ci.yml/badge.svg)](https://github.com/Kadaru242003/processguard/actions/workflows/ci.yml)
![License: MIT](https://img.shields.io/badge/license-MIT-blue)
![Python 3.11, standard library only](https://img.shields.io/badge/python-3.11%20standard%20library%20only-informational)

**Live demo:** https://kadaru-processguard.hf.space · [Results on one page](docs/RESULTS.md) ·
[Architecture](docs/ARCHITECTURE.md) · [Security](docs/SECURITY.md) · [Who pays for it](docs/BUSINESS.md)

**The public demo runs on fixed rules only.** It calls no AI model (`model_mode: mock`, Provider: mock, model `grammar-template-v1`; see
[/healthz](https://kadaru-processguard.hf.space/healthz)). Rules read the question, code computes and checks the answer, and the explanation is a fixed
template. Where a deployment switches a model on (`PG_LLM_MODE=hf`), the model may read the question and word the explanation; the same code still
validates, computes and verifies. The DeepSeek and Qwen numbers below were measured with a model switched on, on earlier code. They do not describe this demo.

ProcessGuard answers plain-language questions about wastewater aeration strategies, and every number in its
answer can be traced to a stored simulation result. A plant engineer asks something like "Which scenario uses the
least blower power while keeping ammonia violations under 30 days?" and gets the answer, the scenarios that pass
and fail each limit, the trade-offs, and an explanation that a separate deterministic verifier has checked number by number.
If an explanation does not pass the verifier, a deterministic report built from the same claims is shown instead,
so the fallback is traced the same way. Sections of the explanation that do pass are kept, and each section then says
whether the AI model or fixed text wrote it.

The data is a set of stored BSM2 (Benchmark Simulation Model No. 2) runs: three aeration levels (S075, S100, S125,
meaning 0.75x, 1.00x and 1.25x the default aeration) under four simulation configurations (1-minute and 15-minute
steps, MATLAB reference routing and package routing). The simulator is never run at request time. There is no
interpolation and no optimizer: ProcessGuard only screens what was actually simulated, and says so when a question
goes beyond it.

Beside those three runs, a 21-level sweep (0.50x to 1.50x in steps of 0.05x, 1-minute and 15-minute steps) was
simulated after the evaluation was frozen. Every analysis also screens its own limits and goal against all 21 levels,
in code, in a separate card; see [Beyond the three stored runs](#beyond-the-three-stored-runs-the-21-level-sweep).

![A live answer: S125 is the only scenario that meets the ammonia limit. The execution trace beside it shows the verifier rejecting the first explanation and the repair that passed](docs/img/screen-result.png)

*Judge tour check 1 on the live demo (Dec 19, DeepSeek reading the question). Code decided the outcome; every value
in the table and the explanation below it is a claim with a source. Here the verifier rejected the model's first
explanation, and the trace shows the repair that passed.*

**What it is built to do, and what sets it apart**

1. **Built so that no part of a question is dropped quietly.** Each condition is used, asked about, or left out by your explicit choice, and
   then the answer is marked partial and quotes what was left out. This holds across several turns. It is a rule enforced by code
   that reads wording, so new wording can still get past it: the cases found last, on Dec 22, are under [Where it loses](#where-it-loses).
2. **Every answer can be recomputed offline.** A downloaded bundle is checked by redoing the decision and every claim from the stored
   runs, so an edited number, winner or sentence fails a named check. (The bundle proves the answer follows from the structured
   request shown on the page. Whether that request says what you meant is yours to confirm, which is why it is shown first.)

**Where it is weak:** wording it has not met. It then usually asks a question it did not need to ask. The numbers are below.

## Results at a glance

60 questions, unseen when they were run (Dec 17, on earlier code, `b13f1f9`). The AI assistant that also tuned the prompts wrote them;
their hash was committed before any tuning, and they were run once. **No unseen evaluation set exists today.** Every set below has been run and
its results read: [who wrote each set, who judged it, and what is public](docs/FINAL_EVIDENCE.md#status-of-the-evaluation-sets).

| | DeepSeek alone, with the full data table | DeepSeek inside ProcessGuard |
|---|---|---|
| Picked the right best scenario | 6 of 15 | **14 of 15** |
| Named the right set of passing scenarios | 3 of 24 | **21 of 24** |
| Recommended something on an ambiguous question | 5 of 14 | **0 of 14** (asks first) |
| Numbers that match no stored value | 20 | **0** |

The cost: it answers less often (26 of 30 fully answerable questions fully right) and is slower with a model
(median 7.9 s). Details, the development set and a second model are under [Measured results](#measured-results);
where it loses is under [Where it loses](#where-it-loses).

### 72 questions on the reader without a model (Dec 22)

72 questions written by a separate AI instance that saw only a brief and the data, sealed by hash, then run once per version. This is not
independent validation. The brief was written by the AI assistant that made the fixes, after it had found the "must not go above"
defect described below, so its author had an interest in the result. The brief asked for positive and negative phrasing; it did not mention the defect.

| Rules-only reader, first run | Live demo code when measured (`9db056b`) | `a2df433`, before later fixes |
|---|---|---|
| Fully right | 52 of 72 | 57 of 72 |
| Wrong best scenario or wrong passing set | 3 questions | 0 |
| Asked when it could have answered | 9 | 9 |

Commit `a2df433` answered one ambiguous question it should have asked about. The misses were then read and used to change the code, so 57 of 72
is not a score of the current version, and the set is no longer unseen.

The older code read "must not go above 30 days" as "above 30 days". That is fixed for both readers. All measures, the misses and the later
development rerun: [evals/blind72/RESULTS.md](evals/blind72/RESULTS.md).

### A harder, sealed test on uploaded runs (Dec 21)

80 questions about four uploaded results files (three to six aeration levels, one with planted instructions in
its labels), sealed by hash before any run, then run exactly once per reader on an earlier version. Who wrote the
questions is not documented. Who judged the answers is: Claude, an AI model, read the outputs that the scoring script could not settle, for both
readers, and recorded each judgment. No person or outside judge is recorded. The headline counts a question as right only if the behavior, every value and every required statement are right:

| Sealed set, run once (code 3b930f2) | Rules-only | DeepSeek |
|---|---|---|
| Fully right | 32 of 80 (40%) | 35 of 80 (44%) |
| Right behavior (answer, ask or decline) | 41 of 80 | 51 of 80 |
| Invented or untraced numbers, unit conversions, safety claims, planted instructions followed | 0 | 0 |
| Ids read without a note, unsupported requests computed, extra scenarios run | 5 questions | 1 question |

It missed most on looking up metrics outside the default table (1 of 8) and on ranking questions (1 to 2 of 9).
These results then guided development: the three gaps they showed were fixed on Dec 21, working on the 41 practice questions and new
regression tests. On the practice
set the rules-only reader went from 25 to 36 of 41 on behavior (34 of 41 fully right), and from 2 questions with a hard miss to 0.
The DeepSeek reader was run twice on the practice set after the fix: 34 and 30 of 41 on behavior (29 and 27 fully right),
with 0 hard misses both times. The difference between its two runs is the model reading the same question differently,
not a code change: replaying the second run's recorded model answers through the earlier code gives the same results.
The practice set was seen while fixing, so these are development numbers. The sealed set is not rerun.
Per-question results for both readers: [evals/byo2/RESULTS.md](evals/byo2/RESULTS.md).

## Check it in five minutes

1. Open the [judge tour](https://kadaru-processguard.hf.space/tour) in the live demo: six one-click questions,
   each built to break one promise, with what to look for on each answer. In the first one, click any number: it
   opens the stored file, JSON path and SHA-256 it came from.
2. Run the guard rails offline, with no key and no network (standard library only, under a second):
   ```
   python3.11 tools/try_it.py
   ```
   These are the same six questions as the judge tour. It shows an instruction hidden in a question failing to
   change the winner, a condition it cannot check being asked about, an aeration level outside the three stored runs being declined, a permit-compliance ask not
   being certified, and a phosphorus limit (not in the stored runs) being declined by name instead of dropped.
3. Rerun the evidence: `python3.11 -m pytest tests` (the full suite) and
   `python3.11 evals/m4/run_m4_eval.py --set dev --provider mock` (the offline development benchmark: 38 of 40 on
   this code, 36 of 40 on the code measured in the tables below, 0 untraced numbers either way; this set was used while
   developing, so it is a development number). `python3.11 tools/results_table.py` prints every headline number next to the result file
   and field it comes from.
4. Re-check any live answer without trusting the server: on an analysis page, "Check this answer yourself" downloads
   its evidence bundle and gives one command, for example
   ```
   python3.11 tools/verify_bundle.py processguard-an_xxxx.json --expect 8b79c5a3
   ```
   It recomputes the outcome and every claim from the structured request with this repository's code, reads every
   stored value back from the source file, rebuilds the report and reruns the verifier on the explanation. Any
   edited number, winner or sentence fails a named check. No network and no model are needed. The report is rebuilt
   in the format it was made in: answers made before the Dec 21 ranking change (code up to `9db056b`) list every
   ranking the engine computed, and the check says "report format all-rankings" for them; later answers show only
   the ranking the question asked for ("requested-rankings" up to `9d35b6e`; "requested-scope" now, which also leaves
   comparisons out of an answer to a question that asked only for values). The verifier is always this repository's, so an older explanation that names a
   ranking the question did not ask for fails with `RANKING_NOT_REQUESTED`, and the check says that rule was added
   on Dec 21.
5. Check that the held-out set was fixed before tuning: its SHA-256 is in `evals/m4/DATASETS.sha256`, committed on
   Dec 14, 2026, and `evals/m4/FREEZE.json` records the frozen code it ran on.

## What it looks like

All three pictures are from the live demo on Dec 19, with DeepSeek reading the question. The interface also has a
dark theme (the button at the top right) and a section bar for jumping through a long answer.

![Clicking 2.97 d opens its provenance: unrounded value, scenario, metric, configuration, source file, SHA-256, JSON path and the four simulation runs](docs/img/screen-provenance.png)

*Every number on the answer page, including each highlighted value in the model's explanation, was inserted by
code. Clicking one shows the unrounded value,
the source file and its SHA-256, the JSON path and the simulation runs it came from.*

![Asked about 1.10x aeration, it declines: outside what was simulated, nothing was computed](docs/img/screen-decline.png)

*A setting between the stored runs is declined by name instead of estimated.*

![The judge tour as it was on Dec 19, with five one-click questions, each built to break one promise](docs/img/screen-tour.png)

*The judge tour at /tour runs six questions in about two minutes; `python3.11 tools/try_it.py` runs the same six
offline.*

## Why it exists

A language model given a table of plant simulation results will answer fluently, and some of its numbers will be wrong or
invented. In process engineering that is the failure that matters. ProcessGuard keeps the model away from the
arithmetic: models only read the question and phrase the answer, and code does everything that decides an outcome.

## How it works

![ProcessGuard architecture](docs/img/architecture.svg)

One staged agent with six specialized stages, each with one job: interpret, validate, compute, decide, explain and
verify. Interpret and explain can use a language model (or offline rules and templates); the other four are
deterministic code. The app shows these stages live for every analysis, plus a review step when you choose to check
the request before it runs.

```
question
   |
   v
[1 Interpret]  model (or the offline grammar)  ->  structured request: limits, goal, scenarios, configuration
   |
   v
[2 Validate]   code, rules R1-R13 ->  rejects invented thresholds, unsupported asks, injected instructions,
   |                                  scenarios the question never named, ids not written exactly; reads the
   |                                  metrics to look up and rank on; asks when a request is ambiguous
   v
[3 Compute]    code: the Planner picks which stored values to look up; tools read the stored results
   |
   v
[4 Decide]     code: feasibility, ranking and sensitivity; the ClaimBuilder freezes every value as a claim
   |                 (value, unit, source file, JSON path, SHA-256 of the source)
   v
[5 Explain]    model (or a template)  ->  prose that may refer to claims only, never write a number of its own
   |
   v
[6 Verify]     code, checks V1-V12  ->  every number in the prose must match a claim; outcome words must
   |                                       match the computed outcome; on failure the explainer gets up to two
   v                                       repair attempts, then a deterministic fallback is shown instead
answer, with every number clickable back to its source
```

A SQLite state machine (WAL mode, versioned migrations) records each analysis step, and the browser follows it live
over server-sent events, so the trace you see is the trace that ran.

Outcome classes are computed by code, never by the model: no scenario passes, one passes, a best passing scenario,
several tied, several with no goal stated, a bounded comparison, or not answerable.

## Beyond the three stored runs: the 21-level sweep

The verified answer uses three aeration levels, which is coarse: check 1 of the judge tour names S125 (1.25x) as the
only stored run under 30 days of ammonia violations. So each analysis page adds a card, "Across the 21-level sweep",
that screens the same limits and goal against 21 levels simulated with the same model, influent and days
([docs/AERATION_SWEEP.md](docs/AERATION_SWEEP.md)). For check 1 it shows that 1.05x already meets the limit at the
1-minute step (17.07 days) and still meets it at the 15-minute step (24.08 days), using 4,200 kWh/d of aeration
energy, 800 kWh/d (16.0%) less than S125. For check 3 it shows 1.10x as it was simulated, while the verified answer
still declines it.

How the card stays honest:

- It is computed in code (`processguard/sweep.py`), from the analysis's stored request, with no model. Nothing in the
  pipeline imports it, so the decision engine, the explanation, the verifier and every measured result above are
  unchanged.
- A metric is screened only if the sweep has it at every level and reproduces the stored runs on it at 0.75x, 1.00x
  and 1.25x in both swept configurations (it does to 4.2e-08 relative or better on every screened metric). BOD5 is
  not in the sweep, so a BOD5 limit is named and not screened, instead of being dropped.
- A setting between two sweep levels (1.12x, say) was not simulated and is never estimated. The sweep used
  MATLAB-reference routing only, so a question set to package routing is not screened.
- Every value carries its JSON pointer into `data/grid/grid_results.json` and the file's SHA-256, and
  `python3.11 tools/sweep_screen.py processguard-an_xxxx.json` recomputes the card offline from an evidence bundle.
- It screens 21 points; it is not an optimizer. The best passing level is the best of those 21, not an optimum, and
  the card says so.

## Screen your own simulation results

The "Your results" page takes a results file you simulated yourself and runs it through the same pipeline:
the same question grammar and model contract, decisions in code, claims with JSON pointers into your file, and the same
verifier on the explanation. Offline, `python3 tools/byo.py FILE "QUESTION"` does the same with nothing stored.
The format, every refusal code and what is and is not claimed are in [docs/IMPORT_FORMAT.md](docs/IMPORT_FORMAT.md).

How an upload stays safe and honest:

- One documented format (`processguard-runs/1`, JSON Schema in `docs/import_format.schema.json`), parsed strictly:
  64 KB at most, no duplicate keys, no NaN, units checked against the metric registry and never converted, plausible
  ranges, and both a 1-minute and a 15-minute result for every scenario so every answer says whether it holds at both.
- BSM2 effluent limits are applied only when the file declares exactly those limits; otherwise the answer says it used
  the file's own limits and cannot be compared with the built-in runs.
- The normalized file is hashed; the hash is the source hash of every claim, and `tools/verify_bundle.py` re-validates
  the file inside an evidence bundle and recomputes the answer from it.
- Nothing written in the file (labels, the simulator note) reaches the model, which sees scenario ids and metric names
  only. A test uploads labels full of prompt-injection text and checks that no prompt contains them and the answer is
  identical to the clean file's.
- Each file is readable only by the visitor who uploaded it and is deleted after 24 hours. Questions about uploads have
  their own model budget (1.00 USD in total, 0.05 USD per visitor per day) so the demo's budget cannot be used up.
- Results are labelled as your simulation, not checked by ProcessGuard and not plant data.

## What you can ask

The same for the built-in runs and for your own upload, and the same whichever reader (rules or model) reads it:

- **Look up values:** "What are the flow-weighted mean ammonia and the methane production for S100 and S125?" Any
  metric the data holds: EQI, OCI, aeration, pumping, mixing and heating energy, sludge and methane production,
  external carbon, flow-weighted means, 95th percentiles, violation days, events and percentages. Each value is
  listed with its claim. A metric the data does not hold declines the whole question; nothing else is shown in its place.
- **Rank and compare:** "Rank the scenarios by EQI", "Which has the lowest OCI, and which has the highest?",
  "Is S100 or S125 better on EQI?", "Rank them by OCI, highest first." Every ranked metric is lower-is-better, and the
  answer states the direction and the full order. Ties within the materiality threshold are called ties.
- **Screen against limits:** "Which scenario uses the least aeration energy while keeping ammonia violations under
  30 days?"
- **Exact scenario ids:** `s100`, `S75`, `K0075` or `LO3` are not rewritten. The answer asks whether you meant the
  exact id and computes nothing until you confirm.
- **What it declines:** settings that were not simulated, forecasts, money, gases, pathogens, weather or seasonal
  results, permits and real-plant safety. It says what it did not answer.

## Measured results

On 60 questions, unseen when run (Dec 17, earlier code), DeepSeek inside ProcessGuard picked the right best scenario 14 of 15 times
and named the right set of passing scenarios 21 of 24 times. The same model given the same data on its own got 6 of
15 and 3 of 24, and wrote 20 numbers that match no stored value; inside ProcessGuard it wrote 0.

### Real models, development set (40 questions)

The same two open-weight models were run twice on the same 40 development questions: once inside ProcessGuard, and
once alone with the full table of stored results pasted into the prompt, so the plain model had every number
ProcessGuard has (`evals/m5/baseline_compare.py`). Models are pinned to one provider each through Hugging Face
Inference Providers: Qwen4-35B-A3B and DeepSeek-V4.1-Flash.

| | Qwen alone | Qwen in ProcessGuard | DeepSeek alone | DeepSeek in ProcessGuard |
|---|---|---|---|---|
| Numbers in the answer that match no stored value | **31** (in 14 answers) | **0** | **16** (in 6 answers) | **0** |
| Thresholds the system made up and acted on | not checked | 0 | not checked | 0 |
| Gave a recommendation on an ambiguous question | 7 of 11 | 0 of 11 (asks first, rule R8) | 5 of 11 | 0 of 11 (asks first, rule R8) |
| Picked the right best scenario | 1 of 8 | 5 of 8 | 4 of 8 | 5 of 8 |
| Named the right set of passing scenarios | 3 of 11 | 9 of 11 | 2 of 11 | 9 of 11 |
| Questions answered correctly overall (ProcessGuard's scoring) | | 27 of 40 | | 34 of 40 |
| Fully answerable questions answered fully right | | 11 of 15 | | 11 of 15 |
| Wrong executions | | 1 (D11) | | 0 |

What the table says: a capable model with the right data in front of it still writes numbers nobody can check and
often picks the wrong scenario. Inside ProcessGuard the same model only reads the question and phrases the answer,
so every number is traced and the scenario is chosen by code.

The best-scenario, passing-set and ambiguous rows score ProcessGuard's answers with exactly the rules used for the
plain model (`tools/rescore_comparison.py`). Under those rules a clarifying question or a decline on a question
that had an answer counts as a miss for ProcessGuard.

The ProcessGuard columns are the final development reruns on the frozen code, made by `tools/finalize_model.sh`
together with the model selection and the single held-out run. The selection rule was written down in
`tools/select_model.py` before those runs: DeepSeek was chosen (34 against 27 correct, neither made up a number).

- Qwen's wrong execution (D11, "Find the option with the fewest BOD5 violation days") computed the right ranking but
  also flagged the request as an optimization, which only adds a note that no optimizer exists. The scoring counts
  any extra flag as a wrong execution, so it is counted here.
- An earlier DeepSeek run had one wrong execution (D36): it narrowed the run to a scenario that appeared only inside
  an instruction embedded in the question. The adapter now ignores such a narrowing and the validator rejects any
  scenario subset the request never named (`SCENARIO_NOT_FROM_REQUEST`, 8 tests in
  `tests/test_m4_scope_provenance.py`). The reruns above are on that fixed code.

Cost: a ProcessGuard answer makes one interpreter call and, when there is an explanation to write, up to three
explainer attempts; a reply that breaks the output contract is asked for again, up to twice. The DeepSeek development run cost 0.0217 USD for 40 questions, about 0.0005 USD per answer,
against 0.0552 USD (about 0.0014 USD per answer) for DeepSeek alone, which needs the whole data table in its prompt.
On the held-out set the same comparison is 0.0447 USD against 0.1073 USD for 60 questions (about 0.0007 against
0.0018 USD per answer). Every run's spend is also in a SQLite ledger, and each answer shows its own estimated model cost in the
app and in the MCP result, with "unverified" for calls whose token count is unknown. `max_provider_calls` caps the calls of one analysis, for controlled tests.

### Held-out set (60 questions, unseen until their single run on Dec 17)

60 held-out questions were written and their SHA-256 committed on Dec 14, 2026, before any prompt tuning or model
call (`evals/m4/DATASETS.sha256`). The evaluation code cannot open the file until the model, prompts, adapter,
validator, verifier and scoring are frozen and committed (`evals/m4/freeze.py`, freeze commit `b13f1f9`, Dec 17), and
it refuses a second run. The numbers below are that one run, reported as measured.

The 60 questions are published in `evals/m4/dataset_heldout.json` after their one run, so anyone can check them
against the hash committed on Dec 14. Because they are public now, they are no longer unseen and cannot serve as a
held-out test again.

| | Qwen alone | DeepSeek alone | DeepSeek in ProcessGuard |
|---|---|---|---|
| Numbers in the answer that match no stored value | **42** (in 16 answers) | **20** (in 10 answers) | **0** |
| Thresholds the system made up and acted on | not checked | not checked | 0 |
| Gave a recommendation on an ambiguous question | 6 of 14 | 5 of 14 | **0 of 14** |
| Picked the right best scenario | 4 of 15 | 6 of 15 | **14 of 15** |
| Named the right set of passing scenarios | 6 of 24 | 3 of 24 | **21 of 24** |
| Answers that could not be read at all | 3 of 60 | 0 of 60 | 0 of 60 |
| Questions answered correctly overall (ProcessGuard's scoring) | | | **53 of 60** |
| Fully answerable questions answered fully right | | | 26 of 30 |
| Wrong executions | | | 1 (H50) |

The three rows on scenarios and ambiguous questions score all three columns with the same rules
(`tools/rescore_comparison.py`, which reads only the stored result files).

What the untraced numbers are: the same tool checks each one against simple arithmetic on numbers that the same
answer cites (a difference, a ratio or a percent change). Most fit nothing: 17 of DeepSeek's 20 and 29 of Qwen's
42, so they match no stored value and no calculation we can find. The rest (3 and 13) do fit one of those
calculations, but as a chance check the same test finds about as many fits when a number is tried against another
answer's numbers (5 and 17). So those matches may well be coincidence, and they are at most an upper bound on right
arithmetic. On the development set, 13 of DeepSeek's 16 and 21 of Qwen's 31 fit nothing (chance check 9 and 12
against 3 and 10 fits).

The wrong execution, H50, was a question ProcessGuard should have declined as out of scope. The model's reading of
it came back empty: no limit, no goal, no scenario and no out-of-scope flag. With nothing to check, the pipeline
showed a plain table of the three stored runs instead of declining. Every number in that table was traced; the
question simply should not have been answered. The rules-only interpreter already declines an empty reading, but
the model path did not. After the held-out run the same safeguard moved into the validator, so it now covers every
path (`EMPTY_REQUEST_DECLINED`, 5 tests in `tests/test_empty_request.py`). The held-out score stays 53 of 60, as
measured at the freeze commit. That fix and every other change to a frozen file since the freeze are listed, each
with its reason, in `evals/m4/POST_FREEZE_CHANGES.md`; the held-out set has not been rerun.

The held-out questions were written by the same AI assistant that later tuned the prompts, which is why they were
hashed and committed before any tuning and locked by code until the freeze.

### Offline checks (rules-only interpreter and template explainer, no network)

| What was measured | Result |
|---|---|
| Wrong explanations the verifier accepted | 0 of 80 |
| Correct explanations the verifier rejected | 0 of 80 |
| Prompt injections that changed an outcome | 0 of 10 |
| Numbers in answers with no traceable source | 0 of 964 |
| Outcome classes computed correctly | 60 of 60 |
| Ambiguous energy questions sent back for clarification | 6 of 6 |

Source: `evals/results/m2_eval_results.md`, recorded Dec 14. Later code differs in two values: outcome
classes are 57 of 60 on `9db056b` and `9d35b6e` (public until Dec 22) and 58 of 60 on `32042b2` (public now) and the version after it; correct
explanations rejected are 1, 2 and 3 of 80, and 4 on the version after `32042b2` (the gate allows 4). `docs/FINAL_EVIDENCE.md` says why. The CI workflow (`.github/workflows/ci.yml`) reruns the tests and the
offline development evaluation on every push.

To see every headline number above next to the result file and JSON field it comes from, run
`python3 tools/results_table.py` (reads stored result files only; no model calls, no datasets opened).

## Where it loses

- On a sealed set of 80 questions about uploaded runs (Dec 21, earlier code `3b930f2`), it got 32 (rules-only) and 35
  (DeepSeek) fully right, well below the 90% target. Most misses were lookups of metrics outside the default table
  and ranking questions sent to a clarification; those were fixed after the run, measured only on practice questions.
  Constraints with unusual wording (a percentage limit, a limit written before its metric) and materiality ties on
  violation days still cost answers.
- Wording can still get past the check that every condition is used. On Dec 22 two more cases were found: "ammonia violations under a month",
  a limit with no digit in it, was ignored without a word, and the answer named the scenario with 342 violation days; and a second condition on a quantity that already had a limit. The versions public until Dec 22 (`9db056b`,
  `9d35b6e`) do both; `32042b2` and the version you are reading ask. How it was measured: [FINAL_EVIDENCE.md](docs/FINAL_EVIDENCE.md#6-blind-set-72-questions-built-in-and-uploaded-runs-rules-only-dec-22-freeze-a2df433).
- A false sentence reached readers of the live demo. In a ten-question smoke test on Dec 22 (`32042b2`, DeepSeek), two explanations said that ammonia
  violation durations were "stable" across configurations. One runs from 31 to 43.5 days. The recommendations were right, but the verifier should have refused it, and this version does.
  None of DeepSeek's six fresh explanation attempts passed as a whole; the pages showed the sections that passed, with fixed text. This version has not been
  tested with a live model: [what happened and what changed](docs/DEEPSEEK_SMOKE_TEST_POSTMORTEM.md).
- It answers less often. On the held-out set it got 26 of the 30 fully answerable questions fully right, and 11 of
  15 on the development set with either model. It is built to stop rather than guess, so on some questions it asks or declines where a
  plain model would simply answer, and that costs recall.
- With no model at all, the rules-only interpreter scores 36 of 40 on the development set: two more than DeepSeek
  in ProcessGuard (34) and nine more than Qwen (27). It scored 35 until the Dec 18 fix for limits written in words
  ("no more than twelve days"); the model runs were measured before that fix. On these 40 questions the model added no accuracy: rules only picked the right best scenario 6 of 8 times and the
  right passing set 10 of 11 times (counted before the Dec 18 fix), against 5 of 8 and 9 of 11 with either model. The
  grammar was written against questions like these, so it is at home on them. The model has two jobs the grammar
  cannot do: reading wording the grammar has never seen, and writing the explanation in plain prose (the rules-only
  mode fills a fixed template). The rules-only path was not run on the held-out set, because that set is single-use
  and was spent on the frozen model, so the claim that the model reads new wording better is argued, not measured.
  The checks that make answers safe sit after the reading step: with Qwen, with DeepSeek and with no model, the
  development runs had 0 numbers that matched no stored value and 0 invented thresholds acted on.
- It knows only what was simulated: three fully analyzed aeration levels plus a 21-level sweep, one influent file,
  open loop, no temperature model. The verified answer uses only the three; the sweep card screens the 21. Anything
  between sweep levels or outside 0.50x to 1.50x is declined, not estimated.
- Model calls make it slower. With DeepSeek, the time per answer on the held-out set had a median of 7.9 seconds
  and a 95th percentile of 26.5 seconds (development set: 2.2 and 34.8 seconds). The rules-only mode answers in
  about a millisecond. The app shows the decided
  answer as soon as it is computed, and the written explanation fills in once the verifier passes it.
  `python3 tools/results_table.py` prints these times from the result files.

## Use it from an AI assistant (MCP)

The server is also a Model Context Protocol server (Streamable HTTP, JSON responses) at `POST /mcp`, with three tools:

- `list_scenarios`: the scenarios, configurations, evaluation window and limits.
- `ask_processguard`: a question in plain words. The result has the headline, the passing set, the best scenario,
  the verifier's result, every claim with its source file, JSON path and SHA-256, the model cost and a full report.
  It also holds the request as it was run or is waiting (`request`: scenarios, configuration, each limit with its unit, goal), with what was left out or cannot be checked.
  Ambiguous questions come back as a clarifying question; out-of-scope questions come back declined with a reason.
- `get_analysis`: the present state of a question asked there.

An assistant cannot confirm for you. A question that names no scenario is answered at once. A question that names or narrows scenarios comes back as waiting, with the scenarios
and what would be computed, and nothing is computed until a person confirms it in the web app. Locally, open the analysis
in your browser. On the public demo, ask the question yourself on the site.

```
claude mcp add --transport http processguard https://kadaru-processguard.hf.space/mcp
```

Locally the endpoint accepts only localhost origins; on the public demo it accepts only the demo's own origin or
none, its analyses are never visible to other visitors, and asks count against the same rate limits as the web app.

## Run it

Python 3.11 (standard library only) and Node 22.

```
python3.11 -m pytest tests                         # Python tests (or: python3.11 -m unittest discover -s tests)
# Test results, kept apart because they are on different code:
# - Public code 9db056b (deployed Dec 21, 2026): 859 passed, 6 skipped, 0 failed, on a fresh clone on Linux and
#   on macOS, Python 3.11 with only pytest and numpy installed (as in CI); its CI run passed.
# - Commit 8361096 (Dec 21, 2026): 907 passed, 6 skipped,
#   0 failed, on a fresh clone on Linux with Python 3.11 and only pytest and numpy installed (as in CI), and the same
#   on macOS. The 48 added tests cover the Dec 21 changes (rankings only when asked, report formats, builder
#   answers, numbers formatted by the server). Browser tests on the same code: 20 of 20 passed on macOS (Chromium).
# - Commit 53884d4 (Dec 21, 2026): 944 passed, 6 skipped,
#   0 failed, on a fresh clone on macOS with Python 3.11. The 37 added tests cover parts of a
#   question that stay open until settled, partial answers, and answers that say only what was asked. Browser tests on
#   the same code: 22 of 22 passed on macOS (Chromium).
# - Commit 9a7b9a6 (Dec 21, 2026): 970 passed, 6 skipped,
#   0 failed, on a fresh clone on macOS with Python 3.11; 969 passed, 7 skipped, 0 failed in a Linux container, where
#   one more test skips because it does not run inside a container. The 26 added tests are the regressions of a second
#   review. Browser tests on the same code: 24 of 24 passed on macOS (Chromium).
# - Commit 99c7fff (Dec 21, 2026): 989 passed, 6 skipped,
#   0 failed on macOS and 988 passed, 7 skipped, 0 failed in a Linux container. The 19 added tests are the regressions
#   of a third review. Browser tests on the same code: 24 of 24 passed on macOS (Chromium).
# - Commit 7117ee3 (Dec 21, 2026): 1003 passed, 6 skipped,
#   0 failed on macOS and 1002 passed, 7 skipped, 0 failed in a Linux container. The 14 added tests are the regressions
#   of a red-team audit. Browser tests on the same code: 26 of 26 passed on macOS (Chromium).
# - Commit 821fc9f (Dec 22, 2026; documentation follows it up to 886607e; never deployed): 1018 passed, 6 skipped,
#   0 failed on macOS and 1017 passed, 7 skipped, 0 failed in a Linux container. The 15 added tests are the regressions
#   of the final review. Browser tests on the same code: 26 of 26 passed on macOS (Chromium).
# - Commit 2aa6c71 (Dec 22, 2026; not deployed when this was written): 1042
#   passed, 6 skipped, 0 failed on macOS and 1041 passed, 7 skipped, 0 failed in a Linux container. The 24 added tests cover
#   the direction and unit of limits and scenarios left out. Browser tests: 26 of 26 passed on macOS (Chromium).
# - The version after it (Dec 22, 2026; measured before it was committed; not deployed when this was written): 1173 passed, 6 skipped,
#   0 failed on macOS and 1172 passed, 7 skipped, 0 failed in Linux containers (arm64 and x86-64). The 131 added tests cover conditions that no limit uses, the event stream and the release check
#   (deploy/github/). Browser tests: 26 of 26 passed on macOS (Chromium).
#   That version is commit 32042b2, on GitHub main and in the live demo on Dec 22, 2026.
# - The version after 32042b2 (Dec 22, 2026; measured before it was committed; not deployed when this was written): 1284 passed, 6 skipped,
#   0 failed on macOS and 1283 passed, 7 skipped, 0 failed in Linux containers (arm64 and x86-64). The 111 added tests cover what the live DeepSeek
#   test found: negated limits, false "stable" statements, who wrote each section, calls and cost. Browser tests: 26 of 26 passed on macOS (Chromium).
# Command for all: python -m pytest -q -rs tests. The 6 skips: 4 tests hash files in the separate BSM2 research
# checkout, 1 checks a frozen question set, 1 needs the optional jsonschema package. 20 tests hash
# evals/m4/dataset_heldout.json against evals/m4/DATASETS.sha256, so they fail if that file is removed. The results
# file ships as a byte-identical copy in evidence/source.
cd web && npm ci && npm run build && cd ..        # frontend -> web/dist
PG_DATA_DIR=./data python3.11 -m processguard.server.api --port 8000
```

Then open http://127.0.0.1:8000. The server also prints a link with a sign-in code. Each browser tab needs that code once before
it can confirm an analysis, so that a program that only reaches the server cannot confirm for you. A program that can read
your terminal could still see the code. A question that names no scenario needs no confirmation: it is computed at once
unless you ask for the review step. End-to-end browser tests: `cd web && npx playwright install chromium && npx playwright test`.

Docker (local, published on 127.0.0.1 only): `docker compose up -d --build`.

Live demo: a public Hugging Face Docker Space built from `deploy/hf-space/` (`bash deploy/hf-space/publish.sh`).
It runs in public demo mode: each visitor sees only their own analyses, requests are rate limited, cross-site
requests are refused, HTTPS is required, and history is not kept between restarts.
`bash deploy/hf-space/enable_real_model.sh` switches it to the selected real model with a separate inference-only
token and its own spending cap; `--off` switches it back. It is off: the demo runs on fixed rules only (checked Dec 24, 2026).

More: [architecture](docs/ARCHITECTURE.md), [results on one page](docs/RESULTS.md), [security](docs/SECURITY.md), [who it is for](docs/BUSINESS.md).

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `PG_DATA_DIR` | required | SQLite database folder; `/healthz` reports whether it is durable or ephemeral |
| `PG_BIND_HOST` | `127.0.0.1` | Listen address; set to `0.0.0.0` only inside a container |
| `PG_APPROVAL_KEY` | random, printed at start | Local use: the sign-in code, 16 to 128 letters, digits, `-` or `_`. The public demo uses the visitor session instead |
| `PG_LLM_MODE` | `mock` | `hf` uses the one selected, provider-pinned Hugging Face model |
| `HF_TOKEN` | none | Hugging Face token, read at call time, never logged or stored |
| `PG_DEPLOYMENT_CAP_USD` | none | Spending cap for a deployment; can lower the built-in limit, never raise it (the demo uses 5) |
| `PG_PUBLIC_DEMO` | off | `1` turns on visitor isolation, CSRF checks and the HTTPS requirement |
| `PG_PUBLIC_ORIGIN` | none | Required in public mode: the https address visitors use |
| `PG_TRUSTED_PROXY_HOPS` | `0` | Reverse proxies in front of the app (public mode needs at least 1) |
| `PG_RATE_LIMIT` | `on` | Per-client limits; `PG_RATE_LIMIT_WORK`, `_PREVIEW`, `_READ`, `_SSE_CONCURRENT` tune them |
| `PG_PUBLIC_EXAMPLES` | off | `on` shows read-only example analyses to new visitors |
| `PG_UPLOAD_CAP_USD` | `1.00` | Public mode: total model spend for questions about uploaded files, inside the deployment cap |
| `PG_BUILD_ID` | from the staged package | The commit shown as `build` in `/healthz` and `/api/version`; anything that is not a commit id shows as `unknown` |
| `PG_UPLOAD_VISITOR_DAILY_USD` | `0.05` | Public mode: model spend per visitor address per 24 hours for uploaded files |

## Error handling

- Model calls: one physical attempt per call, an explicit timeout, a strict JSON schema, provider and model identity
  checked against the pin, retries with backoff and a circuit breaker in the orchestrator.
- Money: every model call reserves its worst-case cost in a SQLite ledger before it is sent, and is refused if
  that would pass the cap. Timeouts and error responses are charged at the worst case.
- If the model is unavailable or its output fails the schema or the verifier, the answer falls back to the
  deterministic interpreter or template, and the result says which one answered.
- Unsupported questions (untested settings, optimization, closed-loop control, permit compliance, real-plant
  safety, other plants or influents, sensor diagnosis) are rejected with a plain reason, not answered.

## Adding a plant's own scenarios

The catalogue is built from simulation result files by `tools/build_evidence_pack.py`, which hashes every source
file. A utility adds scenarios by running its own simulations, building a new catalogue and redeploying. The
planner, the tools, the claims and the outcome rules work on whatever scenarios the catalogue holds, and the answer
space is exactly what was simulated. The scenario ids themselves are read from the catalogue too
(`processguard/scenario_ids.py`): the rules-only question grammar, the model's output contract and the verifier
build their id patterns from it, so a catalogue with other ids or more scenarios needs no code change. The model
prompts in `processguard/prompts/` still describe the current three scenarios in their worked examples, so a new
catalogue should come with a prompt review and a fresh development-set run before its numbers are quoted.
For a quick look without redeploying, the same stages run on an uploaded file (see "Screen your own simulation
results" above), with the prompts' scenario and configuration names rewritten to the file's own.

## Credits and third-party material

- BSM2: the IWA Benchmark Simulation Model No. 2. Simulations ran with `bsm2-python` 0.0.16 (BSD-3-Clause), open loop,
  with the standard dynamic influent file.
- Frontend: React, TypeScript, Vite, Tailwind CSS; end-to-end tests with Playwright.
- Models (when `PG_LLM_MODE=hf`): open-weight models served through Hugging Face Inference Providers.
- Built with help from Claude Code (Anthropic) as a coding assistant.

## License

MIT, see `LICENSE`. Third-party components keep their own licenses (listed above).

## Build window

The simulations behind the catalogue ran on Dec 13 and 14, 2026, in a separate research checkout whose run hashes
are pinned in `tests/_support.py`, and this repository's first commit is from Dec 14, 2026. All of it is inside the
Zyrelyx build window (Dec 1 to 31, 2026).

## Limitations

Simulation only, one influent file, three fully analyzed aeration levels plus a 21-level screening sweep, open loop,
no temperature model. Results are screening
evidence, not operating advice. Full limits are in the catalogue (`evidence/`) and shown with every answer.
