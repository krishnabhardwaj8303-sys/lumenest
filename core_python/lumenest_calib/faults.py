"""Fault-and-recovery campaign on a headless SIMULATED service. For every injected fault: does the expected alert state appear
(priority rules of the approved Phase-3 brief), how fast, does the dose pause when it must, and does the system recover to
NORMAL after the fault is removed? Everything here is simulator behaviour; it tests the software, not any hardware."""
import os
import tempfile
from typing import List, Optional

from lumenest.types import DataSource
from lumenest_app.service import LumenestService

DEFAULTS = {"led_percent": 60.0, "distance_cm": 30.0, "tilt_deg": 0.0, "ambient_counts": 0.0, "noise_pct": 1.0, "nd_window": True, "warmup_enabled": False,
            "report_ambient": True, "disconnect_light": False, "disconnect_imu": False, "disconnect_temp": False, "invalid_mode": "none", "invalid_rate_pct": 0.0}

# name, controls, expected state, dose_paused, (min_s, max_s) time window for the state to appear
CASES = [
    ("light sensor unplugged", {"disconnect_light": True}, "SENSOR_FAULT", True, (0, 20)),
    ("IMU unplugged (imu_required)", {"disconnect_imu": True}, "SENSOR_FAULT", True, (0, 20)),
    ("saturation (ND window removed)", {"nd_window": False}, "SATURATED", True, (0, 10)),
    ("ambient light contamination", {"ambient_counts": 8000.0}, "INVALID", True, (0, 10)),
    ("negative / garbage samples", {"invalid_mode": "negative", "invalid_rate_pct": 100.0}, "INVALID", True, (0, 10)),
    ("head tilted beyond the limit", {"tilt_deg": 30.0}, "REPOSITION", True, (0, 10)),
    ("sustained low irradiance (60 s rule)", {"led_percent": 5.0}, "LOW_IRRADIANCE", False, (55, 90)),
    ("priority: unplugged light + tilt", {"disconnect_light": True, "tilt_deg": 30.0}, "SENSOR_FAULT", True, (0, 20)),
    ("priority: saturation + tilt", {"nd_window": False, "tilt_deg": 30.0}, "SATURATED", True, (0, 10)),
    ("priority: ambient + tilt", {"ambient_counts": 8000.0, "tilt_deg": 30.0}, "INVALID", True, (0, 10)),
]


def _state(svc):
    st = svc.state()
    return st["alert"]["state_name"] if "alert" in st else "INITIALIZING"


def run_campaign(seed: int = 1, root: Optional[str] = None, cases=None) -> dict:
    from lumenest_app.service import LumenestService
    root = root or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    tmp = tempfile.mkdtemp(prefix="lumenest-faults-")
    svc = LumenestService(root, DataSource.SIMULATED, "internal", data_root=os.path.join(tmp, "data"), settings_path=os.path.join(tmp, "s.json"), seed=seed)
    svc.sim_set(DEFAULTS); svc.session_start(); svc.step(40)
    rows = []
    try:
        for name, ctl, expect, paused, (lo, hi) in (cases or CASES):
            svc.sim_set(DEFAULTS); svc.step(130)                                  # settle back to NORMAL (low-light alert needs 60 s to clear)
            base_state = _state(svc)
            svc.sim_set(ctl); reached = None
            for k in range(1, 151):
                svc.step(1)
                if _state(svc) == expect:
                    reached = k; break
            d_at = svc.state()["dose"]["value"]; svc.step(15); d_after = svc.state()["dose"]["value"]
            held = _state(svc)
            svc.sim_set(DEFAULTS); recovered = None
            for k in range(1, 151):
                svc.step(1)
                if _state(svc) == "NORMAL":
                    recovered = k; break
            d_rec0 = svc.state()["dose"]["value"]; svc.step(10); d_rec1 = svc.state()["dose"]["value"]
            problems = []
            if base_state != "NORMAL": problems.append("baseline was %s, not NORMAL" % base_state)
            if reached is None: problems.append("expected state %s never appeared" % expect)
            elif not (lo <= reached <= hi): problems.append("%s appeared after %d s (expected %d-%d s)" % (expect, reached, lo, hi))
            if reached is not None and held != expect: problems.append("state left %s while the fault was still present (%s)" % (expect, held))
            if paused and abs(d_after - d_at) > 1e-6: problems.append("dose changed by %.3f while %s was active (must pause)" % (d_after - d_at, expect))
            if not paused and d_after <= d_at: problems.append("dose did not grow during %s (valid samples)" % expect)
            if recovered is None: problems.append("did not recover to NORMAL within 150 s")
            if d_rec1 <= d_rec0: problems.append("dose did not resume after recovery")
            rows.append({"case": name, "expected_state": expect, "time_to_state_s": reached, "dose_paused_required": paused, "recovery_s": recovered,
                         "dose_delta_during_fault": d_after - d_at, "result": "PASS" if not problems else "FAIL", "problems": problems})
    finally:
        svc.stop()
    npass = sum(1 for r in rows if r["result"] == "PASS")
    return {"kind": "FAULTS", "source": "SIMULATED", "verdict": "PASS" if npass == len(rows) else "FAIL", "verdict_scope": "SIMULATED_ONLY", "cases": rows, "n_pass": npass, "n_cases": len(rows),
            "csv_columns": ["case", "expected_state", "time_to_state_s", "recovery_s", "dose_delta_during_fault", "result"],
            "csv_rows": [{k: r[k] for k in ("case", "expected_state", "time_to_state_s", "recovery_s", "dose_delta_during_fault", "result")} for r in rows],
            "claim": {"physical_units_allowed": False, "scope": "software fault handling in the simulator; says nothing about real sensors"}, "warnings": []}
