# E1 / E2 / E3 analysis guide (how to enter REAL data)

Files live in `data/<source>/studies/` (`sim_*` in `simulated`, `real_*` in `real`). Every CSV starts with `# source=REAL` (or SIMULATED), has a `source` column and a
sidecar `<name>.meta.json`. A file of the other source, a missing header or a mixed file is refused. **Never copy simulated rows into a real_* file.**

| Study | File(s) | Columns | Meta (sidecar) |
|---|---|---|---|
| E1 accuracy + repeatability | `real_e1_<name>.csv` | `source, level_id, repeat, rel_response, reference, valid` (>= 6 levels, >= 3 repeats) | `reference: {instrument, model, serial, calibration_date, traceability}` - **required for any physical claim** |
| E2 compensation | `real_e2_<name>.csv` | `source, factor(tilt\|temp), condition_id, level_id, repeat, rel_response, valid, tilt_deg, temp_c` (nominal condition: tilt 0, 25 C; >= 3 other conditions per factor; >= 3 repeats at nominal) | `nominal_tilt_deg`, `nominal_temp_c` |
| E3 pass/fail | `real_e3_device_<name>.csv` + `real_e3_reference_<name>.csv` | device: `source, level_id, alert_state` (the engine's state, NORMAL / LOW_IRRADIANCE / ...); reference: `source, level_id, reference` | reference meta: `unblinded_utc` (UTC time the values were revealed) |

Rules (from the proposal, with the interpretations used): E1 target mean <= 7 %, worst <= 12 % on held-out levels; mean above 15 % -> relative claims only. E2 keeps a correction only if its held-out improvement
exceeds the repeatability CV (`k` = 1). E3 needs >= 20 levels, a +-10 % guard band around the threshold (excluded), >= 95 % agreement; **freeze the device file with *Commit* before you look at the reference values**.
Run from the dashboard (Analysis tab) or `python run_analysis.py e1 data/real/studies/real_e1_x.csv --source real`.
