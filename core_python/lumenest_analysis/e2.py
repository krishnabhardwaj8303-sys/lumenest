"""E2 - compensation ON / OFF comparison (tilt and temperature), held-out conditions.

Input rows: factor ('tilt'|'temp'), condition_id, level_id, repeat, rel_response, valid, tilt_deg, temp_c.
The SAME irradiance level is measured at a nominal condition and at several other conditions. y = response / response at
the nominal condition (per level). The correction model is the one the Phase-3 engine applies (A5):
    tilt : corrected = value / (1 + c1*t + c2*t^2)         (t = measured tilt, degrees; fitted, not a cosine law)
    temp : corrected = value / (1 + k*(T - T_nominal))
Fitted on TRAINING conditions only (no constant term), evaluated on HELD-OUT conditions (every 3rd non-nominal one).
Rule (proposal E2): keep a correction only if on held-out data it beats the repeatability noise floor, i.e.
    (error_OFF - error_ON) > k_rep * repeatability_cv   AND   error_ON < error_OFF.
Otherwise the decision is VALIDITY_FLAG_ONLY (out-of-range samples are flagged / rejected instead of corrected).
SIMULATED evidence can never recommend a `validated` flag for a profile.
"""
from dataclasses import dataclass, asdict
from typing import Dict, List, Optional

from lumenest.types import DataSource
from . import stats
from .studyio import StudyError, num, valid_flag, parse_source, SRC_NAME

REQUIRED = ("factor", "condition_id", "level_id", "rel_response")
SIM = int(DataSource.SIMULATED)


@dataclass
class E2Config:
    heldout_every: int = 3
    heldout_offset: int = 1
    k_rep: float = 1.0                 # improvement must exceed k_rep x repeatability CV
    tilt_degree: int = 2
    min_conditions: int = 3            # non-nominal conditions per factor
    min_repeats: int = 3
    nominal_tilt_deg: float = 0.0
    nominal_temp_c: float = 25.0


def _factor_rows(rows, factor):
    return [(i, r) for i, r in enumerate(rows, start=2) if (r.get("factor") or "").strip().lower() == factor]


def analyse_factor(rows: List[dict], factor: str, cfg: E2Config, meta: dict) -> dict:
    xcol = "tilt_deg" if factor == "tilt" else "temp_c"
    nominal_x = float(meta.get("nominal_tilt_deg", cfg.nominal_tilt_deg)) if factor == "tilt" else \
        float(meta.get("nominal_temp_c", cfg.nominal_temp_c))
    fr = _factor_rows(rows, factor)
    res = {"factor": factor, "nominal_x": nominal_x, "n_rows": len(fr)}
    if not fr:
        res.update(decision="NO_DATA", reason="no rows for factor %r" % factor); return res
    cond, order = {}, []
    n_rej = 0
    for i, r in fr:
        cid = (r.get("condition_id") or "").strip()
        lid = (r.get("level_id") or "").strip()
        if not cid or not lid:
            raise StudyError("row %d: condition_id / level_id empty" % i)
        if not valid_flag(r):
            n_rej += 1; continue
        c = cond.setdefault(cid, {"x": [], "by_level": {}})
        if cid not in order: order.append(cid)
        c["x"].append(num(r, xcol, i))
        c["by_level"].setdefault(lid, []).append(num(r, "rel_response", i))
    res["n_invalid_rejected"] = n_rej
    if not cond:
        res.update(decision="NO_DATA", reason="no valid samples"); return res
    cx = {cid: stats.mean(c["x"]) for cid, c in cond.items()}
    nom = min(cx, key=lambda k: abs(cx[k] - nominal_x))
    tol = 2.0                                           # degrees or deg C
    if abs(cx[nom] - nominal_x) > tol:
        res.update(decision="NO_DATA", reason="no condition within %.1f of the nominal %s %.1f (closest %.1f)" % (tol, xcol, nominal_x, cx[nom]))
        return res
    others = sorted([c for c in cond if c != nom], key=lambda c: cx[c])
    res["nominal_condition"] = nom; res["conditions"] = []
    if len(others) < cfg.min_conditions:
        res.update(decision="INSUFFICIENT_DATA", reason="need >= %d non-nominal conditions, have %d" % (cfg.min_conditions, len(others)))
        return res
    nom_levels = cond[nom]["by_level"]
    # repeatability at the nominal condition
    rep = stats.pooled_cv_pct([v for v in nom_levels.values() if len(v) >= 2])
    res["repeatability_cv_pct"] = rep
    if rep is None:
        res.update(decision="INSUFFICIENT_DATA", reason="nominal condition has no repeats: repeatability unknown"); return res
    base = {lid: stats.mean(v) for lid, v in nom_levels.items()}
    if any(b <= 0 for b in base.values()):
        raise StudyError("non-positive response at the nominal condition")
    # y per (condition): ratios per level, then mean
    items = {}
    for cid in others:
        ys = [stats.mean(v) / base[lid] for lid, v in cond[cid]["by_level"].items() if lid in base]
        if not ys:
            raise StudyError("condition %s shares no level_id with the nominal condition" % cid)
        items[cid] = ys
    held = [c for k, c in enumerate(others) if k % cfg.heldout_every == cfg.heldout_offset]
    train = [c for c in others if c not in held]
    if not held or len(train) < 2:
        res.update(decision="INSUFFICIENT_DATA", reason="split leaves %d training / %d held-out conditions" % (len(train), len(held)))
        return res
    xs, ys = [], []
    for c in train:
        for y in items[c]:
            xs.append(cx[c] - (0.0 if factor == "tilt" else nominal_x)); ys.append(y - 1.0)
    deg = cfg.tilt_degree if factor == "tilt" else 1
    deg = min(deg, len({round(x, 6) for x in xs}))
    try:
        coef = stats.fit_through_origin(xs, ys, deg)
    except ValueError as e:
        raise StudyError("fit failed: %s" % e)

    def f_of(x):
        t = x - (0.0 if factor == "tilt" else nominal_x)
        return 1.0 + sum(c * t ** (k + 1) for k, c in enumerate(coef))
    off_all, on_all, table = [], [], []
    for c in others:
        f = f_of(cx[c])
        offs = [abs(y - 1.0) * 100.0 for y in items[c]]
        ons = [abs(y / f - 1.0) * 100.0 if f > 0 else float("nan") for y in items[c]]
        if any(o != o for o in ons):
            raise StudyError("fitted model is not positive at %s=%.1f" % (xcol, cx[c]))
        role = "heldout" if c in held else "train"
        table.append({"condition_id": c, "x": cx[c], "role": role, "mean_ratio": stats.mean(items[c]), "factor_applied": f,
                      "error_off_pct": stats.mean(offs), "error_on_pct": stats.mean(ons)})
        if role == "heldout":
            off_all += offs; on_all += ons
    off, on = stats.mean(off_all), stats.mean(on_all)
    improvement = off - on
    keep = improvement > cfg.k_rep * rep and on < off
    if keep:
        decision, reason = "RETAIN_CORRECTION", "held-out improvement %.2f %% exceeds repeatability %.2f %%" % (improvement, rep)
    elif off <= rep:
        decision, reason = "VALIDITY_FLAG_ONLY", "uncorrected held-out deviation (%.2f %%) is within repeatability (%.2f %%): no correction needed" % (off, rep)
    else:
        decision, reason = "VALIDITY_FLAG_ONLY", "held-out improvement %.2f %% does not exceed repeatability %.2f %%" % (improvement, rep)
    res.update(conditions=table, train_conditions=train, heldout_conditions=held, model_coefficients=coef, model_degree=deg,
               heldout={"error_off_pct": off, "error_on_pct": on, "improvement_pct": improvement, "n_items": len(off_all)},
               repeatability_cv_pct=rep, decision=decision, reason=reason, retained=keep)
    if len(held) < 2:
        res.setdefault("warnings", []).append("only %d held-out condition: weak evidence" % len(held))
    return res


def run_e2(rows: List[dict], meta: dict, source, cfg: Optional[E2Config] = None) -> dict:
    cfg = cfg or E2Config()
    src = parse_source(source); simulated = src == SIM
    out = {"kind": "E2", "source": SRC_NAME[src], "verdict_scope": "SIMULATED_ONLY" if simulated else "REAL",
           "config": asdict(cfg), "factors": {}, "warnings": []}
    for fac in ("tilt", "temp"):
        out["factors"][fac] = analyse_factor(rows, fac, cfg, meta)
    unknown = {(r.get("factor") or "").strip().lower() for r in rows} - {"tilt", "temp"}
    if unknown:
        out["warnings"].append("ignored rows with unknown factor(s): %s" % ", ".join(sorted(unknown)))
    for fac, r in out["factors"].items():
        rec = {"validated": False, "reason": ""}
        if r.get("retained") and not simulated:
            rec = {"validated": True, "reason": "retained on held-out REAL data", "coefficients": r["model_coefficients"]}
        elif r.get("retained"):
            rec["reason"] = "SIMULATED evidence cannot validate a profile model"
        else:
            rec["reason"] = r.get("reason", "")
        r["profile_recommendation"] = rec
    decided = [r["decision"] for r in out["factors"].values()]
    out["verdict"] = "COMPLETE" if all(d in ("RETAIN_CORRECTION", "VALIDITY_FLAG_ONLY") for d in decided) else \
        ("PARTIAL" if any(d in ("RETAIN_CORRECTION", "VALIDITY_FLAG_ONLY") for d in decided) else "INSUFFICIENT_DATA")
    out["claim"] = {"physical_units_allowed": False,
                    "scope": "SIMULATED data: pipeline check only" if simulated else "correction retained only where decision == RETAIN_CORRECTION"}
    return out
