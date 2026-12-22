# Blind set: 72 questions, rules-only reader (Dec 22, 2026)

- **Who wrote it.** A separate model instance (the same model family as the engineer, a fresh context). It was given only `BRIEF.md` and
  `DATA.json`, told to use nothing else, and it returned a count and a hash. It was not shown earlier question sets or any failure.
- **What that makes it.** Blind to this code and its failures. It is **not** a human reviewer and not a third party: its blind
  spots may match the engineer's. Call it "a blind set written by a separate model instance", never "independent validation".
- **Order of events.** Brief written, questions sealed, scorer written, code finished, all committed together, and only then were the
  questions opened and run. The commit that adds this file is the freeze.
- **Run once per version.** `run_blind.py` refuses to overwrite a result. Later fixes made after reading the results may be
  tested here, but such a rerun is a development number and is labelled so.
- **Truth.** `run_blind.py` recomputes the passing set and the best scenario from `DATA.json` with its own few lines.
- **Not covered.** The model reader (no paid call was made), several turns of clarification, and the wording of explanations.
