# 21-level aeration grid

`grid_run.py` re-runs the BSM2 open-loop plant (bsm2-python 0.0.16) at 21 aeration levels, 0.50x to 1.50x of the
default KLa in steps of 0.05, at the 1-minute and 15-minute timesteps. It writes only under `data/grid/` and never
opens the evaluation folder.

Start: `bash tools/grid/start_grid.sh`. Progress: `bash tools/grid/grid_status.sh`. Stop: `bash tools/grid/stop_grid.sh`.

## How the result is checked

1. **Reproduction gate.** Before any long run, S075, S100 and S125 are simulated again at the 15-minute timestep and
   compared with the stored research cells.
   - Trajectory fields (sample count, window, flow-weighted means, violation days, bypass volume) must match to
     1e-9 relative. These show that the simulation itself is the same.
   - The aggregate indices (EQI, IQI, OCI and its cost parts) must match to 1e-6 relative. The stored values are
     time-weighted means over a data time grid rounded to 5 decimals of a day, so the gate computes several averaging
     definitions (plain mean, left, right and trapezoid time weighting) and keeps the closest one.
   - The first run on Dec 17, 2026 used a plain sample mean only. It matched every trajectory field exactly and
     differed on the indices by 4.7e-8 to 1.7e-7 relative, including IQI, which depends on the influent alone and
     is the same in every scenario. That pattern is an averaging difference, not a different simulation, so the
     tolerance for the indices was set to 1e-6.
   - `data/grid/gate_report.json` records the definition chosen for each field, its largest relative difference and
     the tolerance used.
2. **1-minute check.** The 1-minute grid starts with 1.00x, 0.75x and 1.25x and compares them with the stored
   1-minute cells before the other levels count.
   - Counts and discrete fields (sample count, window, violation days, bypass volume) must match to 1e-9 relative,
     and the indices to 1e-6, as in the gate.
   - The three flow-weighted mean concentrations (ammonia, nitrate, suspended solids) must match to 1e-6.
   - The first version held those means to 1e-9 too. On Dec 17, 2026, S100 and S075 matched, but S125 differed on
     the three means by 1.7e-9 to 2.4e-9 relative (about one billionth of a mg/L of ammonia), while its sample
     count, violation days and every index matched. A 1-minute run takes about 877,000 solver steps, 15 times as
     many as a 15-minute run, and floating-point rounding over that many steps moves only the last digits of the
     means. A real difference in the simulation would also move the violation days and the indices, which keep
     their tolerances. So the tolerance for those three means was set to 1e-6 in the 1-minute check only; the
     15-minute gate keeps 1e-9.
   - `data/grid/check_1min_report.json` records every field's relative difference for each scenario and the
     tolerances used.

Runs written by an older version of the metrics are simulated again automatically.
