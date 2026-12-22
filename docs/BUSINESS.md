# Who ProcessGuard is for

## The problem

Aeration can account for 25 to 60 percent of a wastewater treatment plant's energy use (U.S. EPA, 2010,
*Evaluation of Energy Conservation Measures for Wastewater Treatment Facilities*, as cited in the University of
Michigan Center for Sustainable Systems U.S. Wastewater Treatment Factsheet), and pumping and treating water and
wastewater takes about 2 percent of U.S. electricity (EPRI, 2013, same factsheet). Changing aeration trades energy
against effluent quality. Utilities and their consultants already run process simulations to study that
trade-off. The results end up in spreadsheets and reports that only the modeller can query, so a plant manager's
question ("can we cut blower power and still stay under our ammonia limit?") waits for the next study.

A general chatbot given those results answers instantly and confidently, and some of its numbers are wrong. On our
60 held-out questions (unseen when run on Dec 17, written by the AI assistant that also tuned the prompts), the same open-weight models that ProcessGuard uses, given the full table of stored
results, wrote 20 and 42 numbers that match nothing in the data and picked the right best scenario in 6 and 4 of 15
cases. Inside ProcessGuard the same model wrote none. In a
regulated industry one invented number is enough to lose trust in the tool.

## What ProcessGuard offers

Plain-language questions over a plant's own simulation results, with answers in which every number links to the
stored result it came from, and a refusal, with the reason, when the question goes beyond what was simulated.

## Who would pay

- **Engineering consultancies** that deliver simulation studies to utilities: ProcessGuard turns a one-time report
  into something the client can keep asking, with the consultant's model as the source of truth.
- **Process simulation software vendors**: a verified question-and-answer layer over results their users already
  produce, without the liability of a free-form chatbot.
- **Utilities with in-house modelling teams**: operations and management staff get answers without waiting for the
  modeller, and the modeller keeps control of what is in the catalogue.

## What a plant supplies

Its own simulation runs, as result files. `tools/build_evidence_pack.py` builds a catalogue from them and hashes
every file. The validator, planner, claims and verifier work on whatever scenarios the catalogue holds; nothing
else changes. No plant data leaves the deployment unless a hosted model is switched on, and then the model sees only the
question, the computed outcome and the claims selected for that answer, never the result files.

## What it costs to run

Measured on the 60 held-out questions with DeepSeek: 0.0447 USD in total, about 0.0007 USD per answer, against
0.1073 USD (about 0.0018 USD per answer) for the same model answering alone with the data table in its prompt.
The rules-only mode costs nothing and needs no network.
The server uses the Python standard library only and runs in one small container.

## How a pilot would run

Nothing here has been tried with a customer yet; this is the plan.

1. A consultancy or utility supplies the result files of a simulation study it has already run for one plant.
2. `tools/build_evidence_pack.py` builds the catalogue; the plant's process engineer reviews it, including which
   limits and scenarios it holds.
3. Plant and consultancy staff ask their own questions for a few weeks, with the rules-only mode or a pinned model.
   Every answer, claim and model call is stored, so the pilot ends with a record of what was asked, what was
   answered, what was declined and what it cost.
4. Success is judged on that record: questions answered without waiting for the modeller, and no number in any
   answer that the reviewing engineer cannot trace.

## How it could be paid for

Proposed, not tested: a yearly licence per plant catalogue, sold through the consultancy that runs the
simulations, so the consultancy can offer its study as something the client keeps asking. Model cost per answer
is a small fraction of a cent, so the price would reflect the engineering review of the catalogue, not usage.

## Limits today

Simulation only: one influent file, three fully analyzed aeration levels plus a 21-level screening sweep in the
public demo, open loop, no temperature model. It
screens what was simulated and does not optimize, interpolate or give operating advice. A real deployment would
need a plant's own calibrated model runs and a review of the catalogue by the plant's process engineer.
