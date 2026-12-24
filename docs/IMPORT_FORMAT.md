# Bring your own simulation results: the `processguard-runs/1` format

ProcessGuard can screen simulation results you produced yourself, with the same pipeline, the same evidence trail and
the same verifier as the built-in runs. This page is the whole contract: what the file must hold, what is refused and
why, and what ProcessGuard does and does not claim about an upload.

Two ways to use it:

- **Public demo:** the "Your results" page (`/upload`). Each file is stored for 24 hours, readable only by the visitor
  who uploaded it, and every question about it counts against a separate model budget (below).
- **Command line, offline:** `python3 tools/byo.py FILE "QUESTION" [--scenarios ID,ID] [--bundle OUT.json] [--json]`. A question that
  names or narrows scenarios is shown at the terminal with its exact scenarios and what will be computed, and runs only
  after you type `yes`. `--scenarios` proposes a set; you still confirm it. In a pipe or a script nothing is computed and
  the exit code is 3. Nothing is stored. The model stage uses the offline mock unless `PG_LLM_MODE=hf` is set.

The machine-readable schema is [`import_format.schema.json`](import_format.schema.json) (JSON Schema 2020-12). It is
generated from `processguard/upload.py`, and a test keeps the two equal. The schema cannot express every rule below;
the import code is the authority.

## What ProcessGuard claims, and what it does not

- Every value is used exactly as the file gives it. ProcessGuard does **not** check how the simulation was run, and it
  never converts units, recomputes, estimates or interpolates a value.
- Answers about an upload are **simulation only**. They are not plant data and not advice for operating a real plant.
- Effluent violation results are compared with the BSM2 benchmark limits **only** when the file declares exactly those
  limits for every component it reports violations for. Otherwise the answer says that the file's own limits were used
  and that results cannot be compared with the built-in runs.
- The built-in ranking-robustness experiment does not apply to uploads. Result stability is checked between the file's
  two timesteps only.

## An example

`evals/byo/uploads/sweep_four_levels.json` is a complete file (four aeration levels from the 21-level sweep). Its shape,
with most metrics left out:

```json
{
  "format": "processguard-runs/1",
  "protocol": "BSM2",
  "simulator": "bsm2-python 0.0.16, open loop, MATLAB reference routing",
  "evaluation_window_d": {"start_d": 245.0, "span_d": 363.98958333333337},
  "effluent_limits_g_m3": {"COD": 100.0, "Ntot": 18.0, "SNH": 4.0, "TSS": 30.0},
  "units": {"EQI": "kg PU/d", "OCI": "dimensionless", "AE": "kWh/d", "PE": "kWh/d", "ME": "kWh/d",
            "viol_days_SNH": "d"},
  "scenarios": [{"id": "R080", "label": "0.80x aeration"}, {"id": "R140", "label": "1.40x aeration"}],
  "configs": [{"key": "A", "timestep_min": 1}, {"key": "B", "timestep_min": 15}],
  "values": {
    "R080/A": {"EQI": 10014.78, "OCI": 8359.15, "AE": 3200.0, "PE": 440.88, "ME": 768.0, "viol_days_SNH": 313.5},
    "R080/B": {"...": "one object per scenario and config, holding every metric listed in units"}
  }
}
```

## Fields

| Field | Required | Rule |
|---|---|---|
| `format` | yes | Exactly `"processguard-runs/1"`. |
| `protocol` | yes | Exactly `"BSM2"`. EQI and OCI are BSM2-defined indices, so only BSM2-protocol evaluations are accepted. |
| `simulator` | no | A short note, at most 80 letters, digits, spaces or `.,()x%/+:-`. Shown to you, never sent to the model. |
| `evaluation_window_d` | yes | `start_d` from 0 to 100000 and `span_d` from 1 to 3660 days. Violation durations may not exceed the span. |
| `effluent_limits_g_m3` | yes | The limit (g/m3, above 0, at most 10000) for every component that has violation metrics. Components: SNH, Ntot, TSS, COD, BOD5. |
| `units` | yes | The unit of every metric in `values`, exactly as listed below. Values are never converted, so a different unit is refused. |
| `scenarios` | yes | 2 to 12 scenarios. `id` is one capital letter and 2 or 3 digits (`R080`); ids that read as the same id (`R080` and `R80`) are refused. `label` is 1 to 40 letters, digits, spaces or `.,()x%-`, shown to you and never sent to the model. |
| `configs` | yes | Exactly `{"key": "A", "timestep_min": 1}` and `{"key": "B", "timestep_min": 15}`. Both timesteps are required, so every answer reports whether it holds at both. |
| `values` | yes | One object per scenario and config, keyed `"<id>/<key>"` (`"R080/A"`), each holding exactly the metrics in `units`, as numbers. |

### Metrics and units

Required in every file: `EQI` (`kg PU/d`), `OCI` (`dimensionless`), `AE`, `PE`, `ME` (`kWh/d`), and at least one
violation-duration metric (`viol_days_<component>`). The rest are optional; a question about a metric the file does not
hold is declined by name.

| Metrics | Unit | Plausible range |
|---|---|---|
| `SP` | `kg TSS/d` | -1e7 to 1e7 |
| `EC` | `kg COD/d` | -1e7 to 1e7 |
| `MP` | `kg CH4/d` | -1e7 to 1e7 |
| `AE`, `PE`, `ME`, `HE` | `kWh/d` | 0 to 1e7 |
| `EQI` | `kg PU/d` | -1e7 to 1e7 |
| `OCI` | `dimensionless` | -1e7 to 1e7 |
| `viol_days_<c>` | `d` | 0 to `span_d` |
| `viol_events_<c>` | `events` | whole numbers, 0 to 100000 |
| `viol_pct_<c>` | `%` | 0 to 100 |
| `fw_mean_SNH`, `fw_mean_SNO`, `fw_mean_TKN`, `fw_mean_Ntot`, `fw_mean_COD`, `fw_mean_BOD5`, `fw_mean_TSS`, `p95_SNH`, `p95_Ntot`, `p95_TSS` | `g/m3` | 0 to 100000 |

`<c>` is one of SNH, Ntot, TSS, COD, BOD5. Derived metrics (such as the aeration, pumping and mixing energy subtotal)
are computed from the values you give, never taken from the file.

## Parsing and limits

- At most 64 KB, UTF-8, one JSON object, nested at most 4 levels.
- Duplicate keys, `NaN`, `Infinity` and booleans in place of numbers are refused.
- A visitor may hold 3 files at a time; the demo holds at most 200 (the oldest is deleted first).

## Refusal codes

A refused file is never stored. The message says where the problem is and never repeats the file's text.

| Code | Meaning |
|---|---|
| `EMPTY` | The file is empty. |
| `TOO_LARGE` | The file is larger than 64 KB. |
| `NOT_UTF8` | The file is not UTF-8 text. |
| `NOT_JSON` | The file is not valid JSON. |
| `NOT_AN_OBJECT` | The top level is not a JSON object. |
| `TOO_DEEP` | Nested more than 4 levels. |
| `DUPLICATE_KEY` | A key appears twice in one object. |
| `NOT_A_NUMBER` | `NaN` or `Infinity` was used. |
| `UNKNOWN_KEY` | A key the format does not define. |
| `MISSING_KEY` | A required key is missing. |
| `WRONG_FORMAT` | `format` is not `processguard-runs/1`. |
| `PROTOCOL` | `protocol` is not `BSM2`. |
| `BAD_TEXT` | A label or the simulator note uses characters or a length the format does not allow. |
| `BAD_WINDOW` | The evaluation window is missing or out of range. |
| `SCENARIO_COUNT` | Fewer than 2 or more than 12 scenarios. |
| `BAD_SCENARIO` | A scenario is not an object with `id` and `label`. |
| `BAD_SCENARIO_ID` | A scenario id is not one capital letter and 2 or 3 digits. |
| `DUPLICATE_SCENARIO` | A scenario id appears twice. |
| `AMBIGUOUS_SCENARIO_ID` | Two ids read as the same id in text. |
| `CONFIGS` | `configs` is not exactly A (1-minute) and B (15-minute). |
| `UNITS` | `units` is missing or empty. |
| `UNKNOWN_METRIC` | A metric ProcessGuard does not know, or a derived one. |
| `UNIT_MISMATCH` | A unit differs from the one listed above. |
| `MISSING_METRIC` | A required metric is missing. |
| `LIMITS` | A limit is missing, unknown or out of range. |
| `VALUES` | A scenario and config is missing or extra, or a cell does not hold exactly the listed metrics. |
| `OUT_OF_RANGE` | A value is outside its plausible range, or an event count is not a whole number. |
| `TOO_MANY_DATASETS` | This visitor already holds 3 files (public demo). |

## What happens to an accepted file

1. **Normalize and hash.** The file is rewritten in a canonical form (sorted keys, numbers as floats) and hashed with
   SHA-256. The hash is the source hash of every claim, and the analysis page shows it.
2. **Build a catalog.** The file becomes a catalog with the built-in shape: configs `ref_1min` (A) and `ref_15min` (B),
   routing recorded as "as uploaded", provenance `hash_recorded: at_upload`, JSON pointers such as
   `/values/R080~1A/AE` that point into the normalized file.
3. **Scope every stage.** The interpreter, validator, planner, tools, outcome rules, report, explainer contract and
   verifier all switch to the file's scenario ids, metrics and limits for that analysis, and back afterwards. The
   built-in path is unchanged (a test compares it with a snapshot taken before this feature, and another runs built-in
   and uploaded analyses side by side).
4. **Keep the file's text away from the model.** The model sees scenario ids, metric names and claim ids only. Labels
   become "uploaded run R080"; the simulator note is never sent. A test sends a file whose labels and note are
   prompt-injection text and checks that none of it appears in any prompt and that the answer is identical to the clean
   file's.
5. **Spend.** In the public demo, model calls for uploads reserve against their own caps: 1.00 USD in total
   (`PG_UPLOAD_CAP_USD`) and 0.05 USD per visitor network address per 24 hours (`PG_UPLOAD_VISITOR_DAILY_USD`), on top
   of the deployment cap. When a cap is reached the question is still answered, by the deterministic interpreter and
   report, without the model. Model answers for uploads are never shared through the response cache.

## Checking an answer yourself

The evidence bundle of an upload analysis carries the normalized file. `tools/verify_bundle.py` re-validates it with
this repository's import code, confirms its SHA-256 is the hash every claim cites, resolves every JSON pointer, and
recomputes the outcome and every claim bit for bit:

```
python3 tools/byo.py evals/byo/uploads/sweep_four_levels.json "Which scenario has the lowest EQI?" --bundle b.json
python3 tools/verify_bundle.py b.json
```

The second command ends with exit code 3, "consistent, not authenticated": it was given no hash to compare the file with. Add `--expect` with the id
shown on the analysis page for that. This proves that the answer follows from the file. It does not prove that the file's values are right.
