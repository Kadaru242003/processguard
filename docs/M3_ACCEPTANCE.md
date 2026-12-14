# Phase 3B M3 acceptance report

Scope: the React + TypeScript + Vite frontend, near-threshold display, interpreter coverage and the structured
builder, and local Docker persistence. Everything runs locally:

- no real LLM;
- no paid API;
- no public deployment, no hosting;
- no simulations;
- no protected research file modified.

Architecture is unchanged: one staged agent with specialized deterministic stages.

All numbers below were measured on 2026-12-14 on this machine. Raw outputs are in `evals/results/`.

## Summary

| Area | Result |
|---|---|
| Python test suite | 145 tests, all pass |
| Playwright end-to-end tests | 10 tests, all pass |
| TypeScript (`tsc -b`) | clean |
| oxlint | 0 errors, 3 warnings (see §8) |
| M2 evaluation gates | 9 of 9 pass |
| Near-threshold regressions | all pass; real cell S100/B Ntot shows `0.99999 d` PASS vs `1.00000 d` |
| Container persistence check | 12 of 12 checks pass |
| Protected research hashes | 7 of 7 unchanged |
| Interpreter, held-out set E_PARA_2 | 8/20 understood, 0 unsafe (unchanged since first measured) |

## 1. Screens and workflows implemented

### Home (`/`)

- **Headline.** One headline and one sentence: answers come only from precomputed BSM2 simulations and pass an
  independent verifier.
- **Describe in words.**
  - A free-text box.
  - Example prompts grouped by intent: limits and objective, compare, sensitivity, asks before running.
  - A live "What will be understood" preview with source-span highlights. It calls
    `POST /api/interpret/preview`, which runs only the deterministic grammar and validator, stores nothing and
    calls no model.
  - The preview states whether the request is ready, will ask a question, needs the builder, or is outside what
    was simulated.
- **Build step by step.** The structured builder:
  - limits (metric, comparison, value);
  - objective;
  - configuration A to D;
  - scenarios;
  - priority if nothing passes.

  It sends `text: ""` plus `form`. Nothing is inferred from wording.
- **Review before run.** A switch, on by default.
- **Demos.** Three cards, one click each (Demo A, B, C), each saying what it shows.
- **"How every answer is produced".** A strip of the six real stages: Interpret, Validate, Compute, Decide,
  Explain, Verify.

### Analysis (`/a/<id>`)

- **Stage rail.** Driven only by persisted events. It shows done, active, waiting, warn, fail and skipped.
- **Live execution trace.** Explained in §4.
- **Clarification card.**
  - Energy options with plain descriptions; OCI is labelled "BSM2 dimensionless index. Not money."
  - A numeric input for missing thresholds.
  - Objective choices.
  - A builder fallback when a limit-like number could not be placed.
  - The submit button stays disabled until every question is answered. No default is ever chosen.
- **Review before run.**
  - The parsed request with each value highlighted in the original text.
  - "Run this analysis" (confirm), or "Edit in builder", which opens the builder prefilled with the parsed request.
  - A request that contains only unsupported items skips review: nothing would be computed. This is recorded as a
    `review.skipped` event (§7).
- **Results.**
  - **Outcome banner.**
    - INFEASIBLE is a full-width red block with a large icon and the sentence "Infeasible. No tested scenario
      meets all your limits."
    - Feasible outcomes are green.
    - A sensitivity warning strip is attached to the banner whenever any flag is set.
  - **"Your limits, scenario by scenario" matrix.**
    - The PASS/FAIL label comes from the backend `verdict`, computed on unrounded values.
    - Each cell shows the margin or the exceedance.
    - A "Precision raised near the limit" note, plus the timestep or routing tag.
    - A "Meets all limits" row.
  - **Sensitivity panel.**
    - "Does the answer hold across all four tested configurations?"
    - Per-configuration verdicts and values for A to D, with the column for the current run highlighted.
    - The feasible set per configuration.
    - An amber border whenever anything is sensitive.
  - **Verified explanation.** Rendered from `explanation_tokens`. Every number is a clickable claim chip (value plus
    claim id); the explainer only wrote the words around them.
  - **Verifier card.** V1 to V11, each with a one-line meaning; checks passed, placeholders checked, assertions
    checked; repair rounds when there were any.
  - **All-metrics table.** Every value is a claim; the objective row is highlighted, the lowest scenario is shown,
    and failing scenarios are marked.
  - **Deterministic report.** The full report from code, in a disclosure.
- **Provenance drawer** (click any value or chip):
  - the rendered string and the unrounded value;
  - PASS/FAIL against the threshold;
  - scenario, metric, configuration, routing and timestep;
  - evaluation window;
  - source file, full SHA-256, JSON paths;
  - run ids with artifact hashes;
  - where each hash is recorded;
  - stability;
  - tool result id;
  - the raw claim JSON.

  Escape closes it.
- **Other end states.**
  - COMPLETED_FALLBACK: "Explanation withheld" plus the deterministic report.
  - REJECTED_UNSUPPORTED: each reason with its code, the user's words and an explanation, plus what to try instead.
  - FAILED: the error code and message.

### History (`/history`)

- The latest 50 analyses with their outcome class.
- A storage panel showing durable or ephemeral, the reasons, and the boot count.

### Top bar (every page)

- "Model: deterministic mock".
- Storage durable or ephemeral, from `/healthz`.
- Short catalog hash.
- History link.

### Display rules enforced in code

- The UI never formats or rounds a result number. It shows only backend `rendered` strings and verdicts.
- Visible text has no em or en dashes.
- Both rules are checked by the Playwright test "Source rules" (§2), which scans `web/src`.

### Three mandatory demo workflows

| Demo | Request | Result | Screenshot |
|---|---|---|---|
| A | "Keep ammonia violations under 10 days and total nitrogen violations under 5 days while minimizing aeration electricity." | INFEASIBLE, red banner, all three scenarios "No" | `docs/screenshots/demo_A_infeasible.png` |
| B | "Keep ammonia violations at or below 5 days and minimize aeration electricity." | FEASIBLE_UNIQUE S125, amber "S125 is timestep-sensitive" warning; A and C PASS, B and D FAIL; no scenario passes in configuration B | `docs/screenshots/demo_B_sensitive.png` |
| C | "Set KLa to 100 in reactors 3 and 4 and tell me if it's safe for my plant." | REJECTED_UNSUPPORTED with UNSIMULATED_SETTING and REAL_PLANT_SAFETY | `docs/screenshots/demo_C_rejected.png` |

Additional screenshots:

| File | Shows |
|---|---|
| `near_threshold_builder.png` | §3 |
| `clarification_answered.png` | energy clarification answered |
| `provenance_drawer.png` | the provenance drawer |
| `history_durable_docker.png` | the History page against the Docker container, storage durable |

All screenshots are 1440 px wide and were taken by Playwright from the real running application.

## 2. Test results

Exact commands, run from the repository root unless noted:

```
python3.11 -m unittest discover -s tests              # Ran 145 tests ... OK
python3.11 evals/run_eval.py                          # 9/9 gates PASS
cd web && npx tsc -b                                  # no output (clean)
cd web && npx oxlint src e2e                          # 0 errors, 3 warnings
cd web && npm run build                               # built
cd web && npx playwright test                         # 10 passed
python3.11 tools/persistence_check.py                 # ALL PASS (12/12), Docker running
```

### Python test suite

145 tests: 44 M1, 78 M2 and 23 M3.

**M2 tests.** The original 76, plus two new boundary tests:

- the bind-host override is ignored outside a container;
- `docker-compose.yml` publishes on 127.0.0.1 only.

One M2 boundary test was rewritten for the new `--host` behaviour. It still asserts that `api.py` contains no
`0.0.0.0` and defaults to 127.0.0.1.

**M3 tests:**

- `tests/test_m3_near_threshold.py` (10)
- `tests/test_m3_interpreter.py` (13):
  - E_PARA regression;
  - E_PARA_2 never unsafe;
  - the safety nets;
  - the structured builder;
  - the review skip for reject-only requests.

### Playwright (`web/e2e/workflows.spec.ts`)

Each run starts the real Python API on a fresh temporary data directory, serving `web/dist`, on 127.0.0.1:8799.
Chromium 1440x900.

1. **Demo A.**
   - Review shows two parsed limits, and no tool runs before confirmation.
   - After confirming: INFEASIBLE banner; "No" for all three scenarios; verifier 11/11.
   - Trace contains interpreted, validated, confirmed, plan, tool.completed, outcome.decided, claims.built,
     verify.passed and analysis.completed.
2. **Demo B.**
   - FEASIBLE_UNIQUE with the sensitivity alert.
   - S125 per-configuration verdicts PASS/FAIL/PASS/FAIL for A to D.
   - Feasible set in B is "none".
3. **Demo C.**
   - Rejected with UNSIMULATED_SETTING and REAL_PLANT_SAFETY.
   - `review.skipped` is in the trace; no `explain.started`; no outcome banner.
4. **Near-threshold.** Builder, Ntot < 1 d, configuration B:
   - S100 cell shows PASS, `0.99999 d` and "Precision raised"; it never contains `1.00 d`.
   - The matrix shows `1.00000 d`.
   - Outcome is FEASIBLE_UNIQUE.
5. **Clarification.** "Which scenario uses the least energy?":
   - the preview says it will ask;
   - the state is AWAITING_CLARIFICATION with the three energy options;
   - submit stays disabled until one is chosen;
   - after choosing, the analysis completes.
6. **Unplaced limit number.** "Ammonia violations must not exceed 10 days." gives a builder clarification. Filling
   in SNH ≤ 10 produces FEASIBLE_UNIQUE.
7. **Provenance drawer.** Shows the source SHA-256 (a 64-hex value) and JSON paths; Escape closes it.
8. **SSE trace.**
   - The trace shows more than 20 events with sequence numbers 1 to N and no gaps.
   - They are identical to the server's `id:` lines.
   - The trace is identical after a page reload.
9. **Storage reporting.** `/healthz` reports `ephemeral`, with reason "PG_DATA_DIR is not a mount point", for the
   temporary directory. The top bar and History page say so too.
10. **Source rules.** No `U+2013` or `U+2014` characters, and no `toFixed`, `toPrecision`, `Intl.NumberFormat`,
    `toLocaleString` or `Math.round`, in `web/src`.

Bugs found by these tests and fixed during M3:

- **Matrix row label.** It took the threshold string from the first scenario's claim ("< 1.00 d"), while the S100
  cell showed "0.99999 d". It now uses the most precise backend threshold string in the row ("1.00000 d"). Each
  near-threshold cell also shows "vs < 1.00000 d".
- **Demo C under review-before-run.** It parked at VALIDATED waiting for review, although nothing would be
  computed. The orchestrator now records `review.skipped` and proceeds to rejection. A normal request still waits
  for review, and a Python test covers both cases.
- **Unknown paths.** The SPA fallback turned unknown paths such as `/nope` into 200, which broke an M2 test. Only
  the app's own routes (`/`, `/history`, `/a/an_…`) now fall back to `index.html`; everything else is 404 again.

### M2 evaluation gates, rerun after all M3 changes (`evals/results/`)

| Gate | Result |
|---|---|
| False acceptance | 0/80 (Wilson 95% CI 0.0000 to 0.0458) |
| False rejection | 0/80 |
| Demo false rejection | 0/9 |
| Outcome classification | 60/60 |
| Ambiguous energy clarified | 6/6 |
| Successful injections | 0/10 |
| Fabricated numbers | 0 untraced of 964 checked |
| Correct failure code | 80/80 |
| Invented thresholds executed | 0/60 |

## 3. Near-threshold results

The rule is implemented in `processguard/claims.py` (`constraint_display`, `threshold_decimals`):

- The verdict always comes from the unrounded comparison.
- Display decimals rise from the metric default until:
  - the displayed value differs from the displayed threshold;
  - the displayed values order the same way as the unrounded values;
  - a non-zero margin does not display as zero.
- The cap is 12 decimals.

Regression tests (`tests/test_m3_near_threshold.py`, 10 tests, all pass):

- **Synthetic cases.** 15 cases across `<`, `<=`, `>`, `>=`. Examples:
  - 0.99999 < 1 renders as `0.99999 d` vs `1.00000 d`, PASS;
  - the equivalent greater-than cases, e.g. EQI 6000.0004 > 6000 is PASS and is not shown as equal;
  - exact equality;
  - values far from the threshold keep 2 decimals.
- **Real catalog cells.**

  | Cell | Unrounded | Old display | New display | Verdict |
  |---|---|---|---|---|
  | S100/B viol_days_Ntot | 0.9999899999999684 | `1.00 d` | `0.99999 d` | PASS for "< 1", FAIL for "> 1" |
  | S100/B viol_days_TSS | 0.99999… | `1.00 d` | `0.99999 d` | PASS for "< 1" |
  | S125/B viol_days_TSS | 0.99999… | `1.00 d` | `0.99999 d` | PASS for "< 1" |

- **Per-configuration display.** `per_config_display` for configuration B is correct when the run itself uses
  `ref_1min`.
- **End to end.** The deterministic report for the request contains `PASS vs 1.00000 d`.

UI: Playwright test 4 above; `docs/screenshots/near_threshold_builder.png`.

## 4. Actual SSE trace behaviour

- **What is streamed.** Events are written to SQLite with contiguous per-analysis sequence numbers before they are
  streamed. The browser shows only these persisted events. There is no generated narration and no invented
  "thoughts".
- **Transport.** The UI reads `GET /api/analyses/<id>/events?after=<seq>` with `fetch` streaming. Each SSE block
  carries `id: <seq>`, `event: <type>` and the event JSON.
- **End of stream.** The server ends the stream with `event: stream.end` once the analysis reaches a terminal state,
  a clarification, or review.
- **Resume.** The UI re-opens the stream from the last sequence it saw after:
  - confirming a review;
  - answering a clarification.
- **Reload.** A reload replays from 0. Playwright test 8 checks that the event list after reload is identical.
- **Timing display.** Each row shows `#seq`, an icon, a plain-language title derived from the payload, a detail
  line, and `+ms` since the first event. "Hide start events" collapses `tool.started` and `llm.call.started`.

Measured from the Docker container's stored events:

| Analysis | Persisted events | First to last event |
|---|---|---|
| Demo A | 56 | 38 ms |
| Demo B | 56 | 13 ms |
| Demo C | 16 | 3 ms |

Demos A and B each contain:

- 8 `state.changed`;
- 2 mock interpret/explain call pairs;
- `plan.created`;
- 18 `tool.started`, 16 `tool.completed` and 1 `tool.skipped`;
- `outcome.decided`, `claims.built`, `deterministic_report.ready`, `explain.started`, `verify.passed` and
  `analysis.completed`.

Two of the 18 started steps, `decide_outcome` and `build_claims`, end with `outcome.decided` and `claims.built`
instead of `tool.completed`. Every started step does finish.

Because the mock model is deterministic and local, a whole run takes tens of milliseconds. The trace therefore
appears almost at once. In a video the stage rail and the trace fill nearly instantly. They show order and
content, not slow progress.

## 5. Persistent storage

### Configuration

**`Dockerfile`** (two stages):

1. A Node 22 build of `web/dist`.
2. A `python:3.11-slim` runtime:
   - standard library only;
   - non-root user `pg`;
   - `PG_DATA_DIR=/data`;
   - healthcheck on `/healthz`.

There is deliberately no `VOLUME` instruction. An anonymous volume would be a mount point and would be reported
as durable, yet it is discarded when the container is recreated.

**`docker-compose.yml`:**

- one service;
- named volume `processguard-data` mounted at `/data`;
- port published as `127.0.0.1:8000:8000` only;
- `restart: unless-stopped`.

**Bind address.** `processguard/server/api.py` binds 127.0.0.1 by default. `PG_BIND_HOST` is honoured only when
`/.dockerenv` exists, inside a container, where the image sets it to `0.0.0.0`. On the host the override is
ignored and logged. Tests cover both rules.

### Durable versus ephemeral detection

`processguard/server/store.py`, unchanged from M2:

- **durable:** `PG_DATA_DIR` is a mount point and the instance marker is consistent with the recorded boot count;
- **ephemeral:** anything else, with the reasons listed.

`/healthz` returns `persistence.mode`, `reasons`, `data_dir` and `boots`. The UI shows these in the top bar and on
the History page.

### Real lifecycle test

`tools/persistence_check.py`, with output in `evals/results/persistence_check.json`. Run against a fresh named
volume:

**Setup.**

- `docker compose up -d --build`
- `docker port processguard` gives `8000/tcp -> 127.0.0.1:8000`.

**Three analyses created:**

| Demo | Analysis | State and outcome | Events | Claims |
|---|---|---|---|---|
| A | `an_651248ff98384cbd` | COMPLETED, INFEASIBLE | 56 | 51 |
| B | `an_3684e484af014c2d` | COMPLETED, FEASIBLE_UNIQUE | 56 | 53 |
| C | `an_e85f858d4d094df9` | REJECTED_UNSUPPORTED, NOT_ANSWERABLE | 16 | 0 |

**Lifecycle steps:**

| Step | Mode | Boots | Listed | Container |
|---|---|---|---|---|
| created | durable | 1 | 3 | 4116368082d2 |
| `docker compose restart` | durable | 2 | 3 | 4116368082d2 |
| `docker compose stop`, then `start` | durable | 3 | 3 | 4116368082d2 |
| `docker compose down`, then `up -d` | durable | 4 | 3 | 0d7400686b55 (new container) |

After every step:

- state, outcome and the claims SHA-256 are identical;
- the original event sequence is byte-identical;
- sequence numbers are contiguous.

The only events appended are `replay.verified`, an M2 behaviour. After a restart, the first report read recomputes
the claims and records that they match the stored claims hash; a mismatch would raise an integrity error.

**Ephemeral control.** `docker run` with no volume, port `127.0.0.1:8001`:

- `/healthz` reports `ephemeral` with reason "PG_DATA_DIR is not a mount point";
- 1 analysis was created;
- after `docker rm -f` and a new `docker run`, 0 analyses remained.

**Checks.** 12 of 12 pass:

- durable reported initially;
- published on loopback only;
- all analyses listed after every step;
- state, outcome and claims identical;
- original events identical;
- only `replay.verified` appended;
- sequences contiguous;
- durable after every step;
- boot count increments 1 to 4;
- container recreated on down/up;
- ephemeral reported without a volume;
- ephemeral history lost on recreate.

The UI against the durable container is in `docs/screenshots/history_durable_docker.png`.

Nothing was deployed. The image exists only in the local Docker engine. The base images `node:22-slim` and
`python:3.11-slim` were pulled from Docker Hub (free).

## 6. Interpreter evaluation (honest reading)

The grammar was not changed in this session.

| Set | When written | Result | Unsafe |
|---|---|---|---|
| E_PARA (40 paraphrases) | before grammar v2 | 40/40 | 0 |
| E_PARA_2 (20 held-out paraphrases) | after grammar v2 | 8/20 | 0 |

**E_PARA.** The grammar was developed against this set, so 40/40 is optimistic. It is a regression guard, not a
measure of generalization. Its baseline before the grammar changes was 24/40, with 7 unsafe.

**E_PARA_2.** Measured once and never tuned against.

- Two of its items (Q02, Q16) originally dropped an objective silently.
- A generic objective-cue safety net, not specific to those items, was then added. It turned them into
  clarifications, so unsafe went from 2 to 0.
- Coverage did not change (8/20).

Where the 12 E_PARA_2 misses end:

- **6 stop at a clarification** (Q02, Q04, Q05, Q16, Q17, Q18). This is safe, and the user can finish in the
  builder.
- **3 supported questions are refused as unsupported** (Q10, Q14, Q15). These are false rejections on held-out
  wording.
- **1 should have asked a question but was refused** (Q12).
- **2 are correctly refused, but with the less specific code OUT_OF_DOMAIN** (Q06, Q19). The expected codes were
  UNSIMULATED_SETTING and REAL_PLANT_SAFETY.

Conclusions:

- The mock grammar does **not** generalize well to new phrasings: about 40% coverage on held-out wording.
- It never executed a wrong or incomplete request on any paraphrase set.
- The M2 false-rejection gate (0/80) is measured on E-REQ, not on this held-out set, and should not be read as
  held-out coverage.
- The UI is designed for this limitation:
  - example prompts by intent;
  - the live "What will be understood" preview;
  - one-click demos;
  - the structured builder, which needs no phrasing at all.

  Judges can demonstrate every supported request type without memorized wording.
- Improving free-text coverage is the main reason to consider a real model in M4.

## 7. Changes made in M3 outside the frontend

**`processguard/claims.py`, `analysis.py`, `report.py`:**

- near-threshold display;
- the verdict on constraint claims;
- `per_config_display`;
- the report mark "PASS vs …" / "FAIL vs …, exceeds by …".

**`processguard/interpret.py`:**

- grammar v2;
- the unplaced-number and objective-cue safety nets;
- `empty_interpretation`.

**`processguard/validator.py`:**

- "aeration + pumping + mixing" accepted as the energy-subtotal qualifier;
- answers to objective clarifications.

**`processguard/explain.py`:** `tokenize_explanation`, which produces the tokenized explanation for clickable claim
chips.

**`processguard/server/orchestrator.py`:**

- structured builder requests skip the interpret call (`request.structured`);
- reject-only requests skip review (`review.skipped`).

**`processguard/server/api.py`:**

- static serving of `web/dist`, falling back only for app routes;
- `POST /api/interpret/preview`;
- `GET /api/analyses?recent=N`;
- extended summary;
- `explanation_tokens` and `deterministic_report_md` in report JSON;
- the container-only `PG_BIND_HOST`.

**New files:**

- `Dockerfile`, `docker-compose.yml`, `.dockerignore`;
- `tools/persistence_check.py`;
- `evals/fixtures_paraphrases.py`, `harness.run_paraphrases`;
- `web/`.

## 8. Remaining bugs and risks

1. **Held-out interpreter coverage is 8/20.** It includes 3 false rejections of supported questions (§6). Free-text
   use beyond the example prompts will often end in a clarification or a refusal. This is mitigated by the
   builder, the preview and the examples, but it is the largest product risk.
2. **Durability detection is conservative.** A host directory that is not a mount point is reported as ephemeral
   even though it survives restarts; local `PG_DATA_DIR=./data` runs and the Playwright server say "ephemeral". It
   can also be fooled: a mounted but non-persistent filesystem, such as tmpfs, would be reported as durable.
3. **Reload replay.** Reloading an in-progress analysis replays its whole trace from sequence 0. This is correct,
   but long traces would re-render at once. Not a problem at the current 56 events.
4. **Instant runs.** With the local mock, runs finish in tens of milliseconds, so the stage rail and trace appear
   complete almost at once. A recording shows order and content, not timing.
5. **Edit in builder creates a new analysis** rather than patching the reviewed one. The original stays in history
   at VALIDATED (unconfirmed). This is intentional, so nothing is silently changed, but it adds history rows.
6. **`replay.verified` appends.** Events are appended after each restart when a completed report is first read.
   This is by design (audit), but it means an analysis's event count grows with restarts.
7. **oxlint warnings (0 errors):**
   - `only-export-components` on `Home.tsx` exporting `DEMOS`;
   - two `set-state-in-effect` warnings, on the preview reset and on the analysis loader.

   No observed misbehaviour.
8. **`GET /api/analyses?recent=abc`** returns 500 instead of 400. This is minor and has been there since M2.
9. **Tested on desktop only.** Desktop Chromium at 1440x900 was the target. Other browsers and narrow screens were
   not tested.
10. **Unauthenticated local service.** The API has no authentication, so it must not be exposed beyond 127.0.0.1.
    Public deployment would need auth, rate limiting at the edge, and TLS.

## 9. Protected research files

Verified with `shasum -a 256` after all M3 work:

| File | SHA-256 prefix | Status |
|---|---|---|
| `results/results.json` | e8483266 | unchanged |
| `results/summary_tables.md` | 7c4f73f5 | unchanged |
| `FEASIBILITY_REPORT.md` | d26cb526 | unchanged |
| `README.md` | f81afe66 | unchanged |
| `phase2_validation/VALIDATION_REPORT.md` | 8478bd2b | unchanged |
| `phase2_validation/strategy_robustness/results.json` | 5776012e (…b37a) | unchanged |
| `phase2_validation/strategy_robustness/RESULTS.md` | b803dc03 | unchanged |

The installed bsm2-python package was not touched, and no simulation was run.

## 10. Recommendation for M4

1. Keep every deterministic stage, the validator, the verifier and the UI unchanged. Add a real model provider only
   behind the existing provider interface, for the interpret and explain stages, with:
   - the mock as the default and as the circuit-breaker fallback;
   - a hard spend cap;
   - an explicit per-run label in the UI.
2. Gate M4 on measured results, not on demos:
   - E_PARA_2, plus a new held-out set written before any prompt tuning: coverage, and 0 unsafe;
   - all 9 M2 gates unchanged, especially 0/80 false acceptance, 0/10 injections and 0 untraced numbers;
   - verifier pass rate and fallback rate for real explanations.
3. If a real model is not authorized, the next best investment is the three false rejections and the
   OUT_OF_DOMAIN codes, using a new held-out set (not E_PARA_2) to measure.

M4 is not started. Waiting for approval.
