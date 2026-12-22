# ProcessGuard results on one page

**60 questions, unseen when run once on Dec 17: DeepSeek alone wrote 20 numbers nobody can check. Inside ProcessGuard it wrote none, and 53 of 60 answers were right.**

With the same data, the same model picked the right best scenario 6 of 15 times on its own and 14 of 15 times inside
ProcessGuard.

The run used earlier code (`b13f1f9`). The questions were written by the AI assistant that also tuned the prompts. They are public
now, with their answers, and no unseen evaluation set exists today: [status of each set](FINAL_EVIDENCE.md#status-of-the-evaluation-sets).

ProcessGuard answers plain-language questions about simulated wastewater aeration strategies (stored BSM2 runs).
A model reads the question and phrases the answer; code validates the request, computes every outcome and builds
every number as a claim with its source file, JSON path and SHA-256; a verifier checks the answer before it is shown.

## Held-out set, 60 questions, unseen until their one run

Hash committed Dec 14, 2026, before any prompt tuning or model call. Locked by code until the model, prompts and
scoring were frozen and committed (Dec 17, commit `b13f1f9`), then run once. Reported as measured.

| | Qwen alone | DeepSeek alone | DeepSeek in ProcessGuard |
|---|---|---|---|
| Numbers that match no stored value | 42 | 20 | **0** |
| Right best scenario | 4 of 15 | 6 of 15 | **14 of 15** |
| Right set of passing scenarios | 6 of 24 | 3 of 24 | **21 of 24** |
| Recommended anyway on an ambiguous question | 6 of 14 | 5 of 14 | **0 of 14** |
| Overall correct (ProcessGuard scoring) | | | **53 of 60** |
| Wrong executions | | | 1 |
| Model cost per answer | | about 0.0018 USD | about 0.0007 USD |
| Time per answer, median and 95th percentile | | | 7.9 s and 26.5 s |

The one wrong execution was an out-of-scope question that the model read as empty, so ProcessGuard showed a table of
the stored runs instead of declining. Every number in it was traced. Fixed after the run for every path (5 tests); the
score above is the one measured run.

## Development set, 40 questions, two open-weight models

| | Qwen alone | Qwen in ProcessGuard | DeepSeek alone | DeepSeek in ProcessGuard |
|---|---|---|---|---|
| Numbers that match no stored value | 31 | **0** | 16 | **0** |
| Right best scenario | 1 of 8 | 5 of 8 | 4 of 8 | 5 of 8 |
| Right set of passing scenarios | 3 of 11 | 9 of 11 | 2 of 11 | 9 of 11 |
| Recommended anyway on an ambiguous question | 7 of 11 | 0 of 11 | 5 of 11 | 0 of 11 |
| Overall correct (ProcessGuard scoring) | | 27 of 40 | | 34 of 40 |
| Model cost per answer | about 0.001 USD | about 0.001 USD | about 0.0014 USD | about 0.0005 USD |
| Time per answer, median and 95th percentile | | | | 2.2 s and 34.8 s |

"Alone" means the model had the full table of stored results in its prompt and was asked for a JSON answer. The
scenario and ambiguous rows score every column with the same rules; a clarifying question or a decline on a question
that had an answer counts as a miss for ProcessGuard.

## What the untraced numbers are

Each model-alone number that matches no stored value was checked against a difference, ratio or percent change of
numbers the same answer cites. As a chance check, it was also tried against another answer's numbers.

| | Untraced | Fit nothing | Fit a calculation | Chance check |
|---|---|---|---|---|
| Qwen alone, held-out | 42 | **29** | 13 | 17 |
| DeepSeek alone, held-out | 20 | **17** | 3 | 5 |
| Qwen alone, development | 31 | **21** | 10 | 12 |
| DeepSeek alone, development | 16 | **13** | 3 | 9 |

The chance check finds as many fits as the real test, so the "fit a calculation" column is an upper bound and may be
mostly coincidence. The "fit nothing" numbers match no stored value and no calculation we can find.

With no model at all, the rules-only interpreter scores 36 of 40 here, two more than DeepSeek in ProcessGuard, also
with 0 untraced numbers. It scored 35 until the Dec 18 fix for limits written in words; the model runs predate that
fix (right best scenario 6 of 8 and right passing set 10 of 11, both counted before it). Its grammar was written against questions like these. The model is there to read wording
the grammar has never seen and to write the explanation in prose; the rules-only path was not run on the single-use
held-out set, so that advantage is argued, not measured.

## Offline checks, no network

0 of 80 wrong explanations accepted by the verifier. 0 of 10 prompt injections changed an outcome. 0 of 964 numbers
untraceable. 60 of 60 outcome classes correct. (Recorded Dec 14; the live demo's code gives 57 of 60 and the
local candidate 58 of 60, see `FINAL_EVIDENCE.md`.)

## Where each number comes from

`python3 tools/rescore_comparison.py` reads the same files and splits each model-alone untraced number into
those that fit a simple calculation on numbers the same answer cites and those that fit nothing, with a chance
control, and scores ProcessGuard's answers with the model-alone rules (no dataset opened, no model called).

Run `python3 tools/results_table.py` to print every number above next to its file and field (newest matching file;
reads stored results only, opens no dataset, calls no model).

| Number | Result file | JSON field |
|---|---|---|
| ProcessGuard, held-out: untraced numbers, overall correct, wrong executions, invented thresholds acted on | `evals/m4/results/heldout_hf_*.json` | `metrics.untraced_numbers`, `metrics.overall_correct`, `metrics.wrong_execution`, `metrics.invented_threshold_executed` |
| ProcessGuard, development | `evals/m4/results/dev_hf_qwen_*.json`, `evals/m4/results/dev_hf_deepseek_*.json` | `metrics.untraced_numbers`, `metrics.overall_correct` |
| Model alone, held-out | `evals/m5/results/baseline_heldout_qwen_*.json`, `evals/m5/results/baseline_heldout_deepseek_*.json` | `summary.numbers_untraced`, `summary.best_correct`, `summary.passing_set_correct`, `summary.answered_ambiguous` |
| Model alone, development | `evals/m5/results/baseline_qwen_*.json`, `evals/m5/results/baseline_deepseek_*.json` | same `summary` fields |
| Rules only, development | `evals/m4/results/dev_mock_*.json` | `metrics.overall_correct` |
| ProcessGuard and rules-only scenario and ambiguous rows | the ProcessGuard result files, scored against `records[].truth` in the matching model-alone file | `runs[].executed`, `runs[].outcome.best`, `runs[].outcome.feasible_set`, via `python3 tools/rescore_comparison.py` |
| What the untraced numbers are | the model-alone result files | `records[].score.numbers_untraced`, split by `python3 tools/rescore_comparison.py` |
| Offline checks | `evals/results/m2_eval_results.json` | see `evals/results/m2_eval_results.md` |
| Model cost | the same result files | `metrics.cost_usd.total` (ProcessGuard), `summary.spent_usd` (model alone), divided by the number of questions |
| Time per answer | the ProcessGuard result files | `metrics.latency_ms.p50`, `metrics.latency_ms.p95` |

## Check it yourself

- Live demo: https://kadaru-processguard.hf.space (click any number to see where it came from)
- From an AI assistant: `claude mcp add --transport http processguard https://kadaru-processguard.hf.space/mcp`
- The CI workflow (`.github/workflows/ci.yml`) runs the tests and the offline evaluation on every push.
- Details: [README](../README.md), [architecture](ARCHITECTURE.md), [security](SECURITY.md), [who it is for](BUSINESS.md).

Research prototype. Simulation only. Not for operating a real plant.
