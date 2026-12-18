"""SIMULATED study generators. ARBITRARY illustrative models: they exercise the pipelines, they do not describe any real
sensor or lamp, and they can only ever write SIMULATED files (REAL is refused).

E3 device decisions come from running the real Phase-3 engine (alert state machine) on simulated counts, so the
pass/fail decision is the product's own, not a re-implementation."""
import os
import random
from typing import Optional

from lumenest.types import DataSource, LightReading, ImuReading, TempReading, SensorStatus, AlertState
from lumenest.calibration import ProfileStore, default_relative_profile
from lumenest.engine import LumenestEngine, EngineConfig
from lumenest.alerts import AlertConfig
from .studyio import write_study, StudyError, parse_source

SIM = DataSource.SIMULATED
SIM_NOTE = "ARBITRARY illustrative model. SIMULATED. Not a characterisation of any sensor or lamp."


def _guard(source):
    if parse_source(source) != int(SIM):
        raise StudyError("the synthetic generator only writes SIMULATED studies; REAL data must come from real measurements")


def make_e1(path: str, seed: int = 1, n_levels: int = 12, repeats: int = 5, noise_pct: float = 1.0, nonlin: float = 0.0015,
            invalid_rate: float = 0.03):
    rng = random.Random(seed); rows = []
    for i in range(n_levels):
        ref = 5.0 + i * 5.0
        for r in range(repeats):
            bad = rng.random() < invalid_rate
            rel = 0.8 * ref * (1 - nonlin * ref) * (1 + rng.gauss(0, noise_pct / 100.0))
            rows.append({"level_id": "L%02d" % (i + 1), "repeat": r + 1, "rel_response": "%.5f" % (rel * (0.2 if bad else 1)),
                         "reference": "%.4f" % ref, "valid": 0 if bad else 1})
    write_study(path, SIM, ["source", "level_id", "repeat", "rel_response", "reference", "valid"], rows,
                {"model": SIM_NOTE, "reference": {"instrument": "SIMULATED reference", "serial": "SIM-0", "calibration_date": "n/a"},
                 "seed": seed})
    return path


def make_e2(path: str, seed: int = 1, noise_pct: float = 0.8, tilt_c1: float = -0.004, tilt_c2: float = -0.0002,
            temp_k: float = -0.004, temp_effect: bool = True, repeats: int = 4):
    rng = random.Random(seed); rows = []
    levels = {"A": 30.0, "B": 60.0, "C": 90.0}
    tilts = [0, 5, 10, 15, 20, 25, 30]
    temps = [25, 30, 35, 40, 45, 50]
    def add(factor, cid, x, f):
        for lid, base in levels.items():
            for r in range(repeats):
                rows.append({"factor": factor, "condition_id": cid, "level_id": lid, "repeat": r + 1,
                             "rel_response": "%.5f" % (base * f * (1 + rng.gauss(0, noise_pct / 100.0))), "valid": 1,
                             "tilt_deg": "%.3f" % (x + rng.gauss(0, 0.3)) if factor == "tilt" else "0",
                             "temp_c": "%.3f" % (x + rng.gauss(0, 0.2)) if factor == "temp" else "25"})
    for t in tilts:
        add("tilt", "tilt_%d" % t, t, 1 + tilt_c1 * t + tilt_c2 * t * t)
    for T in temps:
        add("temp", "temp_%d" % T, T, 1 + (temp_k * (T - 25) if temp_effect else 0.0))
    write_study(path, SIM, ["source", "factor", "condition_id", "level_id", "repeat", "rel_response", "valid", "tilt_deg", "temp_c"], rows,
                {"model": SIM_NOTE, "nominal_tilt_deg": 0.0, "nominal_temp_c": 25.0, "seed": seed,
                 "truth": {"tilt_c1": tilt_c1, "tilt_c2": tilt_c2, "temp_k": temp_k if temp_effect else 0.0}})
    return path


def _engine(threshold: float, low_s: int = 20):
    store = ProfileStore(); store.add(default_relative_profile()); store.set_active("uncalibrated_relative")
    return LumenestEngine(store, EngineConfig(alert=AlertConfig(low_threshold=threshold, low_duration_ms=low_s * 1000)))


def make_e3(device_path: str, reference_path: str, seed: int = 1, n_levels: int = 24, threshold: float = 60.0,
            noise_pct: float = 1.0, hold_s: int = 30, device_bias_pct: float = 0.0):
    """Hold each level for hold_s seconds through the real engine; the final alert state is the device decision.
    Reference unit == the engine's relative-response unit (arbitrary, SIMULATED)."""
    rng = random.Random(seed)
    lo, hi = 0.5 * threshold, 1.6 * threshold
    levels = [lo + (hi - lo) * i / (n_levels - 1) for i in range(n_levels)]
    order = list(range(n_levels)); rng.shuffle(order)               # blinded run order
    dev_rows, ref_rows = [], []
    int_ms = 37 * 2.78
    for k, idx in enumerate(order):
        ref = levels[idx]; lid = "B%02d" % (k + 1)
        eng = _engine(threshold, low_s=min(20, hold_s - 5)); t = 0; o = None
        for _ in range(hold_s):
            true_rel = ref * (1 + device_bias_pct / 100.0)
            S = true_rel * int_ms / 14000.0
            n = lambda v: v * (1 + rng.gauss(0, noise_pct / 100.0))
            L = LightReading(t_ms=t, status=SensorStatus.OK, clear=n(20000 * S), red=n(800 * S), green=n(3000 * S), blue=n(14000 * S),
                             gain_x=1, atime=219, ambient_clear=0.0, source=SIM)
            I = ImuReading(t_ms=t, status=SensorStatus.OK, ax=0.0, ay=0.0, az=1.0, source=SIM)
            T = TempReading(t_ms=t, status=SensorStatus.OK, temp_c=25.0, source=SIM)
            o = eng.process(t, L, I, T); t += 1000
        dev_rows.append({"source": "SIMULATED", "level_id": lid, "alert_state": AlertState(o.alert_state).name})
        ref_rows.append({"source": "SIMULATED", "level_id": lid, "reference": "%.4f" % ref})
    write_study(device_path, SIM, ["source", "level_id", "alert_state"], dev_rows, {"model": SIM_NOTE, "threshold": threshold, "seed": seed})
    write_study(reference_path, SIM, ["source", "level_id", "reference"], ref_rows,
                {"model": SIM_NOTE, "unblinded_utc": "9999-01-01T00:00:00Z",
                 "reference": {"instrument": "SIMULATED reference", "serial": "SIM-0", "calibration_date": "n/a"}})
    return device_path, reference_path


def make_demo_studies(folder: str, seed: int = 1) -> dict:
    """The three demo studies used by the dashboard's 'generate demo data' button."""
    os.makedirs(folder, exist_ok=True)
    out = {"e1": make_e1(os.path.join(folder, "sim_e1_demo.csv"), seed),
           "e2": make_e2(os.path.join(folder, "sim_e2_demo.csv"), seed)}
    d, r = make_e3(os.path.join(folder, "sim_e3_device_demo.csv"), os.path.join(folder, "sim_e3_reference_demo.csv"), seed)
    out["e3_device"], out["e3_reference"] = d, r
    return out
