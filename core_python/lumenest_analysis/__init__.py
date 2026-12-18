"""Lumenest Phase 5: E1 / E2 / E3 evidence pipelines.

Pure standard-library analysis on top of the frozen Phase-3 package (`lumenest`). It re-uses Phase-3 fitting
(`fit_polynomial`, `split_train_heldout`) and Phase-3 data-source isolation (`lumenest.datasets`).
Rules enforced in code:
  * every input names the data source it expects; a file of the other source is refused,
  * SIMULATED results can never carry a physical-unit claim,
  * REAL results without complete reference-radiometer metadata fall back to relative-only claims,
  * nothing here generates REAL data.
"""
ANALYSIS_VERSION = "0.5.0"
