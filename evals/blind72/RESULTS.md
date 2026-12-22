# Results: blind set of 72 questions, rules-only reader (Dec 22, 2026)

How the set was made, and what "blind" does and does not mean here: [METHOD.md](METHOD.md). The questions, their hash, the scorer and
the code were committed together (`a2df433`) before the questions were opened. Each version ran once.

| Measure (each counted on its own) | Live demo code `9db056b` | Earlier candidate `886607e` | **First run** on `a2df433`, before later fixes | Development rerun `2aa6c71` |
|---|---|---|---|---|
| Fully right | 52 of 72 | 51 of 72 | **57 of 72** | 64 of 72 |
| Right behaviour (answer, ask or decline) | 60 | 58 | **60** | 64 |
| Wrong best scenario | 3 | 2 | **0** | 0 |
| Wrong set of passing scenarios | 3 | 2 | **0** | 0 |
| A limit read wrongly | 5 | 4 | **2** | 0 |
| Wrong goal | 1 | 1 | **1** | 0 |
| Ran a scenario the user left out | 1 | 1 | **0** | 0 |
| A requested value not shown | 2 | 2 | **1** | 0 |
| Answered when it should have asked | 1 | 1 | **1** | 0 |
| Declined when it should have answered | 2 | 2 | **2** | 0 |
| Asked when it should have answered | 9 | 11 | **9** | 8 |
| Limit dropped with no notice | 0 | 0 | **0** | 0 |
| Numbers with no stored source (built-in data only) | 0 | 0 | **0** | 0 |

- **57 of 72 belongs to `a2df433` only.** The misses were read and the code changed after it. This set informed later development
  and is no longer an unseen evaluation, whether or not this version has been published yet.
- **Not independent.** The brief was written by the AI assistant that made the fixes, after it had found the negation defect ([METHOD.md](METHOD.md)).
- **Only the first run is a blind result.** The last column was measured after the misses had been read and fixed. It is a
  development number and says nothing about unseen questions.
- **The first run still held three wrong readings** (B13, B18, B42). In each the recommended scenario happened to be the right one, or the
  question should have been asked about. They are fixed and tested in `tests/test_direction_and_scope.py`.
- **What is left:** 8 questions it asks about although it could answer (B04, B16, B19, B22, B27, B29, B35, U20). None is answered wrongly.
- **Limits of the scorer.** It does not score strictness ("under" against "at most"). For the two questions that ask for the highest value
  (B25, B26) it checks the ranking, whose first place is the lowest; the headline names the highest, checked by hand for both.
- **No model was called**, so nothing here measures the model reader or the written explanations.

Rerun: `python3.11 evals/blind72/run_blind.py --as NAME` (a name that has a result is refused).
