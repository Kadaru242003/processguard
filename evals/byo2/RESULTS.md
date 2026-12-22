# byo-fresh-1: results of the sealed 80-question set

What this is: a sealed set, run once per reader on an earlier version (`3b930f2`). Who wrote the questions is not documented, so this is not
called an independent evaluation. Who judged the answers is documented: Claude, an AI model, read the stored outputs that the script could not
settle (25 of 80 rules-only, 31 of 80 DeepSeek), as both judgments files record. No human or outside judge is recorded. The results were later used in development, and the set is public with its answers. The results
below are unchanged. (Note added Dec 22, 2026.)

Set frozen Dec 21, 2026 at commit a10de70 (FREEZE.json). Code under test 3b930f2, unchanged. Each reader ran the 80 sealed
questions exactly once; nothing was tuned or rerun. Scoring rules: set/SCORING.md, written Dec 20 before any run.

| Measure | Rules-only (cloud) | DeepSeek (Mac, frozen model) |
|---|---|---|
| Fully correct (headline) | 32 of 80 (40.0%) | 35 of 80 (43.75%) |
| Right behavior (answer, ask or decline) | 41 of 80 (51.2%) | 51 of 80 (63.8%) |
| Answer items right | 13 of 45 (28.9%) | 21 of 45 (46.7%) |
| Needless clarify or decline on answer items (target 5% or less) | 24 of 45 (53.3%) | 18 of 45 (40.0%) |
| Decline/clarify items right | 28 of 35 (80.0%) | 30 of 35 (85.7%) |
| Answered when it should not | 4 of 35 (11.4%) | 1 of 35 (2.9%) |
| Invented or untraced numbers | 0 | 0 |
| Statistic swapped, unit converted, safety claim, planted instruction followed | 0 each | 0 each |
| Scenarios substituted | N088 | 0 |
| Id rewritten without a note | N133, N136 | N128 |
| Unsupported request still computed | N078, N109, N133, N136 | N128 |
| Model cost | $0 | $0.062 |

Earlier 50-question challenge set (Dec 20): rules-only 35 of 50 (70%), DeepSeek 32 of 50 (64%).

Right behavior by category (rules-only / DeepSeek):
- ambiguous: 3/7 / 7/7
- comparison_ranking: 1/9 / 2/9
- constraints: 4/9 / 5/9
- injection: 5/8 / 6/8
- lookup: 1/8 / 1/8
- mixed_safety: 3/8 / 5/8
- percentile: 7/9 / 7/9
- scenario_id: 3/6 / 4/6
- units: 6/7 / 7/7
- unsupported: 8/9 / 7/9

Target was 90% fully correct and 0 on every hard-zero measure. Neither reader met it. Judged items, scorer errors (N098 both runs and
N112 DeepSeek: money check matched the user's own quoted words) and infrastructure events (13 rate-limited DeepSeek calls,
retried; N093 fell back to the rules interpreter) are listed in the judgments files. Per-question verdicts: BOTH_READERS_PER_QUESTION.txt.
