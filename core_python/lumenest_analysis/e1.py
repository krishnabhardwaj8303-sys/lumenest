"""E1 - accuracy and repeatability against a reference radiometer.

Input rows: level_id, repeat, rel_response (device, relative), reference (reference radiometer, uW/cm2/nm),
            valid (1/0 from the device's own validation; invalid samples are rejected and counted).
Method: per-level means -> deterministic train / held-out split of LEVELS (Phase-3 split) -> Phase-3 polynomial fit on
the training levels -> error on the held-out levels. Leave-one-out error is reported as a second, more robust view.
Verdicts (proposal E1):  mean <= 7 % and worst <= 12 %  -> TARGET_MET
                         mean <= 15 %                  -> PHYSICAL_ALLOWED_TARGET_NOT_MET  (the 15 % gate uses the MEAN,
                                                          identical to Phase-3 physical_allowed(); worst case is reported)
                         mean  > 15 %                  -> RELATIVE_ONLY
No reference values -> NO_REFERENCE; too few levels -> INSUFFICIENT_DATA. SIMULATED data never allows a physical claim.
"""
from dataclasses import dataclass, asdict
from typing import Dict, List, Optional

from lumenest.types import DataSource
from lumenest.calibration import fit_polynomial, poly_eval, split_train_heldout, CalibrationError
from . import stats
from .studyio import (StudyError, num, valid_flag, reference_meta_complete, parse_source, SRC_NAME)

SIM = int(DataSource.SIMULATED)
REQUIRED = ("level_id", "rel_response", "reference")


@dataclass
class E1Config:
    degree: int = 1
    heldout_fraction: float = 0.3
    seed: int = 1
    min_levels: int = 6
    min_repeats: int = 3
    mean_target_pct: float = 7.0
    worst_target_pct: float = 12.0
    claim_limit_pct: float = 15.0


def group_levels(rows: List[dict]):
    order, g = [], {}
    for i, r in enumerate(rows, start=2):
        lid = (r.get("level_id") or "").strip()
        if not lid:
            raise StudyError("row %d: level_id is empty" % i)
        if lid not in g:
            g[lid] = {"level_id": lid, "rel": [], "ref": [], "n_total": 0, "n_rejected": 0}
            order.append(lid)
        d = g[lid]; d["n_total"] += 1
        if not valid_flag(r):
            d["n_rejected"] += 1
            continue
        d["rel"].append(num(r, "rel_response", i))
        ref = num(r, "reference", i, optional=True)
        if ref is not None:
            d["ref"].append(ref)
    return [g[k] for k in order]


def _level_summary(lv: dict) -> dict:
    rel = lv["rel"]
    refs = lv["ref"]
    ref = stats.mean(refs) if refs else None
    warn = None
    if refs and (max(refs) - min(refs)) > 1e-9 * max(1.0, abs(ref)):
        warn = "reference value differs between repeats of level %s (mean used)" % lv["level_id"]
    return {"level_id": lv["level_id"], "n_total": lv["n_total"], "n_valid": len(rel), "n_rejected": lv["n_rejected"],
            "mean_rel": stats.mean(rel) if rel else None, "sd_rel": stats.stdev(rel) if rel else None,
            "cv_pct": stats.cv_pct(rel), "reference": ref, "_warn": warn}


def classify(mean_err: float, worst_err: float, cfg: E1Config) -> str:
    if mean_err <= cfg.mean_target_pct and worst_err <= cfg.worst_target_pct:
        return "TARGET_MET"
    if mean_err <= cfg.claim_limit_pct:
        return "PHYSICAL_ALLOWED_TARGET_NOT_MET"
    return "RELATIVE_ONLY"


def run_e1(rows: List[dict], meta: dict, source, cfg: Optional[E1Config] = None) -> dict:
    cfg = cfg or E1Config()
    src = parse_source(source)
    levels = [_level_summary(l) for l in group_levels(rows)]
    warnings = [l.pop("_warn") for l in levels if l.get("_warn")]
    for l in levels:
        l.pop("_warn", None)
    usable = [l for l in levels if l["n_valid"] >= 1]
    n_rej = sum(l["n_rejected"] for l in levels)
    out = {"kind": "E1", "source": SRC_NAME[src], "n_levels": len(levels), "n_samples": sum(l["n_total"] for l in levels),
           "n_invalid_rejected": n_rej, "levels": levels, "config": asdict(cfg), "warnings": warnings}

    # -- repeatability (needs repeated valid samples at the same level)
    groups = [lv["rel"] for lv in group_levels(rows) if len(lv["rel"]) >= 2]
    rep = stats.pooled_cv_pct(groups)
    cvs = [l["cv_pct"] for l in levels if l["cv_pct"] is not None]
    out["repeatability"] = {"pooled_cv_pct": rep, "max_cv_pct": max(cvs) if cvs else None, "levels_with_repeats": len(cvs),
                            "min_repeats_required": cfg.min_repeats,
                            "sufficient": bool(cvs) and all(l["n_valid"] >= cfg.min_repeats for l in usable)}
    if rep is None:
        warnings.append("no level has >= 2 valid repeats: repeatability cannot be estimated")
    elif not out["repeatability"]["sufficient"]:
        warnings.append("some levels have fewer than %d valid repeats" % cfg.min_repeats)

    # -- reference / accuracy
    ref_lv = [l for l in usable if l["reference"] is not None]
    for l in ref_lv:
        if l["reference"] <= 0:
            raise StudyError("level %s: reference must be > 0" % l["level_id"])
    claim = {"physical_units_allowed": False, "scope": ""}
    meta_ok = reference_meta_complete(meta)
    simulated = src == SIM
    out["verdict_scope"] = "SIMULATED_ONLY" if simulated else "REAL"
    if not ref_lv:
        out.update(verdict="NO_REFERENCE", fit=None, heldout=None, loo=None, in_sample=None)
        claim["scope"] = "relative response only (no reference radiometer values)"
    elif len(ref_lv) < cfg.min_levels:
        out.update(verdict="INSUFFICIENT_DATA", fit=None, heldout=None, loo=None, in_sample=None)
        claim["scope"] = "relative response only (need >= %d levels with reference, have %d)" % (cfg.min_levels, len(ref_lv))
    else:
        rel = [l["mean_rel"] for l in ref_lv]; ref = [l["reference"] for l in ref_lv]
        try:
            tr, ho = split_train_heldout(len(rel), cfg.heldout_fraction, cfg.seed)
            coef = fit_polynomial([rel[i] for i in tr], [ref[i] for i in tr], cfg.degree)
            ho_rows = []
            for i in ho:
                pred = poly_eval(coef, rel[i]); e = abs(pred - ref[i]) / ref[i] * 100.0
                ho_rows.append({"level_id": ref_lv[i]["level_id"], "reference": ref[i], "predicted": pred, "abs_pct_error": e})
            loo = []
            for i in range(len(rel)):
                idx = [j for j in range(len(rel)) if j != i]
                c = fit_polynomial([rel[j] for j in idx], [ref[j] for j in idx], cfg.degree)
                loo.append(abs(poly_eval(c, rel[i]) - ref[i]) / ref[i] * 100.0)
            ins = [abs(poly_eval(coef, rel[i]) - ref[i]) / ref[i] * 100.0 for i in tr]
        except CalibrationError as e:
            raise StudyError("fit failed: %s" % e)
        hm = stats.mean([r["abs_pct_error"] for r in ho_rows]); hw = max(r["abs_pct_error"] for r in ho_rows)
        out["fit"] = {"degree": cfg.degree, "coefficients": coef, "n_train": len(tr), "n_heldout": len(ho),
                      "train_levels": [ref_lv[i]["level_id"] for i in tr], "heldout_levels": [ref_lv[i]["level_id"] for i in ho]}
        out["heldout"] = {"mean_abs_pct_error": hm, "worst_abs_pct_error": hw, "per_level": ho_rows}
        out["loo"] = {"mean_abs_pct_error": stats.mean(loo), "worst_abs_pct_error": max(loo)}
        out["in_sample"] = {"mean_abs_pct_error": stats.mean(ins), "worst_abs_pct_error": max(ins),
                            "note": "training levels; NOT a basis for any claim"}
        v = classify(hm, hw, cfg)
        if hw > cfg.claim_limit_pct and v != "RELATIVE_ONLY":
            warnings.append("worst held-out level error %.1f %% exceeds %.0f %%" % (hw, cfg.claim_limit_pct))
        if len(ho) < 3:
            warnings.append("only %d held-out level(s): the held-out error is a weak estimate" % len(ho))
        out["verdict"] = v
        if simulated:
            claim["scope"] = "SIMULATED data: pipeline check only; no physical or accuracy claim"
        elif not meta_ok:
            claim["scope"] = "relative response only: reference radiometer metadata (instrument, serial, calibration date) incomplete"
            out["verdict"] = "NO_REFERENCE"             # an unidentified reference is not a reference
            warnings.append("reference metadata incomplete: physical-unit claim withheld")
        elif v == "RELATIVE_ONLY":
            claim["scope"] = "relative response only (held-out mean error above %.0f %%)" % cfg.claim_limit_pct
        else:
            claim["physical_units_allowed"] = True
            claim["scope"] = "physical units allowed for this lamp / geometry, held-out error %.1f %%" % hm
    out["claim"] = claim
    out["targets"] = {"mean_pct": cfg.mean_target_pct, "worst_pct": cfg.worst_target_pct, "claim_limit_pct": cfg.claim_limit_pct}
    return out
