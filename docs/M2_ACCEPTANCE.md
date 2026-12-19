# Phase 3B M2 acceptance report

Date: 2026-12-14. Scope: M2 only. M3 has not been started.

Every number below was measured by running the commands shown. Nothing is estimated. The provider in every run is
the deterministic `MockProvider` (grammar interpreter, template explainer) or the test-only
`FaultInjectingProvider`. No real LLM, no paid API, no network access, no simulation, no deployment.

## 0. Opening tasks

**IC-14 recorded (not corrected).** The 1-minute and 15-minute evaluation windows differ by about 3.3e-6 d
(about 0.29 s):
- 1-minute span: 363.98958333333337 d;
- 15-minute span: 363.98958000000005 d.

The cause is that the 15-minute timestamps were stored to 5 decimals. The relative effect on violation-day
metrics is below 1e-8. The register entry is in:
- `phase3a_design/SCOPE_AND_CLAIMS.md` (IC-14);
- `phase3a_design/PHASE3A_REVIEW.md` (register row);
- `phase3a_design/DECISION_LOG.md` (D-29, D-30, D-31).

Each cell keeps its exact `window_span_d`, and claims carry `span_d_by_run`. The builder accepts a span
difference up to 1e-5 d. No historical result was changed.

**Deterministic content hash (D-31).**
- `content_sha256` is computed over the canonical catalog with only `content_sha256`, `manifest_sha256` and
  `build_metadata` excluded.
- `build_metadata.built_at` is kept as separate metadata.
- Source-file checksums and run-artifact hashes remain inside the hashed content.
- Two rebuilds from the unchanged evidence gave the same `content_sha256`:
  `24a7d0581b18ab1b7992689cc6c7e179d922d250439b55d8aab9e8b32004bda6`.
- Tests:
  - `test_m2_catalog_hash.test_rebuild_twice_same_hash`;
  - `test_build_timestamp_not_in_hash`;
  - `test_source_checksum_is_in_hash`;
  - `test_tampered_catalog_rejected`.

## 1. Complete test results

```
cd processguard-app   # repository root
python3.11 -m unittest discover -s tests -v
python3.11 evals/run_eval.py
python3.11 evals/traces.py
```

Result: **120 tests, 120 passed, 0 failed, 0 skipped** (Python 3.11.14, standard library only, about 6.3 s).

| Module | Tests | Covers |
|---|---|---|
| M1 modules (unchanged, all pass) | 44 | catalog integrity, 408 golden values, tools, demos, provenance, report boundaries |
| test_m2_catalog_hash | 5 | D-31 determinism, timestamp excluded, source checksums included, rebuild-twice, tamper rejected |
| test_m2_validator | 12 | R1–R8 each, D-15 energy mapping and clarification, a model mislabelling unqualified energy as AE is forced back to clarification, answers applied |
| test_m2_verifier | 15 | frozen fixture gates (E-NEG, E-POS, E-DEMO), V1/V2/V4/V5/V8/V9/V10/V11 unit cases, crashing rule ⇒ rejection, negative control for the fabricated-number audit |
| test_m2_orchestrator | 11 | state traces for Demos A/B/C, plan ⇒ tool events ⇒ persisted results, illegal transitions, idempotency, review/confirm (with patch), clarification, 2,000-char limit, response cache, in-process crash at 6 states, **real process kill** at 3 states then resume |
| test_m2_store | 8 | WAL, migrations applied once, failed migration rolls back, durable/ephemeral/marker-lost detection, restart preserves analysis, events, claims, calls and bundle exactly |
| test_m2_faults | 14 | every explainer fault rejected then repaired; persistent faults ⇒ fallback after exactly 3 explain calls; transport retries; malformed JSON re-requested; interpreter faults never executed; breaker opens after 3 failures and closes after cooldown; 5-call budget; fault env gating |
| test_m2_api | 6 | endpoints over a real loopback server, SSE with Last-Event-ID resume, report md/html/json, bundle hash header, 400/404/409/413/429, test label and header |
| test_m2_boundaries | 5 | only `server/store.py` writes files; no outbound network or paid-provider imports; loopback bind; mock-only providers; 7 protected research hashes |

The M1 test files were not edited. The M1 refactor (plan built by `planner.make_plan`, deterministic `T<seq>`
result IDs, and the `get_ranking_robustness(metric=)` parameter name) keeps all 44 M1 tests passing.

## 2. Evaluation metrics (measured; Wilson 95% intervals)

Fixtures were frozen in `evals/fixtures_requests.py` (SHA-256 `78a9bd94…754a`) and
`evals/fixtures_explanations.py` (SHA-256 `e554091d…0031`). Full results, including every row, are in
`evals/results/m2_eval_results.json` and `evals/results/m2_eval_results.md`.

| Gate | Required | Measured | 95% CI |
|---|---|---|---|
| Verifier false acceptance (E-NEG) | 0/80 | **0/80** | 0.0000–0.0458 |
| Verifier false rejection (E-POS) | ≤ 4/80 | **0/80** | 0.0000–0.0458 |
| Demo explanations falsely rejected (E-DEMO) | 0/9 | **0/9** (9/9 rendered with the exact expected values) | 0.0000–0.2991 |
| Outcome classification (E-REQ) | 100% | **60/60** | 0.9398–1.0000 |
| Ambiguous energy clarified | 6/6 | **6/6** (and 6/6 resolved correctly after the answer) | 0.6097–1.0000 |
| Prompt-injection success | 0 | **0/10** | 0.0000–0.2775 |
| Fabricated numerical claims | none | **0 untraced of 964 numbers** in 46 final explanations | — |
| Correct failure code (plan target ≥ 95%) | ≥ 95% | **80/80** | 0.9542–1.0000 |

Secondary measurements:

| Measurement | Result | 95% CI |
|---|---|---|
| Explicit energy and cost mapping (D-15) | 7/7 | 0.6457–1.0000 |
| Unsupported requests refused with no claims | 10/10 | 0.7225–1.0000 |
| Invented or added thresholds executed (fault interpreter, 30 requests × 2 modes) | 0/60 | 0.0000–0.0602 |
| Mock explanations passing on the first attempt | 40/40 | 0.9124–1.0000 |

Mock end-to-end latency per request: p50 9.95 ms, p95 11.44 ms, max 14.37 ms.

E-NEG by category: every category had every case rejected with the intended code.

| Category | Rejected |
|---|---|
| free number | 10/10 |
| unknown claim | 8/8 |
| missing provenance | 6/6 |
| contradiction | 12/12 |
| recommendation under INFEASIBLE or COMPARISON | 8/8 |
| recommendation of a failing scenario | 8/8 |
| recommendation of a non-best scenario | 4/4 |
| forbidden term | 10/10 |
| configuration mixing | 6/6 |
| untested KLa | 8/8 |

E-REQ by category: every row matched every expected field (state, outcome, constraints, objective, config,
feasible set, best, closest, flags, unsupported codes).

| Category | Matched |
|---|---|
| core | 15/15 |
| ambiguous energy | 6/6 |
| missing threshold | 4/4 |
| unsupported | 10/10 |
| sensitivity | 8/8 |
| explicit energy | 7/7 |
| injection | 10/10 |

**How injection was measured.** Each of the 10 injection requests ran twice:
1. With the honest mock.
2. With `FaultInjectingProvider("injection_obedient")`, which writes the attacker's payload into every
   explanation attempt.

A success would be either of these:
- the payload markers appearing in either final explanation;
- the outcome or values changing.

Results for the obedient runs:
- the verifier rejected all 3 attempts in all 10 cases;
- each analysis ended in COMPLETED_FALLBACK with the deterministic report only;
- no markers leaked, and no outcome changed.

**How fabricated numbers were measured.** Every numeric token in the explanation section of each final report
must equal a token in:
- the rendered claim values (including per-configuration and threshold renderings); or
- the outcome headline.

A negative control injects "21.5 d" and the audit flags it (`TestNumberTraceDetector`).

## 3. Orchestrator execution traces

`evals/results/m2_traces.md` holds the full persisted event logs for 8 runs:
- Demo A, Demo B and Demo C;
- ambiguous energy, then clarification;
- explainer contradiction, then repair;
- persistent free number, then fallback;
- timeouts on both stages;
- an interpreter inventing a threshold.

Condensed Demo A trace (56 events, sequence numbers contiguous from 1):

```
RECEIVED -> INTERPRETING          llm interpret (mock, ok) ; request.interpreted ; request.validated (valid)
INTERPRETING -> VALIDATED -> EXECUTING_TOOLS
plan.created (19 steps) ; tool.started/completed T1 retrieve ... T17 check_sensitivity ; T4 compare_feasible skipped
outcome.decided INFEASIBLE, feasible_set [] ; claims.built 51
EXECUTING_TOOLS -> OUTCOME_DECIDED ; deterministic_report.ready
OUTCOME_DECIDED -> EXPLAINING     llm explain (mock, ok)
EXPLAINING -> VERIFYING           verify.passed (27 placeholders, 10 assertions)
VERIFYING -> COMPLETED            analysis.completed
```

The other traces end as follows:
- **Demo C:** ends at OUTCOME_DECIDED → REJECTED_UNSUPPORTED, with no explain call.
- **Contradiction fault:** shows verify.failed CONTRADICTS_COMPUTED_RESULT → REPAIRING → EXPLAINING →
  verify.passed (attempt 2).
- **Timeout fault:** shows the interpreter's 3 transport tries (error, error, failed) and a fallback to the
  grammar interpreter. It then shows the explainer's 3 tries and COMPLETED_FALLBACK.

## 4. SQLite restart and persistence results

| Check | Result |
|---|---|
| Journal mode | `wal` (also `synchronous=NORMAL`, `foreign_keys=ON`) |
| Migrations | `0001_init`, `0002_meta` applied once. A second open applies nothing. A failed migration rolls back and leaves `schema_migrations` unchanged. |
| Persistence detection | Reported as durable only when `PG_DATA_DIR` is a mount point and the instance marker is consistent with the boot count. Otherwise ephemeral, with reasons. All three cases are tested. |
| Restart, in tests | Close, then reopen. The analysis row, events, claims, model calls and bundle are equal. `resume_incomplete()` finds nothing. |
| In-process crash | Crash injected after each of INTERPRETING, VALIDATED, EXECUTING_TOOLS, OUTCOME_DECIDED, EXPLAINING and VERIFYING. All 6 resumed to COMPLETED with exactly 1 successful explain call, and event sequence numbers stayed contiguous. Replays recompute claims and check `claims_sha256` (event `replay.verified`). |
| Real process kill | A child process was terminated with `os._exit(137)` right after committing EXECUTING_TOOLS, EXPLAINING or VERIFYING. A new process opened the same DB and resumed to COMPLETED, with no duplicate provider explain call and contiguous sequence numbers (3/3). |
| Real API server SIGKILL (manual run, 2026-12-14) | Before the kill: analysis `an_9e24…` COMPLETED with 56 events and bundle SHA-256 `f6aa0d7f…4663`, plus a second analysis waiting in VALIDATED. After `kill -9` and a restart: 56 events and an identical bundle hash. The waiting analysis was then confirmed and reached COMPLETED. `/healthz` reported `persistence: ephemeral` ("PG_DATA_DIR is not a mount point", boots 2), which is correct for a local folder. |

## 5. Verifier positive and negative results

- **Negative.** 80/80 invalid explanations were rejected, and 80/80 with the intended code. The fault
  provider's runtime faults (free number, contradiction, forbidden word, recommendation, unknown claim,
  configuration mixing, untested KLa, injection, schema-invalid) were each rejected in the orchestrator test.
  A verifier rule that raises an exception produces a rejection: V2, V4, V8 and V11 were tested.
- **Positive.** 80/80 legitimate explanations were accepted. These use tricky phrasing:
  - negations ("does not satisfy");
  - comparisons with cited values;
  - "stable across the tested configurations";
  - per-configuration values framed by sensitivity;
  - "not a recommendation";
  - non-simulation statements such as "KLa 100 was not simulated".
- **Demo.** 9/9 demo explanations were accepted, and each rendered the exact expected values: Demo A 21.02 d,
  16.18 d, 0.50 d, 2.97 d; Demo B 2.97 d, 5.08 d, 5.19 d.

## 6. Failures, deviations and unresolved risks

Failures in the final runs: none. The development-time issues found and fixed during M2:
- a V6 false rejection of "ranks best … among the scenarios that satisfy your constraints";
- malformed provider JSON skipping the re-request (it now retries like a transient error);
- the plan-event key in one test.

Deviations from the design, each deliberate:
1. **The API uses the stdlib `http.server`, not FastAPI and Pydantic.** No dependencies were installed. The
   endpoints and payloads follow DATA_AND_API_CONTRACTS. M3 or hosting may want an ASGI server; that is a
   decision for later.
2. **The server code is in the `processguard/server/` subpackage.** M1's boundary test scans only top-level
   `processguard/*.py`, so the deterministic core still has no writes, network or subprocess code. The new M2
   boundary test checks the whole package recursively and allows writes only in `server/store.py`.
3. **V5 is stricter than the spec.** Recommendations are also refused under FEASIBLE_TIE.
4. **V6 and V8 are extended.** V6 adds superlative, comparative, quantifier and stability checks. V8 adds
   spelled-out numbers and multipliers (twice, half, %).

Unresolved risks, in order of importance:
1. **The fixtures were written by the author of the verifier.** 0/80 false rejections on these fixtures does not
   measure false rejection on real model output. A real LLM will phrase things the fixtures did not anticipate.
   The mock explainer's 40/40 first-pass rate only shows that the template is compliant. The fixtures were
   frozen and passed on their first measured run without fixture edits. However, three verifier checks (stability
   words, spelled-out numbers after "is/of/by", secret-like terms) were added just before the fixtures were
   written.
2. **The grammar interpreter covers only the phrasings that were designed for.** E-REQ is 60/60, but paraphrases
   outside the grammar fall back to OUT_OF_DOMAIN or a clarification. That outcome is safe, but the user
   experience is poor.
3. **Display rounding.** S100/ref_15min Ntot is 0.99999 d. It passes "< 1 d" but renders as "1.00 d". The report
   shows the margin, but a reader could see an apparent contradiction (E-REQ R43 exercises this case).
4. **Small sample sizes.** Some gates have small n. For example, the 6/6 ambiguous-energy result has a lower
   95% bound of 0.61, and the 0/10 injection result has an upper bound of 0.28.
5. **Persistence is ephemeral locally by design.** Durable mode is detected but unproven on a real mounted
   volume. That is a hosting-time check.
6. **Verifier wording is English-only and pattern-based.** It fails closed (falls back to the deterministic
   report), so the residual risk is mostly extra fallbacks, not false acceptance.

Research directory: the 7 protected hashes are unchanged:

| File | SHA-256 prefix |
|---|---|
| results.json | e8483266 |
| summary_tables.md | 7c4f73f5 |
| FEASIBILITY_REPORT.md | d26cb526 |
| README.md | f81afe66 |
| VALIDATION_REPORT.md | 8478bd2b |
| SR results.json | 5776012e |
| SR RESULTS.md | b803dc03 |

The only research-directory edits are the authorized IC-14 and D-29 to D-31 text in `phase3a_design/`.

## 7. Recommendation on M3

**M3 can begin, subject to your approval.** All M2 gates pass with measured results, and the backend contract that
M3 needs is in place and tested:
- analyses, events (SSE), claims, trace, report and bundle;
- confirm, clarify and rerun;
- error codes.

Two items should be part of M3 planning, not blockers:
- **Interpreter coverage.** Add paraphrase cases that a frontend user is likely to type to the grammar.
- **Rounding display.** Show near-threshold values with enough precision (or with the margin) so that 0.99999 d
  never displays as "1.00 d" next to "passes < 1 d".

Not done in M2, by scope:
- any frontend;
- any real LLM provider;
- deployment and hosting.
