"""E3 - pass/fail agreement (blinded levels, guard band, confusion matrix).

Two files per study, joined on level_id:
  device file    : level_id, alert_state  (the decision recorded from the Phase-3 alert engine, NOT recomputed here)
                   NORMAL -> device says PASS, LOW_IRRADIANCE -> device says FAIL, anything else -> NO_DECISION
  reference file : level_id, reference    (reference radiometer value, same unit as the threshold)
Truth: reference >= threshold -> PASS, else FAIL.  Levels with |reference - threshold| <= guard_pct % of threshold are in
the guard band and are excluded from the agreement figure (reported separately).
Agreement = (PASS/PASS + FAIL/FAIL) / levels outside the guard band; NO_DECISION counts as a disagreement.
Target (proposal E3): >= 20 levels, +-10 % guard band, >= 95 % agreement. A Wilson 95 % interval is always reported
because 20 levels give a wide interval.
Blinding: the device file is hashed and committed (commit_device_results) BEFORE the reference values are unblinded.
REAL data without a valid commit -> verdict NOT_BLINDED (no claim).
"""
import datetime
import json
import os
from dataclasses import dataclass, asdict
from typing import List, Optional

from lumenest.types import AlertState, DataSource
from . import stats
from .studyio import (StudyError, num, parse_source, SRC_NAME, sha256_file, load_meta, load_study)

SIM = int(DataSource.SIMULATED)
DEVICE_REQUIRED = ("level_id", "alert_state")
REF_REQUIRED = ("level_id", "reference")


@dataclass
class E3Config:
    threshold: float = 0.0
    guard_pct: float = 10.0
    min_levels: int = 20
    agreement_target_pct: float = 95.0
    min_per_class: int = 3


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def commit_path(device_path: str) -> str:
    return (device_path[:-4] if device_path.endswith(".csv") else device_path) + ".commit.json"


def commit_device_results(device_path: str, source, now_utc: Optional[str] = None) -> dict:
    """Freeze the device decisions. Must be done before reference values are revealed."""
    exp = parse_source(source)
    rows, _ = load_study(device_path, exp, DEVICE_REQUIRED)
    c = {"device_file": os.path.basename(device_path), "sha256": sha256_file(device_path), "n_levels": len(rows),
         "committed_utc": now_utc or _utc_now(), "source": SRC_NAME[exp]}
    json.dump(c, open(commit_path(device_path), "w"), indent=1)
    return c


def verify_commit(device_path: str, reference_meta: dict, source) -> dict:
    exp = parse_source(source)
    cp = commit_path(device_path)
    if not os.path.exists(cp):
        return {"ok": False, "reason": "no commit file (device results were not frozen before unblinding)"}
    try:
        c = json.load(open(cp))
    except ValueError:
        return {"ok": False, "reason": "commit file is not valid JSON"}
    if c.get("source") != SRC_NAME[exp]:
        return {"ok": False, "reason": "commit file source %s != %s" % (c.get("source"), SRC_NAME[exp])}
    if c.get("sha256") != sha256_file(device_path):
        return {"ok": False, "reason": "device file changed after it was committed"}
    unb = (reference_meta or {}).get("unblinded_utc")
    if not unb:
        return {"ok": False, "reason": "reference metadata has no 'unblinded_utc' timestamp", "committed_utc": c.get("committed_utc")}
    if str(unb) < str(c.get("committed_utc")):
        return {"ok": False, "reason": "reference was unblinded (%s) before the device results were committed (%s)" % (unb, c["committed_utc"])}
    return {"ok": True, "reason": "device results committed %s before unblinding %s" % (c["committed_utc"], unb), "committed_utc": c["committed_utc"]}


def device_decision(alert_state: str) -> str:
    s = (alert_state or "").strip().upper()
    if s.isdigit():
        try:
            s = AlertState(int(s)).name
        except ValueError:
            return "NO_DECISION"
    return "PASS" if s == "NORMAL" else ("FAIL" if s == "LOW_IRRADIANCE" else "NO_DECISION")


def run_e3_rows(dev_rows: List[dict], ref_rows: List[dict], ref_meta: dict, source, cfg: E3Config,
                blinding: Optional[dict] = None) -> dict:
    src = parse_source(source); simulated = src == SIM
    if cfg.threshold <= 0:
        raise StudyError("threshold must be > 0")
    dev = {}
    for i, r in enumerate(dev_rows, start=2):
        lid = (r.get("level_id") or "").strip()
        if not lid or lid in dev:
            raise StudyError("device file row %d: level_id empty or duplicated (%r)" % (i, lid))
        dev[lid] = device_decision(r.get("alert_state"))
    ref = {}
    for i, r in enumerate(ref_rows, start=2):
        lid = (r.get("level_id") or "").strip()
        if not lid or lid in ref:
            raise StudyError("reference file row %d: level_id empty or duplicated (%r)" % (i, lid))
        v = num(r, "reference", i)
        if v < 0:
            raise StudyError("reference file row %d: negative value" % i)
        ref[lid] = v
    if set(dev) != set(ref):
        raise StudyError("level_id sets differ: only in device file %s; only in reference file %s" % (
            sorted(set(dev) - set(ref))[:5], sorted(set(ref) - set(dev))[:5]))
    guard = cfg.guard_pct / 100.0 * cfg.threshold
    levels, cm = [], {("PASS", "PASS"): 0, ("PASS", "FAIL"): 0, ("PASS", "NO_DECISION"): 0,
                      ("FAIL", "PASS"): 0, ("FAIL", "FAIL"): 0, ("FAIL", "NO_DECISION"): 0}
    n_guard = 0
    for lid in dev:
        truth = "PASS" if ref[lid] >= cfg.threshold else "FAIL"
        in_guard = abs(ref[lid] - cfg.threshold) <= guard
        levels.append({"level_id": lid, "reference": ref[lid], "truth": truth, "device": dev[lid], "in_guard_band": in_guard,
                       "agrees": (dev[lid] == truth) if not in_guard else None})
        if in_guard:
            n_guard += 1
        else:
            cm[(truth, dev[lid])] += 1
    scored = len(levels) - n_guard
    hits = cm[("PASS", "PASS")] + cm[("FAIL", "FAIL")]
    agreement = hits / scored * 100.0 if scored else None
    lo, hi = stats.wilson_interval(hits, scored) if scored else (0.0, 100.0)
    n_pass = sum(cm[("PASS", d)] for d in ("PASS", "FAIL", "NO_DECISION"))
    n_fail = sum(cm[("FAIL", d)] for d in ("PASS", "FAIL", "NO_DECISION"))
    warnings = []
    if len(levels) < cfg.min_levels:
        verdict = "INSUFFICIENT_LEVELS"
    elif min(n_pass, n_fail) < cfg.min_per_class:
        verdict = "INSUFFICIENT_CLASS_BALANCE"
    elif agreement >= cfg.agreement_target_pct:
        verdict = "AGREEMENT_TARGET_MET"
    else:
        verdict = "AGREEMENT_TARGET_NOT_MET"
    if not simulated and verdict.startswith("AGREEMENT") and (blinding is None or not blinding.get("ok")):
        warnings.append("blinding not demonstrated: " + (blinding or {}).get("reason", "no blinding evidence supplied"))
        verdict = "NOT_BLINDED"
    if verdict == "AGREEMENT_TARGET_MET" and lo < cfg.agreement_target_pct:
        warnings.append("agreement %.1f %% meets the target but its 95 %% Wilson lower bound (%.1f %%) is below it: "
                        "more levels would be needed to demonstrate it" % (agreement, lo))
    no_dec = sum(1 for l in levels if l["device"] == "NO_DECISION" and not l["in_guard_band"])
    return {"kind": "E3", "source": SRC_NAME[src], "verdict_scope": "SIMULATED_ONLY" if simulated else "REAL", "verdict": verdict,
            "config": asdict(cfg), "n_levels": len(levels), "n_guard_band": n_guard, "n_scored": scored,
            "confusion_matrix": {"rows": "reference truth", "cols": "device decision", "labels": ["PASS", "FAIL", "NO_DECISION"],
                                 "PASS": [cm[("PASS", "PASS")], cm[("PASS", "FAIL")], cm[("PASS", "NO_DECISION")]],
                                 "FAIL": [cm[("FAIL", "PASS")], cm[("FAIL", "FAIL")], cm[("FAIL", "NO_DECISION")]]},
            "agreement_pct": agreement, "agreement_ci95_pct": [lo, hi], "n_no_decision": no_dec,
            "sensitivity_fail_detection_pct": (cm[("FAIL", "FAIL")] / n_fail * 100.0) if n_fail else None,
            "specificity_pass_pct": (cm[("PASS", "PASS")] / n_pass * 100.0) if n_pass else None,
            "levels": levels, "blinding": blinding, "warnings": warnings,
            "claim": {"physical_units_allowed": False,
                      "scope": "SIMULATED data: pipeline check only" if simulated else "pass/fail agreement for this threshold, lamp and geometry"}}


def run_e3(device_path: str, reference_path: str, source, cfg: E3Config) -> dict:
    exp = parse_source(source)
    dev_rows, _ = load_study(device_path, exp, DEVICE_REQUIRED)
    ref_rows, ref_meta = load_study(reference_path, exp, REF_REQUIRED)
    blinding = verify_commit(device_path, ref_meta, exp)
    if exp == SIM and not os.path.exists(commit_path(device_path)):
        blinding = None
    return run_e3_rows(dev_rows, ref_rows, ref_meta, exp, cfg, blinding)
