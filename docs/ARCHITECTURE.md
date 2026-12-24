# ProcessGuard architecture

![ProcessGuard: one staged agent with six specialized stages](img/architecture.svg)

ProcessGuard is one staged agent with six specialized stages. Two stages can use a language model: one reads the
question, one writes the explanation. The other four are deterministic code, and they decide every outcome and
produce every number. The model is never asked to compute, compare or rank.

## Stages and where they live

| Stage | What it does | Model? | Code |
|---|---|---|---|
| 1 Interpret | Turns the question into a typed request: limits, goal, scenarios, configuration. Every value keeps the words it came from (its source span). | Yes, or the offline grammar | `processguard/interpret.py`, `processguard/providers.py`, `processguard/hf_router.py` |
| 2 Validate | Rules R1 to R13. Rejects invented thresholds, unsupported asks and limits that sit inside injected instructions; asks when a request is ambiguous or uses a unit the runs do not hold; declines an empty reading. | No | `processguard/validator.py`, `processguard/request.py` |
| 3 Compute | The planner picks which stored values to look up; tools read them from the evidence catalogue. Nothing is simulated or interpolated at request time. | No | `processguard/planner.py`, `processguard/tools.py`, `processguard/catalog.py` |
| 4 Decide | Feasibility, best scenario, Pareto front, ranking robustness across the four solver configurations, and sensitivity flags. Every value becomes a frozen claim with its unit, source file, JSON path and SHA-256. | No | `processguard/outcome.py`, `processguard/analysis.py`, `processguard/claims.py` |
| 5 Explain | Writes prose that may refer to claims by id only. It has no way to type a number of its own. | Yes, or a template | `processguard/explain.py` |
| 6 Verify | Checks V1 to V12: every number must resolve to a claim, outcome words must match the decided outcome, and no unsupported claim type may appear. On failure, up to two repairs, then a deterministic report built from the same claims. | No | `processguard/verifier.py`, `processguard/report.py` |

## The state machine

```
RECEIVED -> INTERPRETING -> (AWAITING_CLARIFICATION) -> VALIDATED -> [confirm] -> EXECUTING_TOOLS
 -> OUTCOME_DECIDED -> EXPLAINING -> VERIFYING -> (REPAIRING, at most 2)
 -> COMPLETED | COMPLETED_FALLBACK | REJECTED_UNSUPPORTED | FAILED
```

Every transition is written to SQLite (WAL mode, versioned migrations) as an event before the next stage starts, and
the browser follows the same events over server-sent events. After a restart, each analysis resumes from its last
persisted state; deterministic stages are recomputed and checked against the stored claims hash, and model outputs
are reused rather than paid for twice. Each model call is reserved in a cost ledger before it is sent, so a spending
cap is checked before money is spent, not after. Code: `processguard/server/orchestrator.py`, `processguard/server/store.py`.

The app shows the decided answer as soon as the outcome is frozen, then fills in the written explanation once the
verifier passes it.

## One worked trace

Question: "Keep ammonia violations at or below 5 days and minimize aeration electricity." This is the trace the
offline rules-only mode writes for it (the live model run has the same stages, with real model calls in stages 1
and 5).

| Seq | Event | What happened |
|---|---|---|
| 1 to 2 | state changed | RECEIVED, then INTERPRETING |
| 3 to 5 | interpret | Limit: ammonia violation days at or below 5. Goal: minimize aeration energy. |
| 6 to 7 | validate | Valid; state VALIDATED |
| 9 | plan created | 19 steps: retrieve evidence, evaluate limits, compare, Pareto front, trade-offs, ranking robustness per metric, sensitivity, decide, build claims |
| 10 to 42 | tools | Each tool start and finish is its own event with a result id (T1 to T17) and the JSON paths it read |
| 44 | outcome decided | FEASIBLE_UNIQUE: only S125 passes; flagged SENSITIVE_TO_TIMESTEP (it fails the limit at a 15-minute step) |
| 46 | claims built | 53 claims frozen |
| 48 | deterministic report ready | The fallback report exists before any explanation is written |
| 50 to 52 | explain | One explanation attempt |
| 54 | verify passed | 24 claim references and 8 outcome assertions checked |
| 55 to 56 | completed | COMPLETED |

## Bounded autonomy by design

The agent may do four things on its own: ask a clarifying question, decline a question it cannot answer from the
stored runs, repair an explanation the verifier rejected, and fall back to the deterministic report. It may not
choose a threshold the user did not give, pick a meaning for an ambiguous word, estimate a value between runs, or
write a number. Those limits are enforced in code (the validator, the claim builder and the verifier), not in a
prompt, so a model that ignores its instructions still cannot change an outcome.

## Interfaces

- Web app: `web/` (React, served by the same Python server).
- HTTP API: `processguard/server/api.py` (analyses, events over SSE, claims, trace, report, evidence bundle).
- MCP: `POST /mcp` with three tools, `processguard/server/mcp.py`. They ask and read; none can confirm.
- Confirmation: `processguard/approval.py`. A waiting analysis is computed only with an approval of the one kind its
  orchestrator was built for: a browser session for the server, a typed answer for `tools/byo.py`. Offline evaluations use
  a simulated user of a kind of its own (`evals/simulated_user.py`), which the server does not accept.
