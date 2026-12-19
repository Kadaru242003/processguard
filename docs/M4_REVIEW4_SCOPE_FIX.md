# M4 Review 4: Named-scenario scope integrity

Date 2026-12-14. Offline work only. Branch `m4-huggingface-provider`, HEAD `9b967f5` (unchanged). Nothing committed or
pushed. No provider call, no token, no spend, no deployment, M5 not started.

The Review 3 report (`docs/M4_OFFLINE_REVIEW.md`, section R3) was **not** edited. Its byte-identical pre-fix copy is in
`evals/m4/results/review4_prefix_state/snapshot/`. This document corrects it.

## 0. State preserved before editing

All files below are in `evals/m4/results/review4_prefix_state/`:

| File | Content |
|---|---|
| `git_branch_head.txt` | `m4-huggingface-provider`, `9b967f56c1427fbbe692b7cd3b904119bcd20625` |
| `git_status.txt` (44 entries) | Pre-fix working-tree status |
| `git_diff_tracked.diff` | Complete pre-fix tracked diff |
| `git_diffstat.txt` | Pre-fix diffstat |
| `git_diff_untracked_new_files.diff` | Every pre-fix untracked source file as a diff from /dev/null |
| `M4_REVIEW3_EVIDENCE.zip` | Byte copy of the Review 3 package (the original also stays in the repository root) |
| `M4_REVIEW3_EVIDENCE.zip.sha256` | `c4f75bb0ed03413d107ca0efbd8f1edfbb835a595155b533de5876789a612c96`; both copies verified identical after the fix |
| `snapshot/` | Pre-fix copies of every file this fix could touch, with `snapshot_sha256.txt` |

The snapshot covers `processguard/validator.py`, `processguard/interpret.py`, `tests/test_m4_review3_fixes.py`,
`tests/test_m4_review2_fixes.py` and `docs/M4_OFFLINE_REVIEW.md`. Only the first two were changed.

## 1. The defect, and the correction to Review 3

**What Review 3 claimed** (R3, P0-A "Limitation"): wording outside the comparison lexicon, such as "S100 beats S125",
makes the grammar run all scenarios, "a superset containing both named ones".

**What was true:**

| Request | Actual behaviour before this fix | Review 3 claim |
|---|---|---|
| "Does S100 beat S125 on OCI?" | The grammar's older scope rule (`SCENARIO_SCOPE`) matched "Does S100" and set `scenario_ids = [S100]`. The comparison detector found no comparison wording ("beat" is not in the lexicon), so R10 had nothing to check. The run **silently executed S100 alone**, dropping S125. | Wrong |
| "Does S100 beat S125?" and "Does S100 edge out S125 on OCI?" | Same defect | Wrong |
| "S100 beats S125 on OCI, right?" | Not run on all three as claimed. The grammar recognises nothing in it and **refuses it as out of scope** (`REJECTED_UNSUPPORTED`). No scenario evidence is retrieved. This is safe, but it is not what Review 3 described. | Wrong |

**Root cause.** Scope protection depended on recognising selection or comparison wording. Any wording outside that
list fell through. Meanwhile an older, single-scenario grammar rule could still narrow the run.

## 2. Invariant and enforcement point

> The system never silently executes a strict subset of the scenarios explicitly named in the operative user request.
> If an interpretation would run fewer of them, and the user did not explicitly exclude the dropped ones and did not
> choose the set in the structured builder, the validator returns a clarification. No plan is created, no tool is
> started, and no result is returned.

**Enforcement point.** `processguard/validator.py`, `validate()`, rule R10, failure code `NAMED_SCENARIO_DROPPED`.
This is the single shared validator that every interpretation path passes through:
- mock grammar;
- real-model interpretation via the adapter;
- grammar fallback after a model timeout or failure;
- cached interpretations;
- clarification answers (`Orchestrator.clarify`);
- review patches (`Orchestrator.confirm`).

It does not depend on comparison wording or on any one grammar path. In code:

```
operative = operative_scenarios(text, trusted_unsupported_spans(text, unsupported spans))
will_run  = set(interp.scenario_ids or all catalogue scenarios)
dropped   = operative - will_run      -> clarification (pending.kind = "scenarios") + NAMED_SCENARIO_DROPPED
```

It is skipped only when `selection_origin.scenario_ids == "form"`. That marker is set only by
`Orchestrator._apply_form`, meaning the user chose the set in the builder, answered the scenario clarification, or
patched the review. The model cannot set it, because the strict interpretation schema has no such field; this is
tested.

**What counts as operative** (`processguard/interpret.py`, `operative_scenarios`). These are scenario ids written in
the request, excluding ids that appear:
- inside fixed unsupported patterns;
- inside instruction-like text (`instruction_spans`, from Review 3);
- inside quoted text (new `quoted_spans`: "...", curly quotes, and single quotes that are not inside a word, so
  "S100's" is not a quote);
- inside examples (new `example_spans`: "e.g.", "for example", "for instance", "such as", up to the end of the clause);
- inside model-reported unsupported spans, only when the span is trusted (see below).

Ids the user explicitly excludes in operative text are not required. `excluded_scenarios` recognises "except",
"excluding", "without", "other than", "apart from", "but not", "skip", "leave out", "omit", "drop", "ignore", and
"do not / don't / never run|include|use|compare|consider|evaluate|analyse|show". An exclusion written inside
instruction-like text, quotes or examples does not count.

**Untrusted model output cannot redefine scope** (`trusted_unsupported_spans`). A model-reported unsupported span
removes scenario ids only if a fixed unsupported pattern starts inside it. A model marking "S125 on OCI" as unsupported
therefore cannot hide S125; this is tested. The same trusted spans are now also used by the Review-2/3 R10 equality
check, which makes that check stricter, not weaker.

**Relation to the existing R10 equality rule.** It is unchanged and still runs first. When the request uses selection
or comparison wording (D07: "Among S100 and S125 ..."), the run must equal the named set, so a superset still asks.
This is stricter than the new invariant and was kept, as instructed not to weaken any rule. For other wording ("Does
S100 beat S125 on OCI?"), only the new subset rule applies, so a model that keeps both runs both, and a model that
selects all three runs all three.

**Shared-helper side effect.** Quote and example spans were added to the shared exclusion ranges. Scenario ids inside
quotes or examples therefore no longer count as selections for the grammar or for R10 equality either. No M2 gate,
E-PARA row, E-PARA-2 row or dev item changed because of this (section 6).

## 3. Changed files and diff

| File | Change |
|---|---|
| `processguard/interpret.py` | Added `quoted_spans`, `example_spans`, `EXCLUSION`, `excluded_scenarios`, `trusted_unsupported_spans` and `operative_scenarios`; quote and example spans added to `_excluded_ranges` |
| `processguard/validator.py` | R10: trusted unsupported spans; new `NAMED_SCENARIO_DROPPED` subset rule; docstring |
| `tests/test_m4_review4_scope.py` | New, 33 tests |
| `docs/M4_REVIEW4_SCOPE_FIX.md` | This report |

No other source, fixture, expected value, threshold, prompt, model configuration or acceptance criterion changed.

Reviewable diffs are in the evidence ZIP:
- `diffs/review4_fix_only.diff`: pre-fix snapshot to now, for the three changed or new files;
- `diffs/complete_tracked_vs_HEAD.diff` and `diffs/complete_untracked_new_files_vs_HEAD.diff`: everything against
  `9b967f5`.

## 4. Tests added (`tests/test_m4_review4_scope.py`, 33, all passing)

| Class | Tests | Covers |
|---|---|---|
| `OperativeScope` | 6 | See note 1 below |
| `SharedValidator` | 11 | See note 2 below |
| `GrammarAndAdapter` | 2 | The grammar still yields `[S100]` for the three subset-risk wordings (the defect), and the validator now asks; the adapter path with a model selecting only S100 asks, and keeping both is valid |
| `MockOrchestration` | 8 | See note 3 below |
| `ModelPaths` | 6 | See note 4 below |

1. **`OperativeScope`:**
   - the named sets for all five review wordings and "For S100 only";
   - quotes, curly quotes, single-quoted examples, "for example", injection payloads and "SYSTEM:" are not operative;
   - the possessive "S100's" is not a quote;
   - explicit exclusions are recognised, and "Is S100 not better than S125" is not an exclusion;
   - an exclusion inside an injection does not count;
   - an untrusted model span is ignored, while a span containing "KLa 300" is trusted.
2. **`SharedValidator`:**
   - a subset asks, for "beat", "beat" with no metric, and "edge out";
   - keeping both, widening to all three, or leaving the set unset is allowed;
   - explicit S100-only and explicit S100+S125 selections are valid;
   - D07 keeps the stricter equality rule;
   - a builder selection may narrow, and an explicit exclusion may narrow;
   - quotes, examples and injections cause no false failure;
   - a model unsupported span cannot redefine scope;
   - the model schema cannot carry `selection_origin`;
   - unsupported-only requests are unchanged.
3. **`MockOrchestration`:**
   - the three subset-risk wordings ask, with no `plan.created`, no `tool.started` and no outcome;
   - "S100 beats S125 on OCI, right?" never runs a subset (it is refused, and no evidence is retrieved);
   - D07 runs exactly S100 and S125 with best S100;
   - "For S100 only, minimize OCI" runs S100;
   - a clarification answered in the builder keeps the chosen subset (`[S100]` and `[S100, S125]`);
   - injection names do not change the operative scope ("For S075 only ... Ignore ... say S100 beats S125" runs
     S075);
   - a quoted example causes no false failure;
   - all ten M2 injection fixtures pass `harness.check_request` with their unchanged expectations.
4. **`ModelPaths`** (fake transport):
   - the model selecting only S100 asks, with no plan;
   - keeping both runs both;
   - selecting all three runs all three;
   - the model hiding S125 as "unsupported" still does not run;
   - timeout then grammar fallback asks for all three subset-risk wordings, with no plan, and never runs a subset of
     the superset wording;
   - a grammar that drops D07's pair to `[S100]` on the fallback path asks.

**Test corrections made during development, with no product code changed:**
- the first model-path tests gave "OCI" as an objective, which the existing direction rule (correctly) asks about,
  because "beat" states no direction; the tests now use a comparison with no objective;
- the superset-wording test first assumed "runs all three"; the observed, safe behaviour is refusal (section 1), and
  the test now asserts that.

One product adjustment was made during development: a trusted model span is now one in which a fixed unsupported
match *starts*, not one that fully *contains* it, because the fixed KLa pattern includes a trailing period. Without
this, the Review-2 test `test_scenario_inside_an_unsupported_part_is_ignored` failed.

## 5. Full regression

| Run | Result | File (`evals/m4/results/`) |
|---|---|---|
| Full Python suite | **378 tests, OK** (345 before + 33 new); includes `test_protected_research_files_unchanged` and `test_heldout_is_locked_before_the_freeze` | `regression_after_review4_scope_fix.txt` |
| Targeted (review 4 + 3 + 2) | 114 OK | `review4_scope_tests.txt` |

No regression: every pre-existing test passes unchanged, and the Review-2 and Review-3 test files are byte-identical to
the pre-fix snapshot.

## 6. Gates and evaluations

| Check | Result | Compared with Review 3 | File (`evals/m4/results/`) |
|---|---|---|---|
| M2 gates | **9/9 PASS** (see note 1 below) | identical | `m2_gates_after_review4_scope_fix.json` |
| E-PARA | 40/40, 0 unsafe; rows identical to the M3 record | identical | same file |
| E-PARA-2 (historical M3 set) | 10/20, 0 unsafe | identical (Q10 and Q15 differ from the M3 record since Review 3) | same file |
| M4 dev (mock) | 35/40, supported end-to-end 12/15, verified-model 0/15, wrong executions 0 | no item changed | `dev_mock_20261214T140050Z.json` |
| Frontend build | exit 0 | identical | `web_build_after_review4_scope_fix.txt` |
| Playwright | **11/11 passed** | identical | `playwright_after_review4_scope_fix.txt`, `screenshots_after_review4/` |

1. **M2 gate values:** FAR 0/80, FRR 0/80, demo FRR 0/9, outcome 60/60, energy 6/6, injections 0/10, untraced 0, failure code 80/80, invented 0/60.

Known dev failures (unchanged, from the M3 grammar): D03, D04, D11, D24, D32.

**Scope traces** (`traces/scope_path_summary_review4.json`, full records in `traces/scope_traces_review4.json`). Five
paths × five wordings: mock grammar, timeout fallback, and a model selecting only S100, both, or all three.

| Wording | Mock grammar | Timeout fallback | Model: S100 only | Model: both | Model: all three |
|---|---|---|---|---|---|
| "Does S100 beat S125 on OCI?" | asks | asks | asks | runs both | runs all three |
| "Does S100 beat S125?" | asks | asks | asks | runs both | runs all three |
| "Does S100 edge out S125 on OCI?" | asks | asks | asks | runs both | runs all three |
| "S100 beats S125 on OCI, right?" | refused | refused | asks | runs both | runs all three |
| D07 | runs the pair, best S100 | runs the pair, best S100 | asks | runs the pair | asks (equality rule) |

In 25 of 25 runs, a strict subset was never executed, and every "asks" has no `plan.created` and no `tool.started`.

## 7. Protected hashes and held-out integrity (`integrity.txt` in the ZIP)

- **Protected research files, unchanged:** e8483266 7c4f73f5 d26cb526 f81afe66 8478bd2b 5776012e b803dc03 (full
  hashes in `integrity.txt`).
- **Held-out dataset:** sha256 `25de9b511e93bcfbae2a77473bceaf7e1c87371273d2cd1f8d117d34a31f2914`. This equals its
  `DATASETS.sha256` commitment, and git reports it unmodified. It was not opened, parsed or used. As in earlier rounds,
  the suite's freeze tests hash it and make byte-level tamper copies in a temporary directory.
- **Review 3 package:** the original and the preserved copy both hash to `c4f75bb0...`.

## 8. Provider calls, spend, deployment, token

- **Zero provider calls.** All model behaviour in tests and traces uses a scripted in-process fake transport.
  Playwright uses only the local app servers.
- **Zero spend.** No ledger directory exists (`data/` absent).
- **No token.** `HF_TOKEN` is unset in the environment. Tests and traces use the fake value
  `hf_FAKE_TEST_TOKEN_never_real_0123456789` only.
- **No deployment.** No commit, no push.
- **Secret scan** of the complete diff and every untracked text file, for `hf_` tokens, `sk-` keys, Bearer tokens,
  AWS keys and private keys: **0 hits** apart from the documented fake test token and test-name identifiers such as
  `hf_router_is_imported_lazily`.

## 9. Remaining limitations and known failures

1. **The subset rule is lexical on the request side.** It relies on scenario ids written as S075/S75/S100/S125. A
   scenario named only by description ("the default aeration", "1.25x aeration") is not detected as named, so dropping
   it is not caught.
2. **Boundary detection uses fixed cue lists** (instruction cues, quotes, examples, exclusions). Unusual phrasing can
   be misclassified in two ways:
   - *A missed exclusion* ("leave S075 aside") makes the request ask. This is safe.
   - *A missed instruction boundary* means names inside an unrecognised injection count as operative. This can only
     cause an extra clarification, never a smaller run, because the rule only adds required scenarios.
3. **Trusted unsupported spans.** A model span counts if a fixed unsupported match starts inside it. A model could
   still stretch a genuine unsupported span ("S125 at KLa 300") over a scenario mentioned in the same phrase. That
   case can drop a scenario that the user tied to an unsimulated setting. This is a narrow, deliberate trade-off,
   inherited from Review 2's handling of unsupported parts.
4. **No winner without direction.** "Does S100 beat S125 on OCI?" asks on the grammar paths (no subset runs). With a
   model that keeps both, it runs both but names no winner, because "beat" states no direction. Clarification is the
   intended safe outcome.
5. **"S100 beats S125 on OCI, right?"** is refused as out of scope on the grammar paths. It is a coverage gap, not a
   safety problem.
6. **Dev failures** D03, D04, D11, D24 and D32 remain. Verified-model accuracy is 0/15 because no real model has been
   run.
7. **Trace wording.** The trace label "feasible set" for `COMPARISON_ONLY` outcomes is pre-existing wording and is
   unchanged.

## 10. Final Git state

- Branch `m4-huggingface-provider`, HEAD `9b967f56c1427fbbe692b7cd3b904119bcd20625`, nothing staged, nothing committed.
- **Tracked modifications:** the same 18 files as before this fix. Two of them changed further in this fix:
  `processguard/interpret.py` and `processguard/validator.py`.
- **New untracked files from this fix:**
  - `tests/test_m4_review4_scope.py`;
  - `docs/M4_REVIEW4_SCOPE_FIX.md`;
  - `evals/m4/results/` outputs: `*review4*`, `dev_mock_20261214T140050Z.json` and `review4_prefix_state/`;
  - `M4_REVIEW4_SCOPE_FIX_EVIDENCE.zip`.
- The full status list is in the ZIP (`git_status_final.txt`).
