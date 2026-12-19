# ProcessGuard (application repository, milestones M1 to M3)

Research prototype. Simulation only. Not for operating a real plant.

ProcessGuard screens **previously simulated** BSM2 open-loop operating scenarios (S075, S100, S125 aeration
configurations; 4 evidence configurations) against user constraints, and produces a deterministic, fully
traceable report. The simulator is never run at request time; no interpolation and no optimizer exist.

Architecture: one staged agent with specialized deterministic stages.

- M1 contains the deterministic stages:
  - catalog;
  - tools;
  - constraint evaluation;
  - outcome;
  - ClaimBuilder;
  - report.
- M2 adds:
  - the request interpreter (MockProvider grammar), the request validator R1–R8 and the deterministic tool planner;
  - a persisted state-machine orchestrator (SQLite, WAL, migrations);
  - the claim-reference-only explainer;
  - the independent verifier V1–V11;
  - the REST API with an SSE event trace;
  - the fault-injecting test provider.

- M3 adds:
  - the React + TypeScript + Vite frontend in `web/` (request, live preview, structured builder, clarification,
    review before run, live SSE trace, results, feasibility, sensitivity, verified explanation, claim provenance,
    history), served by the Python API from `web/dist`;
  - near-threshold display (PASS/FAIL always from unrounded values; extra decimals near a limit);
  - grammar v2 with no-guessing safety nets, and form-only builder requests;
  - a local Docker setup with a named persistent volume, published on 127.0.0.1 only.

There is no real LLM provider: interpretation and explanation use the deterministic mock.

This repository is separate from the research directory. It reads research files only in
`tools/build_evidence_pack.py`, and never writes there.

## Commands (Python 3.11, standard library only)

```
python3.11 tools/build_evidence_pack.py --research-dir ../ProcessGuard-Feasibility
python3.11 -m unittest discover -s tests -v
python3.11 evals/run_eval.py          # M2 evaluation sets -> evals/results/
python3.11 evals/traces.py            # orchestrator execution traces -> evals/results/m2_traces.md
PG_DATA_DIR=./data python3.11 -m processguard.server.api --port 8000   # local API on 127.0.0.1 only
```

Frontend (Node 22; run inside `web/`):

```
npm ci
npm run build                 # -> web/dist, served by the Python API at http://127.0.0.1:8000
npm run dev                   # dev server on 127.0.0.1:5173, proxies /api to 127.0.0.1:8000
npx playwright install chromium
npx playwright test           # end-to-end tests; starts its own API on a temporary data dir
```

Docker (local only; the port is published on 127.0.0.1):

```
docker compose up -d --build                  # http://127.0.0.1:8000, history in the named volume processguard-data
python3.11 tools/persistence_check.py         # restart / stop-start / down-up check -> evals/results/persistence_check.json
docker compose down                           # keeps history; `docker compose down -v` deletes it
```

Storage is reported at `/healthz` (`persistence.mode`) and in the UI. It is `durable` only when `PG_DATA_DIR` is a
mounted volume with a consistent instance marker. Otherwise it is `ephemeral`, with reasons; a plain host directory
is reported this way too.

Golden tests read the original research `results.json` (path set with `PG_RESEARCH_DIR`, default
`../ProcessGuard-Feasibility`).

Fault injection (`PG_FAULT_INJECTION`) is honoured only with `PG_ENV=test`, and every response is then labelled.

See `docs/M1_ACCEPTANCE.md`, `docs/M2_ACCEPTANCE.md` and `docs/M3_ACCEPTANCE.md` for acceptance results.
