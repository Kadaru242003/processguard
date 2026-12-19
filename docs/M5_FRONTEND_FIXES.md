# M5 frontend fixes: the four P0 competition-readiness items

Date 2026-12-14. Scope: only the four P0 items in `docs/M5_READINESS_ASSESSMENT.md`.

- No provider call, no token, no Hugging Face spend, no deployment, no commit, no push.
- No prompt, model configuration, `SELECTED`, `FREEZE.json`, scoring, fixture or acceptance-criterion change.

Branch `m4-huggingface-provider`, HEAD `9b967f5` (unchanged). The pre-fix state and copies of every file this work
touched are in `evals/m4/results/m5_prefix_state/`. The reviewable diff is `evals/m4/results/m5_p0_fix.diff`.

## 1. Changes

### P0-1: model identity and per-analysis model usage are shown as they are

**Before:**
- the header always said "Model: deterministic mock" (hard-coded in `App.tsx`);
- Run facts showed the *configured* provider, not what answered;
- the per-analysis `model_usage` the server already computed was never displayed;
- the trace and the explanation subtitle read as if an AI model wrote template text.

**After:**

| Where | Now shows |
|---|---|
| Header (`App.tsx`, `labels.headerModelLabel`) | Read from `/healthz`: "Model: none (deterministic)" for the mock; the configured id (e.g. `Qwen/Qwen4-35B-A3B:deepinfra`) for the Hugging Face provider; "unavailable, rules in use" (amber) when the circuit breaker is open; "test fault injection" in test builds. The tooltip says that each analysis shows whether the model actually answered. |
| Run facts (`Analysis.tsx`, `labels.modelSourceLabel`) | One line per stage from the server's `model_usage` (see note 1 below). Test ids `model-usage-interpret` and `model-usage-explain` carry `data-source`. |
| Explanation subtitle (`Results.tsx`) | "The words around them were written by a deterministic template (no AI model)" or "… by the AI model (<id>)" |
| Trace (`Trace.tsx`) | "Template call / Template returned" for the mock, "Model call / Model returned" for a real provider. A real response adds "model and provider identity verified" or "identity not confirmed by the router" (amber). |
| Backend (`server/api.py`) | `/healthz` adds `"model"`, the configured provider's model attribute. It is a read-only attribute, so there is no network call and no token use. |

1. **The four Run facts sources:**
   - `real_model`: "AI model <id>, identity verified" (green);
   - `real_model_unverified`: "… identity not confirmed by the router" (amber);
   - `mock`: "No AI model: deterministic rules" (interpretation) or "No AI model: a deterministic template" (explanation);
   - `deterministic_fallback`: "AI model unavailable (<reason>); … used instead" (amber);
   - `not_called`: "Not needed for this result".

### P0-2: a comparison is not described as a feasibility check

**Before:** the trace row for `outcome.decided` always said "feasible set: S100, S125, best S100", including for
`COMPARISON_ONLY`, where no limit is evaluated.

**After (`Trace.tsx`, `outcomeDesc`):**
- For `COMPARISON_ONLY` the row reads **"Outcome: comparison of the tested scenarios"**, with the detail "compared S100, S125; no limits were checked; ranked first on your objective: S100" (the ranking part only when there is a winner).
- Feasibility outcomes are unchanged.
- The persisted event payload is unchanged; only its wording on screen differs.

### P0-3: ties and immaterial differences are not winners

**Before:** the All Metrics "Lowest" column showed the ranking claim's `best` for every metric. In D07 that declared:
- **S100** for mixing energy (768.0 vs 768.0) and COD violation time (identical values);
- **S125** for BOD5 over a one-minute difference.

**After (`Results.tsx`, `lowestVerdict`):** the cell uses only existing claim fields. These are the ranking claim's
`detail.tied_with_best` and `detail.best_is_material` (from the catalogue materiality threshold in
`tools.compare_scenarios`), plus the metric_value claims:

| Ranking claim | Cell |
|---|---|
| `best_is_material` true | the winner, as before (bold) |
| not material, and the tied values are identical | **Tie** |
| not material, and the values differ | **No material difference** (tooltip: which scenarios, and that the lowest is only numeric) |

The value cells are no longer bolded for a non-material "winner". Clicking the cell still opens the ranking claim's
provenance. Claims, the verifier and the deterministic report are unchanged.

**D07 now shows:**
- **Tie:** mixing energy, COD;
- **No material difference:** pumping energy, suspended solids, BOD5;
- **Winners, unchanged:** EQI S100, OCI S100, aeration energy S100, ammonia S125, total nitrogen S100.

### P0-4: Docker named-volume storage for the final demo

**New file `docker-compose.demo.yml`.** The M3 `docker-compose.yml` is unchanged.

| Setting | Value | Why |
|---|---|---|
| Compose project | `processguard-demo` | Separate from the M3 stack (`processguard-app`), so neither treats the other as an orphan |
| Container, image | `processguard-demo`, `processguard:m5-demo` | Runs alongside the M3 container |
| Port | `127.0.0.1:8080:8000` | Loopback only; does not collide with M3 on 8000 |
| Storage | Named volume `processguard-demo-data` mounted at `/data` (`PG_DATA_DIR`) | `/data` is a real mount, so `/healthz` reports `durable`. History, the instance marker and the paid-call ledger (`/data/m4_usage_ledger.sqlite`) survive restart and recreate. |
| Healthcheck | Healthy only if `/healthz` reports `persistence.mode == "durable"` | An ephemeral demo cannot go unnoticed |
| Model | `PG_LLM_MODE=${PG_LLM_MODE:-mock}` and `HF_TOKEN` passed **by name only** | No secret in the file. HF mode still needs `SELECTED`; until then the app serves the mock and says why. |

**Commands:**

```bash
docker compose -f docker-compose.demo.yml up -d --build
```

```bash
curl -s http://127.0.0.1:8080/healthz
```

```bash
docker compose -f docker-compose.demo.yml down
```

`down -v` also deletes the demo volume and all demo history.

**Local verification** (`evals/m4/results/m5_docker_demo_check.txt`; loopback, mock mode, `HF_TOKEN` unset):

| Step | Result |
|---|---|
| Build and start | healthy, `durable`, `data_dir /data`, boots 1, model `grammar-template-v1` |
| One D07 analysis | `COMPLETED`, `model_usage` interpret `mock`, explain `mock` |
| `docker compose restart` | `durable`, boots 2, analysis still `COMPLETED` |
| `down` (volume kept), then `up` | `durable`, boots 3, analysis still `COMPLETED` |
| Screenshot from the demo stack | `m5_D07_demo_stack_durable.png`: header "Storage: durable", "Model: none (deterministic)" |
| Cleanup | I stopped the container I started and removed its test volume, which held only that test analysis. The image `processguard:m5-demo` is kept. The existing M3 container `processguard` (port 8000, volume `processguard-data`) was not touched and is still running. |

**For the real demo host**, the same rule applies: `PG_DATA_DIR` must be a persistent mounted volume. A host without
persistent mounted storage will honestly show "ephemeral", so choose the host accordingly. This was not deployed.

## 2. Tests

### New Python tests (`tests/test_m5_frontend_fixes.py`, 14, all passing; output in `m5_p0_tests.txt`)

| Class | Tests | Covers |
|---|---|---|
| `HealthReportsTheConfiguredModel` | 2 | Mock reports `grammar-template-v1`. An `HFRouterProvider` reports `Qwen/Qwen4-35B-A3B:deepinfra` with a transport that fails if it is ever called, which proves no network use. |
| `PerAnalysisModelUsage` | 2 | `mock`/`mock` for D07; `real_model`, `real_model_unverified` (no identity headers) and `deterministic_fallback` with reason `LLM_TIMEOUT`, all through the scripted fake router |
| `RankingClaimFieldsForTies` | 3 | A Python mirror of `lowestVerdict` over the real D07 claims: ME and COD are exact ties, material winners are unchanged, and no hair-split difference is a winner unless it is material |
| `FrontendSources` | 3 | The header no longer hard-codes "deterministic mock"; the comparison branch shows no "feasib…" wording; Run facts read `summary.model_usage` |
| `DemoStorageConfig` | 4 | Named volume at `/data`; separate project, container and volume from M3; loopback port and durable healthcheck; `HF_TOKEN` passed by name only, no token-like string, mock default |

### New Playwright test (12th, in `web/e2e/workflows.spec.ts`)

"M5 P0: model identity is shown as it is, comparisons are not feasibility checks, ties are not winners". On D07 it
asserts:
- the header model label;
- both `model-usage-*` sources and texts;
- the explanation writer;
- "Template returned: explain", and no "Model call / Model returned";
- the comparison trace wording, and no "feasible set";
- Tie ×2, No material difference ×3, and the unchanged winners.

**Development note.** The first Playwright run failed this new test, because I asserted "Template call: explain". The
earlier D07 test had run the same question, so this run was served from the analysis cache and has no call row. That
was a test mistake, not a product defect. I changed the assertion to "Template returned: explain" and kept the
negative checks. The failed run is preserved as `playwright_after_m5_p0_fixes_run1_failed.txt`.

## 3. Regression results (all in `evals/m4/results/`)

| Check | Result | Compared with Review 4 | File |
|---|---|---|---|
| Full Python suite | **392 tests OK** (378 + 14 new), including `test_protected_research_files_unchanged` and `test_heldout_is_locked_before_the_freeze` | no regression | `regression_after_m5_p0_fixes.txt` |
| M2 gates | **9/9 PASS** (FAR 0/80, FRR 0/80, demo 0/9, outcome 60/60, energy 6/6, injections 0/10, untraced 0, code 80/80, invented 0/60) | identical | `m2_gates_after_m5_p0_fixes.json` |
| E-PARA | 40/40, 0 unsafe; rows identical to the M3 record | identical | same file |
| E-PARA-2 | 10/20, 0 unsafe | identical | same file |
| M4 dev (mock) | 35/40, supported end-to-end 12/15, wrong executions 0, invented 0, untraced 0 | identical | `dev_mock_20261214T182826Z.json` |
| Frontend type-check and build | `tsc` exit 0; `npm run build` exit 0 | | `web_build_after_m5_p0_fixes.txt` |
| Playwright | **12/12 passed** (11 existing + 1 new) | no regression | `playwright_after_m5_p0_fixes.txt` |

## 4. Screenshots (`evals/m4/results/screenshots_after_m5_p0/`)

- `m5_D07_after_p0_fixes.png`: D07 after the fixes, from the Playwright test server, which uses a temporary folder and therefore correctly shows "Storage: ephemeral". It shows:
  - "Model: none (deterministic)";
  - Run facts "Interpretation: No AI model: deterministic rules" and "Explanation: No AI model: a deterministic template";
  - the trace "Outcome: comparison of the tested scenarios";
  - Tie and No material difference in All metrics.
- `m5_D07_demo_stack_durable.png`: the same D07 page from the Docker demo stack, showing "Storage: durable".
- The other eight are the standard M3 and M4 screenshots from this Playwright run. The tracked originals in `docs/screenshots/` were restored with `git checkout`.

## 5. Integrity (`evals/m4/results/m5_p0_integrity.txt`)

- **Protected research files unchanged:** e8483266 7c4f73f5 d26cb526 f81afe66 8478bd2b 5776012e b803dc03.
- **Held-out dataset:** `25de9b511e93bcfb…`. It matches `DATASETS.sha256` and was hashed only, never read.
- **M4 evidence packages unchanged:**
  - `M4_REVIEW3_EVIDENCE.zip` `c4f75bb0…`;
  - `M4_REVIEW4_SCOPE_FIX_EVIDENCE.zip` `5e00f0b2…`.
- **Not modified by M5:** prompts, `model_config.py` (`SELECTED = None`), `scoring.py`, `run_m4_eval.py`, `freeze.py`, the probe script, `hf_router.py`, `budget.py`, `llm_contract.py`. Their modification times all predate the Review 4 package. `FREEZE.json` does not exist.
- **Token and spend:** `HF_TOKEN` is unset; there is no ledger (`data/` absent); zero provider calls.
- **Secret scan** of the diff and the untracked text files: no token-like strings, other than the documented fake test token.

## 6. Remaining issues

1. **Trace readability (P1-5, not in scope).** The trace still shows tool numbers, JSON-path counts, milliseconds and raw state names. Long details are cut off at the panel width; the full text is in the DOM.
2. **`COMPARISON_ONLY` raw code (P1-6)** is still the first word on the result card.
3. **Live preview (P1-7)** is rules-only and is not yet labelled as such for real-model mode.
4. **Trade-off highlight (P1-8):** "Not constrained in your request" stays as ten lines.
5. **The header shows the configured model, not a verified one.** Verification is per response and appears in Run facts and the trace. This is intentional, because the server cannot know identity before a call.
6. **No real-model rendering has been seen.** The `real_model*` and `deterministic_fallback` labels are covered by API tests and the Python mirror, but no Playwright run uses a real or scripted HF provider in the browser.
7. **Demo hosting is not chosen or deployed.** Only the local Docker configuration is prepared and verified.
8. **Unchanged from M4:** dev failures D03, D04, D11, D24 and D32; verified-model accuracy 0/15 because no live model has been run.

## 7. Files

- **Changed:**
  - `processguard/server/api.py`;
  - `web/src/App.tsx`, `web/src/api.ts`, `web/src/labels.ts`;
  - `web/src/pages/Analysis.tsx`;
  - `web/src/components/Trace.tsx`, `web/src/components/Results.tsx`;
  - `web/e2e/workflows.spec.ts`.
- **New:**
  - `docker-compose.demo.yml`;
  - `tests/test_m5_frontend_fixes.py`;
  - `tools/rerun_m2_gates_new_file.py`: a durable copy of the M2-gate and E-PARA rerun used in M4 and M5. It writes only a new file under `evals/m4/results/` and refuses existing names. It was checked once, producing `m2_gates_handoff_tool_check.json` (9/9, E-PARA 40/40, E-PARA-2 10/20).
  - `docs/M5_FRONTEND_FIXES.md`, `docs/PROJECT_HANDOFF.md`;
  - `evals/m4/results/` outputs named `*m5*`, plus `dev_mock_20261214T182826Z.json`.
