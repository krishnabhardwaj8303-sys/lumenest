"""Long-duration stability run: a headless SIMULATED service is stepped through hours of simulated time (accelerated, no wall-clock
waiting) with optional scheduled faults; the recorded session is then screened by quality.py and stability.py.
It exercises the software (dose integration, alerts, logging) over long runs. It says nothing about real sensor drift."""
import os
import time
from typing import Callable, List, Optional, Tuple

from lumenest.types import DataSource
from lumenest_app.service import LumenestService
from .faults import DEFAULTS
from . import quality, stability

DEFAULT_FAULTS = [(0.25, 30, {"disconnect_light": True}), (0.50, 20, {"tilt_deg": 25.0}), (0.75, 10, {"nd_window": False})]   # (fraction of run, seconds, controls)


def run_long(hours: float, seed: int, out_dir: str, warmup: bool = True, inject_faults: bool = False, root: Optional[str] = None,
             progress: Optional[Callable[[float], None]] = None) -> dict:
    if not (0.01 <= hours <= 24):
        raise ValueError("hours must be between 0.01 and 24")
    root = root or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    svc = LumenestService(root, DataSource.SIMULATED, "internal", data_root=os.path.join(out_dir, "data"), settings_path=os.path.join(out_dir, "s.json"), seed=seed)
    total = int(hours * 3600); t0 = time.time()
    svc.sim_set(dict(DEFAULTS, warmup_enabled=warmup)); svc.session_start()
    events = {int(f * total): (dur, ctl) for f, dur, ctl in (DEFAULT_FAULTS if inject_faults else [])}
    restore_at = {}
    done = 0
    try:
        while done < total:
            step = min(300, total - done)
            nxt = [t for t in list(events) + list(restore_at) if done < t <= done + step]
            if nxt:
                step = min(nxt) - done
            svc.step(step); done += step
            if done in events:
                dur, ctl = events.pop(done); svc.sim_set(ctl); restore_at[done + dur] = True
            if done in restore_at:
                restore_at.pop(done); svc.sim_set(dict(DEFAULTS, warmup_enabled=warmup))
            if progress: progress(done / total)
        rec = svc.session_stop()
        csv_path = os.path.join(svc.recorder.dir, svc.recorder.current["file"] if svc.recorder.current else rec.get("file", ""))
    finally:
        svc.stop()
    files = sorted(f for f in os.listdir(svc.recorder.dir) if f.endswith(".csv"))
    path = os.path.join(svc.recorder.dir, files[-1])
    q = quality.check_file(path, "SIMULATED")
    s = stability.analyse_file(path, "SIMULATED")
    return {"hours": hours, "seed": seed, "ticks": total, "wall_s": time.time() - t0, "warmup": warmup, "inject_faults": inject_faults, "session_file": path, "quality": q, "stability": s}
