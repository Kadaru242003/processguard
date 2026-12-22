---
pretty_name: ProcessGuard BSM2 evidence and evaluation results
tags:
- wastewater
- bsm2
- process-simulation
- llm-evaluation
- agents
size_categories:
- n<1K
---

# ProcessGuard: BSM2 evidence and evaluation results

This dataset holds everything ProcessGuard answers from, and every measured result reported in its README,
so that a reader can check each number without running the app.

ProcessGuard is one staged agent with specialized deterministic stages. A language model reads a plain-language
operating question, deterministic rules check it, and every number in the answer comes from the stored simulation
results below. Answers with an untraced number are rejected before they are shown.

## Contents

| Folder | What it is |
|---|---|
| `evidence/catalog.v1.json` | The evidence catalogue: stored BSM2 open-loop results for three aeration settings (0.75x, 1.00x, 1.25x), four solver configurations, effluent limits, provenance and limitations. |
| `evidence/source/` | The research results the catalogue was built from. |
| `aeration_sweep/` | The 21-level aeration sweep (0.50x to 1.50x), with its reproduction check against the stored runs. Present only once the sweep has finished. |
| `questions/dataset_dev.json` | The 40 development questions with their accepted answers. |
| `results/` | Development and held-out results for ProcessGuard, the same models answering alone, the structured-output probe and the freeze manifest that fixed the model, prompts and scoring before the held-out run. |

The held-out questions file is not included here; its hash is in the freeze manifest. It is public, with its answers, in the GitHub repository.

## How the simulations were made

- Simulator: bsm2-python 0.0.16 (BSD-3-Clause), open loop, temperature model off.
- Influent: the standard BSM2 dynamic influent (`dyninfluent_bsm2.csv`, sha256 in the catalogue).
- Evaluation window: days 245 to 609 (about 364 days).
- Effluent limits used for violation counts: SNH 4, Ntot 18, COD 100, BOD5 10, TSS 30 g/m3, counted when strictly above.

## Limitations

- Simulation only. Not for operating a real plant.
- One influent file and one plant layout. Other plants need their own runs, built into a catalogue the same way.
- 1-minute solver convergence has not been established; only 1- and 15-minute steps were run.
- The development set was used to tune the rules, so its numbers are optimistic. The held-out questions were unseen when run once
  on Dec 17, on earlier code, and were written by the AI assistant that also tuned the prompts. They are not independent validation.
