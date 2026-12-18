"""Per-level capture: collects engine outputs while the operator holds a known irradiance level and reads the reference
radiometer. Quality gates decide whether the level may enter the fit. Limits below are PLACEHOLDERS to be tuned on hardware."""
import math
from dataclasses import dataclass, asdict
from typing import List, Optional

from lumenest.types import Validity, AlertState

BAD_ALERTS = (AlertState.REPOSITION, AlertState.INVALID, AlertState.SATURATED, AlertState.SENSOR_FAULT, AlertState.INITIALIZING)


@dataclass
class CaptureConfig:
    min_valid_fraction: float = 0.8      # valid samples / collected samples
    max_cv_pct: float = 2.0              # noise of the level
    max_temp_range_c: float = 2.0        # sensor temperature must be steady (lamp / sensor warm-up)
    max_drift_pct_per_min: float = 1.0   # no warm-up drift while capturing
    min_valid_samples: int = 10


def sample_ok(o) -> Optional[str]:
    """None if the engine output may be used for calibration, else the reason it is rejected (priority order)."""
    if o.validity != int(Validity.VALID):
        return "validity_" + Validity(o.validity).name.lower()
    if o.alert_state in [int(a) for a in BAD_ALERTS]:
        return "alert_" + AlertState(o.alert_state).name.lower()
    if not math.isfinite(o.relative_response) or o.relative_response <= 0:
        return "no_response"
    return None


def _slope(ts: List[float], ys: List[float]) -> float:
    n = len(ts); mt = sum(ts) / n; my = sum(ys) / n
    den = sum((t - mt) ** 2 for t in ts)
    return sum((t - mt) * (y - my) for t, y in zip(ts, ys)) / den if den > 0 else 0.0


def _slope_se(ts: List[float], ys: List[float]) -> float:
    """Standard error of the regression slope (units of y per second)."""
    n = len(ts)
    if n < 4:
        return float("inf")
    mt = sum(ts) / n; sxx = sum((t - mt) ** 2 for t in ts)
    if sxx <= 0:
        return float("inf")
    b = _slope(ts, ys); my = sum(ys) / n
    rss = sum((y - (my + b * (t - mt))) ** 2 for t, y in zip(ts, ys))
    return math.sqrt(rss / (n - 2) / sxx)


def summarise(level_id: str, reference: float, samples: List[dict], rejected: dict, cfg: CaptureConfig) -> dict:
    n_ok, n_bad = len(samples), sum(rejected.values())
    total = n_ok + n_bad
    res = {"level_id": level_id, "reference": reference, "n_valid": n_ok, "n_rejected": n_bad, "rejected_by_reason": dict(rejected),
           "valid_fraction": (n_ok / total) if total else 0.0, "quality_ok": False, "problems": [], "config": asdict(cfg)}
    if n_ok == 0:
        res["problems"].append("no usable samples"); return res
    rel = [s["rel"] for s in samples]; m = sum(rel) / n_ok
    sd = math.sqrt(sum((x - m) ** 2 for x in rel) / (n_ok - 1)) if n_ok > 1 else 0.0
    temps = [s["temp_c"] for s in samples if s["temp_c"] is not None]
    t0 = samples[0]["t_ms"]; ts = [(s["t_ms"] - t0) / 1000.0 for s in samples]
    drift = _slope(ts, rel) * 60.0 / m * 100.0 if n_ok >= 3 and m > 0 else 0.0
    drift_se = _slope_se(ts, rel) * 60.0 / m * 100.0 if n_ok >= 4 and m > 0 else float("inf")
    res.update(mean_rel=m, sd_rel=sd, cv_pct=(sd / m * 100.0) if m else None, drift_pct_per_min=drift, drift_se_pct_per_min=(None if drift_se == float("inf") else drift_se),
               temp_mean_c=(sum(temps) / len(temps)) if temps else None, temp_range_c=(max(temps) - min(temps)) if temps else None,
               tilt_max_deg=max(s["tilt"] for s in samples), duration_s=ts[-1])
    P = res["problems"]
    if n_ok < cfg.min_valid_samples: P.append("only %d valid samples (need %d)" % (n_ok, cfg.min_valid_samples))
    if res["valid_fraction"] < cfg.min_valid_fraction: P.append("valid fraction %.0f %% below %.0f %%" % (res["valid_fraction"] * 100, cfg.min_valid_fraction * 100))
    if res["cv_pct"] is not None and res["cv_pct"] > cfg.max_cv_pct: P.append("noise CV %.2f %% above %.1f %%" % (res["cv_pct"], cfg.max_cv_pct))
    if res["temp_range_c"] is not None and res["temp_range_c"] > cfg.max_temp_range_c: P.append("temperature moved %.1f C during capture (limit %.1f)" % (res["temp_range_c"], cfg.max_temp_range_c))
    # a drift is only reported when it is both above the limit AND statistically distinguishable from noise (|slope| > 3 SE)
    if abs(drift) > cfg.max_drift_pct_per_min and abs(drift) > 3.0 * drift_se:
        P.append("drift %.2f %%/min (+-%.2f) exceeds %.1f %%/min (warm-up?)" % (drift, drift_se, cfg.max_drift_pct_per_min))
    res["quality_ok"] = not P
    return res
