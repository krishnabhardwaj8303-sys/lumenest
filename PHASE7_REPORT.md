# Phase 7 report - calibration, reliability and system validation

Status: **workflow and tooling implemented and tested with SIMULATED data and clearly labelled unit-test fixtures. No real calibration has been performed and no real calibration coefficient exists in this repository.** The shipped profiles are unchanged: `uncalibrated_relative` (relative units) and the simulator-only `sim_compensation_demo`.

## What was built
| Area | Files |
|---|---|
| Reference calibration workflow: session -> per-level capture with quality gates -> fit (frozen Phase-3 `build_profile`) -> candidate -> accept / reject | `core_python/lumenest_calib/workflow.py`, `capture.py` |
| Calibration profile management: versions, compare, import, per-source storage | `workflow.py`, additive load of `data/<source>/profiles/` in `service.py` |
| Calibration history: append-only, SHA-256 hash-chained, verified on read | `lumenest_calib/history.py` |
| Ambient-light rule validation (conformance + labelled-sample evaluation) | `lumenest_calib/ambient.py` |
| Temperature / tilt compensation validation | E2 pipeline from Phase 5 (held-out, repeatability rule); inherited, never auto-validated |
| Data-quality checks (13 checks) | `lumenest_calib/quality.py` |
| Stability: warm-up time, drift +- SE, noise, Allan deviation, dropouts | `lumenest_calib/stability.py` |
| Long-duration runs (accelerated, headless) | `lumenest_calib/longrun.py` |
| Fault-and-recovery campaign (10 cases incl. priority combinations) | `lumenest_calib/faults.py` |
| REST `/api/calibration/*`, `/api/reliability/*` (reports shared with `/api/analysis/reports`) | `lumenest_app/calibration_api.py`, `reliability_api.py` |
| Dashboard tabs: Calibration, Reliability | `dashboard/frontend/view_calibration.js`, `view_reliability.js` |
| Tests / mutation list | `tests/calibration/` (59), `scripts/mutations_p7.py` (45) |

## How the "never invent coefficients" rule is enforced
* `finalize` fits **only** the (level, reference) pairs the operator entered; with fewer than 6 levels that pass the quality gates it refuses (HTTP 422, tested), it never falls back to defaults.
* The fit, held-out split and the physical-units decision are the frozen Phase-3 functions. A REAL session gets `physical_allowed` only with complete reference-instrument details (instrument, serial, calibration date) **and** held-out mean error <= 15 % (tested: good fit -> allowed; missing metadata -> relative; 40 % level error -> relative).
* A SIMULATED session produces a profile that is permanently `data_source = SIMULATED`; it is stored in `data/simulated/profiles/` and only loaded by a SIMULATED backend (a REAL backend skips it with a warning; tested, also for a file copied in by hand).
* The candidate stays inactive until accepted; accepted versions are immutable (`store.add` refuses non-newer versions) and record `supersedes` = hash of the parent. Compensation models are inherited from the parent with their `validated` flags unchanged.
* Each accepted session leaves the exact study file (`<sim|real>_e1_cal_<id>.csv`, SHA-256 in the history) so the E1 pipeline can be re-run on the same evidence.

## Findings from testing (fixed)
* The first drift gate (> 1 %/min) fired on pure noise: with 20 one-second samples the slope's own standard error is ~2 %/min. A drift is now reported only if it exceeds the limit **and** is > 3 standard errors; measured false-alarm rate on flat noisy data < 2 % (300 seeds).
* A tampered candidate in a session file raised an unhandled error from `accept()`; it now returns a clean 409 `integrity` error.
* The reliability file picker defaulted to the oldest session; it now lists the newest first.
* A UI test race and a selector that hit the Live tab's `profile_id` field were fixed in the tests; a stray "null" text in the candidate panel was a real UI bug (fixed).

## Test evidence (`docs/test_evidence/phase7/`)
| Check | Result |
|---|---|
| All Python tests (incl. browser wrapper) | **539 passed**, 0 failed |
| New Phase-7 tests | 59 |
| Phase-3 C++ conformance + unit (24,088 checks); Phase-3 hash guard | PASSED |
| Mutation: Phase 3 C++ / Phase 4 app / Phase 5 / Phase 6 | 25/25, 23/23, 33/33, 34/34 detected |
| **Mutation: Phase 7** (45 bugs) | **45 / 45 detected** (first run 36/45: the nine misses were real gaps - history chain/sequence checks only matter against a tamperer who recomputes hashes, drift limit vs significance, path traversal, fault-campaign dose/recovery checks - all closed with tests) |
| Browser UI, desktop + 420 px mobile | **26 / 26 passed** (3 new: full calibration through the UI, reliability analyses, mobile) |
| Fault campaign (simulator) | 10 / 10 cases pass (states, timing, dose pause, recovery) |
Screenshots: `docs/screenshots/18_calibration_candidate.png`, `19_calibration_history.png`, `20_reliability_faults.png`, `21_reliability_longrun.png`, `22_*_mobile.png`.

## Limits that remain
* Quality / stability / capture limits (CV 2 %, drift 1 %/min and 2 %/h, ...) are **placeholders**; they need tuning on real data.
* Tail truncation of the history file is not detectable by a hash chain alone (documented, tested); store a copy of the latest hash off-device if that matters.
* Long runs and campaigns measure software behaviour in the simulator; they say nothing about real drift, real warm-up, real lamp ageing.
* Ambient contamination cannot be detected on hardware until the device reports a real `ambient_clear` (the sketch sends -1).
* The Phase-7 workflow has never been run against a reference radiometer.
