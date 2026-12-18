# Reference calibration procedure (Calibration tab)

Needs: a traceable reference radiometer (note instrument, model, serial, calibration date), the lamp type under test, the sensor in its final mounting with the same neutral-density window, tilt ~ 0, a REAL backend.
1. Warm up lamp and sensor (watch *Reliability -> stability* or the drift column). 2. *Start session*: profile id, lamp type, reference details (all fields; without instrument + serial + date the result stays relative).
3. For each irradiance level (>= 6, spread over the working range): set the lamp, wait for it to settle, read the radiometer, type the value, *Capture level* (40+ samples). Levels that are noisy, drifting, hot, tilted, saturated, ambient-contaminated or mostly rejected are **excluded** and say why.
4. *Fit candidate profile* (degree 1 unless the data show curvature). Review held-out error, E1 verdict and warnings; physical units are enabled only for REAL data, complete reference details and held-out mean error <= 15 %.
5. *Accept* saves a new immutable version (`supersedes` = parent hash) in `data/real/profiles/` and writes the history; *Use* activates it. Keep `data/real/calibration/history.jsonl` and the study CSV (its SHA-256 is in the history) with your lab records.
Compensation models are inherited from the previous version unchanged; mark them `validated` only from E2 results on real data.
