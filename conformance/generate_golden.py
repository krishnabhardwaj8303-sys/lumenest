"""Generate golden test vectors from the Python REFERENCE implementation.

Honest scope: these vectors prove the C++ core behaves like the Python core (consistency).
They do NOT prove the behaviour is correct - correctness is checked by the hand-computed
unit tests in tests/unit/. All inputs here are synthetic test inputs, not measurements.

Usage:  python conformance/generate_golden.py [output_dir]
"""
import math
import os
import random
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "core_python"))

from lumenest.types import *
from lumenest.validation import ValidationConfig, validate_light_sample
from lumenest.tilt import TiltConfig, TiltValidator
from lumenest.calibration import (CalibrationProfile, TemperatureModel, TiltModel, BgWindow, build_profile,
                                  default_relative_profile, finalize, export_compact, relative_response,
                                  apply_calibration)
from lumenest.compensation import CompensationSwitches, apply_compensation
from lumenest.dose import DoseIntegrator, DoseConfig
from lumenest.alerts import AlertMachine, AlertConfig, AlertInput
from lumenest.display import DisplayModel, format_display, buzzer_is_on, PATTERNS
from lumenest.sensors.monitor import ChannelMonitor, MonitorConfig
from lumenest.engine import LumenestEngine, EngineConfig
from lumenest.calibration import ProfileStore


def f(x):
    if isinstance(x, bool):
        return "1" if x else "0"
    if isinstance(x, float):
        if x != x: return "nan"
        if x in (float("inf"), float("-inf")): return "inf" if x > 0 else "-inf"
        return repr(x)
    return str(int(x)) if hasattr(x, "__int__") and not isinstance(x, str) else str(x)


class W:
    def __init__(self, path, header):
        self.f = open(path, "w", newline="\n")
        self.f.write("#" + header + "\n")

    def row(self, *vals):
        self.f.write(",".join(f(v) for v in vals) + "\n")

    def raw(self, line):
        self.f.write(line + "\n")

    def close(self): self.f.close()


# ------------------------------------------------------------------ profiles
def make_profiles():
    rel = [1.0 + i for i in range(10)]
    ref = [2.0 * x + 1.0 for x in rel]
    phys, _ = build_profile("TEST_ONLY_physical", "synthetic-test", "1.0.0", 1, rel, ref, source=DataSource.REAL,
                            reference_meta=dict(instrument="TEST-REF", model="TEST", serial="TEST-1",
                                                calibration_date="2026-01-01"))
    comp = finalize(CalibrationProfile("TEST_ONLY_comp", "synthetic-test", profile_version="1.0.0",
                                       bg_window=BgWindow(True, 0.8, 2.0),
                                       temperature=TemperatureModel(0.01, 25.0, True),
                                       tilt=TiltModel(0.01, 0.0005, True)))
    unval = finalize(CalibrationProfile("TEST_ONLY_unvalidated", "synthetic-test", profile_version="1.0.0",
                                        channel=2, temperature=TemperatureModel(0.01, 25.0, False),
                                        tilt=TiltModel(0.01, 0.0, False)))
    return {"relative": default_relative_profile(), "physical": phys, "comp": comp, "unvalidated": unval}


# ---------------------------------------------------------------- validation
def gen_validation(out):
    w = W(os.path.join(out, "validation.csv"),
          "status,clear,red,green,blue,gain,atime,ambient,cfg_gain,cfg_atime,sat_frac,min_clear_ratio,amb_frac,"
          "bg_enabled,bg_min,bg_max,bg_min_green | validity,reasons")
    rng = random.Random(1234)
    cases = []
    base = dict(status=0, clear=1000.0, red=300.0, green=400.0, blue=500.0, gain=1, atime=219, ambient=-1.0)
    lim = 0.98 * 37925.0
    for ov in [{}, dict(clear=0.0, red=0.0, green=0.0, blue=0.0), dict(status=1), dict(status=2), dict(status=3),
               dict(clear=lim - 0.5, red=100.0, green=100.0, blue=100.0), dict(clear=lim, red=100.0, green=100.0, blue=100.0),
               dict(blue=39000.0, clear=40000.0), dict(clear=-1.0), dict(red=float("nan")), dict(blue=70000.0),
               dict(clear=100.0), dict(clear=250.0, red=100.0, green=100.0, blue=500.0), dict(gain=4), dict(atime=200),
               dict(ambient=200.0), dict(ambient=200.1), dict(clear=0.0, red=0.0, green=0.0, blue=0.0, ambient=5.0),
               dict(clear=37925.0, red=0.0, green=0.0, blue=0.0, ambient=30000.0), dict(green=5.0, blue=100.0)]:
        cases.append(dict(base, **ov))
    for _ in range(400):
        cases.append(dict(base, clear=rng.uniform(-100, 70000), red=rng.uniform(-100, 70000),
                          green=rng.uniform(-100, 70000), blue=rng.uniform(-100, 70000),
                          ambient=rng.choice([-1.0, 0.0, 100.0, 40000.0]), status=rng.choice([0, 0, 0, 0, 1]),
                          gain=rng.choice([1, 1, 1, 4]), atime=rng.choice([219, 219, 219, 100])))
    for _ in range(200):                     # realistic region with bg screening on
        cases.append(dict(base, clear=rng.uniform(100, 20000), red=rng.uniform(10, 5000),
                          green=rng.uniform(0, 8000), blue=rng.uniform(0, 8000),
                          ambient=rng.choice([-1.0, 50.0]), bg=1))
    for c in cases:
        bg = c.get("bg", 0)
        cfg = ValidationConfig(gain_x=1, atime=219, bg_enabled=bool(bg), bg_min=1.0, bg_max=2.0)
        r = LightReading(t_ms=0, status=c["status"], clear=c["clear"], red=c["red"], green=c["green"],
                         blue=c["blue"], gain_x=c["gain"], atime=c["atime"], ambient_clear=c["ambient"])
        v = validate_light_sample(r, cfg)
        w.row(c["status"], c["clear"], c["red"], c["green"], c["blue"], c["gain"], c["atime"], c["ambient"],
              1, 219, cfg.sat_fraction, cfg.min_clear_ratio, cfg.ambient_fraction_max, bg, cfg.bg_min, cfg.bg_max,
              cfg.bg_min_green_counts, int(v.validity), v.reasons)
    w.close()


# --------------------------------------------------------------------- tilt
def gen_tilt(out):
    w = W(os.path.join(out, "tilt.csv"),
          "seq,status,ax,ay,az,max_tilt,hyst,mag_min,mag_max,up_sign | state,tilt,pitch,roll,mag")
    rng = random.Random(99)
    seqs = []
    def g(deg, about="x"):
        t = math.radians(deg)
        return (0.0, math.sin(t), math.cos(t)) if about == "x" else (math.sin(t), 0.0, math.cos(t))
    seqs.append([(0, *g(a)) for a in (0, 5, 9.9, 10.0, 10.5, 9.9, 9.0, 8.5, 8.01, 7.9, 12, 5)])
    seqs.append([(0, *g(a, "y")) for a in (0, 20, 45, 60, 89, 3)])
    seqs.append([(0, 0, 0, 1.5), (0, 0, 0, 0.0), (0, 0, 0, 0.85), (0, 0, 0, 1.15), (0, 0, 0, 0.849), (1, 0, 0, 1),
                 (2, 0, 0, 1), (3, 0, 0, 1), (0, float("nan"), 0, 1), (0, 0, 0, -1.0), (0, 0.3, -0.2, 0.9)])
    seqs.append([(0, rng.uniform(-1.2, 1.2), rng.uniform(-1.2, 1.2), rng.uniform(-1.2, 1.2)) for _ in range(300)])
    seqs.append([(0, *g(rng.uniform(0, 25))) for _ in range(200)])
    # exact-boundary sequence: limit 2, hysteresis 2 -> the latch may only release when tilt < 0 (never for tilt == 0)
    seqs.append([(0, *g(5)), (0, 0.0, 0.0, 1.0), (0, 0.0, 0.0, 1.0), (0, *g(1)), (0, 0.0, 0.0, 1.0)])
    for sid, seq in enumerate(seqs):
        up = -1 if sid == 1 else 1
        limit, hyst = (2.0, 2.0) if sid == len(seqs) - 1 else (10.0, 2.0)
        v = TiltValidator(TiltConfig(limit, hyst, 0.85, 1.15, up))
        for st, ax, ay, az in seq:
            r = v.update(st, ax, ay, az)
            w.row(sid, st, ax, ay, az, limit, hyst, 0.85, 1.15, up, int(r.state), r.tilt_deg, r.pitch_deg, r.roll_deg, r.mag_g)
    w.close()


# ------------------------------------------------------------- calibration
def gen_profiles_and_calibration(out):
    profs = make_profiles()
    for k, p in profs.items():
        open(os.path.join(out, "profile_%s.txt" % k), "w", newline="\n").write(export_compact(p))
    w = W(os.path.join(out, "calibration.csv"), "profile,counts,gain,atime,channel | rel,value,unit,physical_allowed")
    rng = random.Random(5)
    for k, p in profs.items():
        for _ in range(60):
            counts = rng.choice([0.0, 1.0, 500.0, 37000.0]) if rng.random() < .3 else rng.uniform(0, 30000)
            gain = rng.choice([1, 4, 16, 64]); atime = rng.choice([219, 255, 0, 100])
            rel = relative_response(counts, gain, atime)
            v, u = apply_calibration(p, rel)
            w.row(k, counts, gain, atime, p.channel, rel, v, int(u), p.physical_allowed)
    w.close()

    w = W(os.path.join(out, "compensation.csv"),
          "profile,sw_tilt,sw_temp,value,tilt_state,tilt_deg,temp_valid,temp_c | value,tilt_status,temp_status,tilt_factor,temp_factor")
    for k, p in profs.items():
        for _ in range(120):
            sw = CompensationSwitches(rng.random() < .6, rng.random() < .6)
            val = rng.uniform(0, 50); ts = rng.choice([0, 0, 0, 1, 2, 3]); td = rng.uniform(0, 70)
            tv = rng.random() < .7; tc = rng.uniform(-45, 130)
            r = apply_compensation(val, p, sw, ts, td, tv, tc)
            w.row(k, sw.tilt_enabled, sw.temp_enabled, val, ts, td, tv, tc, r.value, int(r.tilt_status),
                  int(r.temp_status), r.tilt_factor, r.temp_factor)
    w.close()
    return profs


# --------------------------------------------------------------------- dose
def gen_dose(out):
    w = W(os.path.join(out, "dose.csv"),
          "seq,cmd,t_ms,value,valid,unit,max_gap | result,dose,valid_s,paused_s,gap_s,total_s,state,unit_lock,session_id,"
          "rej_nm,rej_unit,ignored,samples")
    rng = random.Random(21)
    def emit(sid, d, cmd, t, v, ok, unit, gap, res):
        w.row(sid, cmd, t, v, ok, unit, gap, res, d.dose, d.valid_s, d.paused_invalid_s, d.gap_s, d.total_s,
              int(d.state), d.unit, d.session_id, d.rejected_nonmonotonic, d.rejected_unit, d.ignored, d.sample_count)
    scripts = []
    s1 = [("A", 0, 1.0, 1, 1)] + [("S", 0, 0, 0, 0)]                   # ignored before start (first row below)
    scripts.append([("A", 0, 5.0, 1, 1), ("S", 100, 0, 0, 0)] + [("A", 100 + i * 1000, float(i), 1, 1) for i in range(11)] +
                   [("A", 11100, 10.0, 0, 1), ("A", 12100, 10.0, 0, 1), ("A", 13100, 10.0, 1, 1),
                    ("A", 13100, 10.0, 1, 1), ("A", 12000, 10.0, 1, 1), ("A", 14100, 10.0, 1, 2),
                    ("A", 30000, 10.0, 1, 1), ("A", 31000, float("nan"), 1, 1), ("A", 32000, -1.0, 1, 1),
                    ("A", 33000, 7.0, 1, 1), ("P", 0, 0, 0, 0), ("A", 34000, 7.0, 1, 1), ("S", 90000, 0, 0, 0),
                    ("A", 90000, 7.0, 1, 1), ("A", 91000, 7.0, 1, 1), ("R", 0, 0, 0, 0), ("A", 0, 1.0, 1, 1),
                    ("S", 0, 0, 0, 0), ("A", 0, 2.0, 1, 2), ("A", 1000, 2.0, 1, 2)])
    t0 = 0xFFFFFC18
    scripts.append([("S", t0, 0, 0, 0)] + [("A", (t0 + i * 700) & 0xFFFFFFFF, 10.0, 1, 1) for i in range(8)])
    t = 0; rs = [("S", 0, 0, 0, 0)]
    for _ in range(600):
        t += rng.choice([500, 1000, 1000, 1000, 2500, 5000, 5001, 9000]); rs.append(("A", t, rng.uniform(0, 30), rng.random() < .75, 1))
    scripts.append(rs)
    for sid, sc in enumerate(scripts):
        d = DoseIntegrator(DoseConfig(5000))
        for cmd, t, v, ok, unit in sc:
            res = -1
            if cmd == "S": d.start(t)
            elif cmd == "P": d.stop()
            elif cmd == "R": d.reset()
            else: res = int(d.add_sample(t, v, bool(ok), unit))
            emit(sid, d, cmd, t, v, ok, unit, 5000, res)
    w.close()


# ------------------------------------------------------------------- alerts
def gen_alerts(out):
    w = W(os.path.join(out, "alerts.csv"),
          "seq,cmd,t_ms,fault,sat,inval,repos,value_valid,value,thr,low_dur,hyst,recover,init | state,alarm,pattern,ack,low_el,ack_result")
    we = W(os.path.join(out, "alerts_events.csv"), "seq,index,t_ms,kind,from,to")
    rng = random.Random(8)
    cfgs = [AlertConfig(10.0, 60000, 0.05, 2000, 3000), AlertConfig(5.0, 5000, 0.1, 0, 0), AlertConfig(10.0, 60000, 0.05, 2000, 3000)]
    scripts = []
    s = []
    for t in range(0, 10000, 1000): s.append(("T", t, 0, 0, 0, 0, 1, 20.0))
    for t in range(10000, 75000, 1000): s.append(("T", t, 0, 0, 0, 0, 1, 5.0))
    s.append(("K", 75500, 0, 0, 0, 0, 1, 5.0))
    for t in range(76000, 80000, 1000): s.append(("T", t, 0, 0, 0, 0, 1, 10.3))
    for t in range(80000, 84000, 1000): s.append(("T", t, 0, 0, 0, 0, 1, 12.0))
    for t, fl in [(84000, (0, 0, 0, 1)), (85000, (0, 0, 1, 1)), (86000, (0, 1, 1, 1)), (87000, (1, 1, 1, 1)),
                  (88000, (1, 1, 1, 0)), (89000, (0, 0, 0, 0)), (90000, (0, 0, 0, 0)), (92000, (0, 0, 0, 0)),
                  (93000, (0, 0, 0, 0))]:
        s.append(("T", t, *fl, 1, 20.0))
    s.append(("K", 93500, 0, 0, 0, 0, 1, 20.0))
    scripts.append(s)
    s = []; t = 0
    for _ in range(400):
        t += rng.choice([100, 500, 1000, 3000]); 
        if rng.random() < 0.05: s.append(("K", t, 0, 0, 0, 0, 1, 1.0)); continue
        s.append(("T", t, int(rng.random() < .08), int(rng.random() < .08), int(rng.random() < .1),
                  int(rng.random() < .1), int(rng.random() < .85), rng.uniform(0, 12)))
    scripts.append(s)
    s = []; t0 = 0xFFFFFFFF - 30000
    for i in range(0, 90000, 1000): s.append(("T", (t0 + i) & 0xFFFFFFFF, 0, 0, 0, 0, 1, 5.0))
    scripts.append(s)
    for sid, (sc, cfg) in enumerate(zip(scripts, cfgs)):
        m = AlertMachine(cfg)
        for cmd, t, fa, sa, iv, rp, vv, val in sc:
            ar = -1
            if cmd == "K":
                ar = int(m.acknowledge(t)); o = m._output(t)
            else:
                o = m.update(AlertInput(t, bool(fa), bool(sa), bool(iv), bool(rp), bool(vv), val))
            w.row(sid, cmd, t, fa, sa, iv, rp, vv, val, cfg.low_threshold, cfg.low_duration_ms, cfg.low_hyst_frac,
                  cfg.recover_ms, cfg.init_ms, int(o.state), o.alarm_active, int(o.pattern), o.acknowledged,
                  o.low_elapsed_ms, ar)
        for i, e in enumerate(m.events):
            we.row(sid, i, e.t_ms, e.kind, int(e.from_state), int(e.to_state))
    w.close(); we.close()


# ------------------------------------------------------------ display/buzzer
def gen_display(out):
    w = W(os.path.join(out, "display.csv"),
          "alert,value_valid,value,unit,dose,dose_unit,tilt_state,tilt_deg,validity,temp_valid,temp_c,low_el,low_dur,"
          "alarm,ack,session,source,profile | line0|line1|...|line7")
    rng = random.Random(3)
    for _ in range(400):
        m = DisplayModel(alert_state=rng.choice(list(AlertState)), value_valid=rng.random() < .8,
                         value=10 ** rng.uniform(-3, 7), unit=rng.choice([1, 2]), dose=10 ** rng.uniform(-3, 7),
                         dose_unit=rng.choice([1, 2]), tilt_state=rng.choice(list(TiltState)),
                         tilt_deg=rng.uniform(0, 90), light_validity=rng.choice(list(Validity)),
                         temp_valid=rng.random() < .7, temp_c=rng.uniform(-40, 125),
                         low_elapsed_ms=rng.choice([0, 0, 23400, 59999]), low_duration_ms=60000,
                         alarm_active=rng.random() < .5, acknowledged=rng.random() < .3,
                         session=rng.choice(list(SessionState)), source=rng.choice(list(DataSource)),
                         profile_id=rng.choice(["", "relative", "TEST_ONLY_physical_long_name"]))
        lines = format_display(m)
        w.raw(",".join(f(x) for x in (int(m.alert_state), m.value_valid, m.value, int(m.unit), m.dose, int(m.dose_unit),
                                      int(m.tilt_state), m.tilt_deg, int(m.light_validity), m.temp_valid, m.temp_c,
                                      m.low_elapsed_ms, m.low_duration_ms, m.alarm_active, m.acknowledged,
                                      int(m.session), int(m.source), m.profile_id)) + "," + "|".join(lines))
    w.close()
    w = W(os.path.join(out, "buzzer.csv"), "pattern,elapsed_ms | on")
    for p in (1, 2, 3, 0):
        for t in list(range(0, 4100, 50)) + [10 ** 6 + 7, 4294967295]:
            w.row(p, t, buzzer_is_on(p, t))
    w.close()


# ------------------------------------------------------------------ monitor
def gen_monitor(out):
    w = W(os.path.join(out, "monitor.csv"), "seq,interval,fault_after,stale_factor,op,now,ok | state,due,failures")
    rng = random.Random(4)
    for sid, (iv, fa, sf) in enumerate([(1000, 3, 5), (100, 1, 2), (500, 5, 10)]):
        m = ChannelMonitor(MonitorConfig(iv, fa, sf)); t = 0
        for _ in range(250):
            t = (t + rng.choice([50, 100, 400, 1000, 2000, 6000])) & 0xFFFFFFFF
            op = rng.choice(["U", "U", "Q", "D"])
            ok = rng.random() < .6
            if op == "U": m.update(t, ok)
            if op == "D": m.mark_polled(t)
            w.row(sid, iv, fa, sf, op, t, ok, int(m.state(t)), m.due(t), m.failures)
    w.close()


# ----------------------------------------------------------------- defaults
def gen_defaults(out):
    """Every configuration default must be identical in Python and C++ (guards against silent drift)."""
    w = W(os.path.join(out, "defaults.csv"), "name,value")
    v, t, a, d, m = ValidationConfig(), TiltConfig(), AlertConfig(), DoseConfig(), MonitorConfig()
    for name, val in [("validation.gain_x", v.gain_x), ("validation.atime", v.atime), ("validation.sat_fraction", v.sat_fraction),
                      ("validation.min_clear_ratio", v.min_clear_ratio), ("validation.ambient_fraction_max", v.ambient_fraction_max),
                      ("validation.bg_enabled", v.bg_enabled), ("validation.bg_min", v.bg_min), ("validation.bg_max", v.bg_max),
                      ("validation.bg_min_green_counts", v.bg_min_green_counts),
                      ("tilt.max_tilt_deg", t.max_tilt_deg), ("tilt.hysteresis_deg", t.hysteresis_deg), ("tilt.mag_min_g", t.mag_min_g),
                      ("tilt.mag_max_g", t.mag_max_g), ("tilt.up_sign", t.up_sign),
                      ("alert.low_threshold", a.low_threshold), ("alert.low_duration_ms", a.low_duration_ms),
                      ("alert.low_hyst_frac", a.low_hyst_frac), ("alert.recover_ms", a.recover_ms), ("alert.init_ms", a.init_ms),
                      ("dose.max_gap_ms", d.max_gap_ms), ("monitor.interval_ms", m.interval_ms),
                      ("monitor.fault_after_failures", m.fault_after_failures), ("monitor.stale_factor", m.stale_factor),
                      ("engine.imu_required", EngineConfig().imu_required), ("event_capacity", __import__("lumenest.alerts", fromlist=["x"]).EVENT_CAPACITY),
                      ("physical_claim_max_error_pct", __import__("lumenest.calibration", fromlist=["x"]).PHYSICAL_CLAIM_MAX_ERROR_PCT),
                      ("atime_step_ms", __import__("lumenest.validation", fromlist=["x"]).ATIME_STEP_MS)]:
        w.row(name, val)
    w.close()


# ------------------------------------------------------------------- engine
def gen_engine(out, profs):
    def scenario(name, profile_key, thr, sw_tilt, sw_temp, imu_req, ticks):
        w = W(os.path.join(out, "engine_%s.csv" % name),
              "cmd,t_ms,l_status,clear,red,green,blue,gain,atime,ambient,i_status,ax,ay,az,t_status,temp_c | "
              "validity,reasons,tilt_state,tilt_deg,temp_valid,rel,value,value_valid,unit,tilt_comp,temp_comp,dose,"
              "dose_unit,valid_s,paused_s,gap_s,session,alert,alarm,pattern,ack,low_el,line0|..|line7")
        w.raw("@profile=%s" % profile_key); w.raw("@threshold=%r" % thr)
        w.raw("@sw_tilt=%d" % sw_tilt); w.raw("@sw_temp=%d" % sw_temp); w.raw("@imu_required=%d" % imu_req)
        store = ProfileStore(); store.add(profs[profile_key])
        cfg = EngineConfig(alert=AlertConfig(thr, 60000, 0.05, 2000, 3000), imu_required=bool(imu_req))
        e = LumenestEngine(store, cfg, CompensationSwitches(bool(sw_tilt), bool(sw_temp)))
        for (cmd, t, ls, c, r, g, b, gain, atime, amb, ist, ax, ay, az, ts, tc) in ticks:
            if cmd == 1: e.start_session(t)
            elif cmd == 2: e.stop_session()
            elif cmd == 3: e.reset_session()
            elif cmd == 4: e.acknowledge(t)
            L = LightReading(t_ms=t, status=ls, clear=c, red=r, green=g, blue=b, gain_x=gain, atime=atime, ambient_clear=amb)
            I = ImuReading(t_ms=t, status=ist, ax=ax, ay=ay, az=az)
            T = TempReading(t_ms=t, status=ts, temp_c=tc)
            o = e.process(t, L, I, T)
            lines = e.display_lines(o)
            w.raw(",".join(f(x) for x in (cmd, t, ls, c, r, g, b, gain, atime, amb, ist, ax, ay, az, ts, tc,
                  o.validity, o.reasons, o.tilt_state, o.tilt_deg, o.temp_valid, o.relative_response, o.value,
                  o.value_valid, o.unit, o.tilt_comp, o.temp_comp, o.dose, o.dose_unit, o.dose_valid_s,
                  o.dose_paused_s, o.dose_gap_s, o.session, o.alert_state, o.alarm_active, o.pattern,
                  o.acknowledged, o.low_elapsed_ms)) + "," + "|".join(lines))
        w.close()

    def tk(cmd, t, blue=500.0, ls=0, clear=1000.0, amb=-1.0, tilt=0.0, mag=1.0, ist=0, ts=0, tc=25.0, gain=1, atime=219, red=300.0, green=400.0):
        a = math.radians(tilt)
        return (cmd, t, ls, clear, red, green, blue, gain, atime, amb, ist, 0.0, math.sin(a) * mag, math.cos(a) * mag, ts, tc)

    ticks = []; t = 0
    def add(n, **kw):
        nonlocal t
        for _ in range(n):
            ticks.append(tk(1 if not ticks else 0, t, **kw)); t += 1000
    add(10)                                         # normal
    add(2, amb=500.0)                               # ambient contamination
    add(3)
    add(2, clear=40000.0, blue=39000.0)             # saturated
    add(3, clear=35000.0, red=100.0, green=100.0, blue=100.0)   # 0.92 of full scale: valid at the 0.98 default
    add(3, clear=150.0)                             # clear < 0.5*max(RGB): implausible with the default ratio
    add(3, clear=1000.0, amb=150.0)                 # ambient 15 %: valid with the default 20 % limit
    add(3, clear=1000.0, amb=250.0)                 # ambient 25 %: contaminated
    add(4)
    add(6, tilt=9.0)                                # inside the default 10 deg limit
    add(3)
    add(3, tilt=11.0)                               # beyond the default limit
    add(3, tilt=9.0)                                # inside hysteresis band (limit 10, exit below 8)
    add(3, tilt=7.0)
    add(6, tilt=30.0)                               # reposition
    add(4)
    add(3, mag=1.5)                                 # bumped: unreliable -> invalid
    add(4, ist=1)                                   # imu fault
    add(5, ls=2)                                    # light bus error
    add(3, clear=100.0)                             # implausible
    add(2, ts=1, tc=0.0)                            # temp sensor missing (no effect, relative profile)
    add(18)
    add(70, blue=50.0)                              # sustained low
    ticks[-5] = (4,) + ticks[-5][1:]   # acknowledge mid-alert
    add(10)                                         # recover
    t += 30000; add(4)                              # 30 s data hole
    ticks.append(tk(2, t)); t += 1000
    ticks.append(tk(0, t)); t += 1000
    ticks.append(tk(1, t)); t += 1000
    add(3)
    ticks.append(tk(3, t)); t += 1000
    add(3)
    scenario("basic", "relative", 2.0, 0, 0, 1, ticks)

    ticks = []; t = 0
    rng = random.Random(77)
    for i in range(150):
        ticks.append(tk(1 if i == 0 else 0, t, blue=rng.uniform(300, 900), tilt=rng.choice([0, 2, 5, 8, 12]),
                        ts=rng.choice([0, 0, 0, 1]), tc=rng.uniform(15, 45), clear=1500.0,
                        ist=0 if rng.random() < .95 else 2)); t += 1000
    scenario("comp", "comp", 3.0, 1, 1, 1, ticks)
    scenario("comp_noimu", "comp", 3.0, 1, 1, 0, ticks)

    ticks = []; t = 0
    for i in range(130):
        ticks.append(tk(1 if i == 0 else 0, t, blue=1000.0 if i < 60 else 20.0)); t += 1000
    scenario("physical", "physical", 5.0, 0, 0, 1, ticks)

    ticks = []; t = 0
    for i in range(60):
        ticks.append(tk(1 if i == 0 else 0, t, blue=800.0)); t += 1000
    scenario("unvalidated", "unvalidated", 1.0, 1, 1, 1, ticks)


def main(out):
    os.makedirs(out, exist_ok=True)
    gen_validation(out); gen_tilt(out)
    profs = gen_profiles_and_calibration(out)
    gen_dose(out); gen_alerts(out); gen_display(out); gen_monitor(out); gen_defaults(out); gen_engine(out, profs)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "conformance", "vectors"))
