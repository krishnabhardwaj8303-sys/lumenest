# Phase 5 report - E1 / E2 / E3 evidence and analysis pipelines

Status: **implemented and tested on the PC (SIMULATED data only). No REAL measurement exists in this project.**

## What was built
| Area | Files |
|---|---|
| Statistics, strict-source study I/O | `core_python/lumenest_analysis/stats.py`, `studyio.py` |
| E1 accuracy + repeatability | `.../e1.py` |
| E2 compensation ON/OFF (tilt, temperature) | `.../e2.py` |
| E3 pass/fail confusion matrix, guard band, blinding commit | `.../e3.py` |
| JSON / CSV / Markdown reports | `.../report.py` |
| SIMULATED study generators (E3 decisions come from the real Phase-3 engine) | `.../synth.py` |
| CLI | `run_analysis.py`, `.../__main__.py` |
| REST integration (`/api/analysis/*`) + extension mechanism | `core_python/lumenest_app/analysis_api.py`, `ext.py`; small additive edits in `server.py`, `service.py` |
| Dashboard: tab framework + Analysis view | `dashboard/frontend/tabs.js`, `view_analysis.js` (+ additive `index.html`, `style.css`) |
| Backward-compatibility guards | `tests/regression/`, `tests/app/test_08_phase4_api_snapshot.py`, `scripts/make_baseline_manifest.py` |
| Test tooling | `scripts/mutate.py`, `scripts/mutations_p5.py`, `scripts/phase_gate.sh` |

## Rules implemented (and where the specification was ambiguous)
* **E1**: held-out levels are split deterministically (Phase-3 `split_train_heldout`), fitted with Phase-3 `fit_polynomial`. Verdicts: mean <= 7 % and worst <= 12 % -> `TARGET_MET`; mean <= 15 % -> `PHYSICAL_ALLOWED_TARGET_NOT_MET`; above -> `RELATIVE_ONLY`; no reference -> `NO_REFERENCE`; < 6 levels -> `INSUFFICIENT_DATA`. *Interpretation:* the 15 % gate uses the **mean** held-out error (same as Phase-3 `physical_allowed()`); the worst case is reported and warned about.
  REAL data without instrument / serial / calibration date -> `NO_REFERENCE` (relative claims only). SIMULATED -> never a physical claim.
* **E2**: the correction is fitted on training *conditions* and judged on held-out *conditions*. *Interpretation of "better than repeatability":* kept only if `(error_OFF - error_ON) > k * repeatability_CV` and `error_ON < error_OFF` (k = 1, configurable). Otherwise `VALIDITY_FLAG_ONLY`. SIMULATED evidence can never recommend `validated = true`.
* **E3**: positive decisions are read from the engine's **alert state** (NORMAL = PASS, LOW_IRRADIANCE = FAIL, anything else = NO_DECISION, which counts against agreement); the comparator is not re-implemented. +-10 % guard band (inclusive) is excluded from the score. >= 20 levels, >= 95 % agreement, Wilson 95 % interval always shown. Blinding: device results are SHA-256 committed before the reference is unblinded; REAL data without a valid commit -> `NOT_BLINDED`.
* **Isolation**: every loader takes a mandatory `expect` source (Phase-3 dataset layer); reports live in `data/<source>/reports`, studies in `data/<source>/studies`; a SIMULATED backend cannot reach REAL files and vice versa; the generator refuses to write REAL.

## Test evidence (all actually run; `docs/test_evidence/phase5/`)
| Check | Result |
|---|---|
| All Python tests (`pytest tests`, includes the browser wrapper) | **399 passed**, 0 failed |
| of which new in Phase 5 | 76 analysis tests, 4 + 1 backward-compat guards |
| Phase-3 regression: frozen-file hash check (75 files) + C++ conformance (0 mismatches) + C++ unit (24,088 checks) | PASSED |
| Phase-3 C++ mutation check | 25 / 25 detected |
| Phase-4 application mutation check | 23 / 23 detected |
| **Phase-5 mutation check** (33 deliberate bugs) | **33 / 33 detected** (first run: 29; the 4 misses were real test gaps, closed with new tests; one candidate was an equivalent mutant and was replaced by a check on the recorded `truth`) |
| Real-browser (headless Chromium) UI suite, desktop + 420 px mobile | **19 / 19 passed** (16 Phase-4 tests unchanged + 3 new) |

Screenshots: `docs/screenshots/11_analysis_e1.png`, `12_analysis_e3.png`, `13_analysis_mobile.png`.

## What the numbers do NOT mean
* All E1/E2/E3 results in this repository come from the **arbitrary simulator model** (`synth.py`). They show the pipelines behave as specified; they say nothing about the MYOSA sensor, the lamp or any infant-care outcome.
* The `PHYSICAL_ALLOWED...` words that can appear next to a SIMULATED E1 result are the *rule outcome* for the synthetic numbers; the scope line and `claim.physical_units_allowed = false` always override them in the UI, JSON, CSV and Markdown.
* E3 with 24 levels cannot statistically demonstrate 95 % agreement (Wilson lower bound ~84 % even at 100 %); the report says so.

## Pending (needs hardware / reference radiometer)
Real E1/E2/E3 data collection, real reference metadata, real blinding commit, real threshold selection.
