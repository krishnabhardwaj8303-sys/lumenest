"""Stability of the relative response under (supposedly) constant conditions: warm-up time, drift after warm-up, noise,
Allan deviation, dropouts. Needs a session recorded while the operator held the lamp / geometry constant; the report lists
how much tilt and temperature moved so a 'drift' caused by the operator is not mistaken for the sensor.
Acceptance limits are PLACEHOLDERS."""
import math
from typing import List, Optional

from lumenest_analysis.studyio import parse_source, SRC_NAME
from lumenest.datasets import read_dataset


def _regress(ts, ys):
    n = len(ts); mt = sum(ts) / n; my = sum(ys) / n
    sxx = sum((t - mt) ** 2 for t in ts)
    if sxx <= 0:
        return 0.0, float("inf")
    b = sum((t - mt) * (y - my) for t, y in zip(ts, ys)) / sxx
    rss = sum((y - (my + b * (t - mt))) ** 2 for t, y in zip(ts, ys))
    return b, math.sqrt(rss / max(n - 2, 1) / sxx)


def allan_deviation(y: List[float], taus: List[int]) -> List[dict]:
    """Overlapping Allan deviation of fractional values (percent), tau in samples."""
    n = len(y); pre = [0.0]
    for v in y: pre.append(pre[-1] + v)
    out = []
    for m in taus:
        if 2 * m > n - 1: break
        means = [(pre[i + m] - pre[i]) / m for i in range(0, n - m + 1)]
        d = [means[i + m] - means[i] for i in range(0, len(means) - m)]
        if len(d) < 2: break
        out.append({"tau_samples": m, "adev_pct": math.sqrt(sum(x * x for x in d) / (2 * len(d))) * 100.0})
    return out


def analyse_rows(rows: List[dict], source: str, start_s: Optional[float] = None, end_s: Optional[float] = None, limits: Optional[dict] = None) -> dict:
    L = dict({"max_drift_pct_per_h": 2.0, "max_cv_pct": 3.0, "min_valid": 120, "warmup_band_pct": 1.0, "ma_window": 60}, **(limits or {}))
    t0 = float(rows[0]["t_ms"]) if rows else 0.0
    sel = []
    for r in rows:
        try:
            ts = (float(r["t_ms"]) - t0) / 1000.0
            if (start_s is not None and ts < start_s) or (end_s is not None and ts > end_s):
                continue
            sel.append((ts, float(r["relative_response"]), r["validity"] == "VALID", float(r["tilt_deg"]), r["temp_c"]))
        except (KeyError, ValueError):
            continue
    n_all = len(sel); valid = [s for s in sel if s[2] and s[1] > 0]
    res = {"kind": "STABILITY", "source": source, "verdict_scope": "SIMULATED_ONLY" if source == "SIMULATED" else "REAL", "n_samples": n_all, "n_valid": len(valid),
           "limits": L, "warnings": [], "claim": {"physical_units_allowed": False, "scope": "relative response stability under the recorded conditions"}}
    if len(valid) < L["min_valid"]:
        res.update(verdict="INSUFFICIENT_DATA", csv_columns=["item", "value"], csv_rows=[{"item": "n_valid", "value": len(valid)}]); return res
    ts = [s[0] for s in valid]; y = [s[1] for s in valid]
    plateau = sum(y[-max(len(y) // 4, 10):]) / max(len(y) // 4, 10)
    w = min(L["ma_window"], len(y) // 4)
    ma = [sum(y[max(0, i - w + 1):i + 1]) / (i - max(0, i - w + 1) + 1) for i in range(len(y))]
    warm_idx = 0
    for i in range(len(y) - 1, -1, -1):
        if abs(ma[i] - plateau) / plateau * 100.0 > L["warmup_band_pct"]:
            warm_idx = min(i + 1, len(y) - 1); break
    warm_s = ts[warm_idx] - ts[0]
    post_t, post_y = ts[warm_idx:], y[warm_idx:]
    if len(post_y) < L["min_valid"] // 2:
        post_t, post_y, warm_s = ts, y, 0.0; res["warnings"].append("warm-up consumed most of the record; drift computed on the whole record")
    b, se = _regress(post_t, post_y); m = sum(post_y) / len(post_y)
    drift_h, se_h = b * 3600.0 / m * 100.0, se * 3600.0 / m * 100.0
    resid = [post_y[i] - ma[warm_idx + i] if warm_idx + i < len(ma) else 0.0 for i in range(len(post_y))]
    sd_res = math.sqrt(sum(r * r for r in resid) / max(len(resid) - 1, 1))
    mean_all = sum(y) / len(y); cv_all = math.sqrt(sum((v - mean_all) ** 2 for v in y) / (len(y) - 1)) / mean_all * 100.0
    taus = [1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 1024, 2048]
    adev = allan_deviation([v / m for v in post_y], taus)
    # operator-induced variation
    tilts = [s[3] for s in valid]; temps = [float(s[4]) for s in valid if str(s[4]).strip() != ""]
    tilt_rng = max(tilts) - min(tilts); temp_rng = (max(temps) - min(temps)) if temps else None
    if tilt_rng > 2.0: res["warnings"].append("tilt varied by %.1f deg: part of the response change may be the operator, not the sensor" % tilt_rng)
    if temp_rng is not None and temp_rng > 10.0: res["warnings"].append("temperature varied by %.1f C" % temp_rng)
    # longest invalid run
    run = best = 0
    for s in sel:
        run = 0 if s[2] else run + 1; best = max(best, run)
    drifting = abs(drift_h) > L["max_drift_pct_per_h"] and abs(drift_h) > 2.0 * se_h
    noisy = (sd_res / m * 100.0) > L["max_cv_pct"]
    verdict = "DRIFTING" if drifting else ("NOISY" if noisy else "STABLE")
    res.update(verdict=verdict, warmup_s=warm_s, warmup_band_pct=L["warmup_band_pct"], plateau_response=plateau, mean_response=m, drift_pct_per_h=drift_h, drift_se_pct_per_h=se_h,
               noise_cv_pct=sd_res / m * 100.0, overall_cv_pct=cv_all, allan=adev, dropout_pct=(n_all - len(valid)) / n_all * 100.0, longest_invalid_run_samples=best,
               tilt_range_deg=tilt_rng, temp_range_c=temp_rng, duration_s=ts[-1] - ts[0])
    res["csv_columns"] = ["item", "value"]
    res["csv_rows"] = [{"item": k, "value": round(res[k], 6) if isinstance(res[k], float) else res[k]} for k in
                       ("verdict", "duration_s", "n_valid", "warmup_s", "drift_pct_per_h", "drift_se_pct_per_h", "noise_cv_pct", "dropout_pct")] + \
                      [{"item": "adev_tau_%d" % a["tau_samples"], "value": round(a["adev_pct"], 5)} for a in adev]
    return res


def analyse_file(path: str, source, **kw) -> dict:
    exp = parse_source(source)
    return analyse_rows(read_dataset(path, exp), SRC_NAME[exp], **kw)
