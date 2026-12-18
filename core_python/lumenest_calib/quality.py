"""Data-quality checks on a recorded session CSV (any source; the source header is verified through the Phase-3 dataset layer).
Each check returns PASS / WARN / FAIL with a plain-language detail. Limits are PLACEHOLDERS to be tuned on hardware."""
import math
from typing import List, Optional

from lumenest.datasets import read_dataset, DatasetSourceError
from lumenest_analysis.studyio import parse_source, SRC_NAME

REQUIRED = ("t_ms", "source", "validity", "alert_state", "relative_response", "dose", "tilt_deg", "temp_c", "clear", "red", "green", "blue",
            "profile_id", "profile_hash", "light_status")


def _chk(name, status, detail, **extra):
    d = {"name": name, "status": status, "detail": detail}; d.update(extra); return d


def _f(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def check_rows(rows: List[dict], source: str, limits: Optional[dict] = None) -> dict:
    L = dict({"gap_factor": 2.5, "jitter_warn_pct": 10.0, "stuck_warn": 30, "stuck_fail": 120, "invalid_warn_pct": 20.0, "invalid_fail_pct": 50.0,
              "saturated_warn_pct": 5.0, "gap_fail_pct": 10.0, "min_rows": 10}, **(limits or {}))
    checks = []
    n = len(rows)
    checks.append(_chk("row_count", "PASS" if n >= L["min_rows"] else "FAIL", "%d rows (need >= %d)" % (n, L["min_rows"])))
    miss = [c for c in REQUIRED if n and c not in rows[0]]
    checks.append(_chk("schema", "FAIL" if miss else "PASS", ("missing columns: " + ", ".join(miss)) if miss else "all required columns present"))
    if n < 2 or miss:
        return _summary(checks, source, n)
    srcs = {r.get("source") for r in rows}
    checks.append(_chk("source", "PASS" if srcs == {source} else "FAIL", "all rows are %s" % source if srcs == {source} else "rows carry sources %s, expected only %s" % (sorted(map(str, srcs)), source)))
    bad_num = sum(1 for r in rows for c in ("t_ms", "relative_response", "dose", "tilt_deg") if _f(r.get(c)) is None)
    checks.append(_chk("numeric_fields", "FAIL" if bad_num else "PASS", "%d non-numeric/non-finite cells in t_ms, relative_response, dose, tilt_deg" % bad_num if bad_num else "all numeric"))
    t = [_f(r["t_ms"]) for r in rows]
    if None in t:
        return _summary(checks, source, n)
    dts = [(b - a) / 1000.0 for a, b in zip(t, t[1:])]
    nonmono = sum(1 for d in dts if d <= 0)
    checks.append(_chk("time_monotonic", "FAIL" if nonmono else "PASS", "%d non-increasing timestamps" % nonmono if nonmono else "strictly increasing"))
    pos = sorted(d for d in dts if d > 0)
    med = pos[len(pos) // 2] if pos else 0.0
    gaps = [d for d in pos if med and d > L["gap_factor"] * med]
    dur = max(t[-1] - t[0], 1) / 1000.0
    gap_pct = sum(gaps) / dur * 100.0
    checks.append(_chk("sampling_gaps", "FAIL" if gap_pct > L["gap_fail_pct"] else ("WARN" if gaps else "PASS"),
                       "%d gap(s) longer than %.1fx the median interval (%.2f s); %.1f %% of the session; longest %.1f s" % (len(gaps), L["gap_factor"], med, gap_pct, max(gaps) if gaps else 0.0),
                       gaps=len(gaps), longest_s=max(gaps) if gaps else 0.0))
    if len(pos) > 2 and med:
        m = sum(pos) / len(pos); sd = math.sqrt(sum((d - m) ** 2 for d in pos) / (len(pos) - 1)); j = sd / m * 100.0
        checks.append(_chk("interval_jitter", "WARN" if j > L["jitter_warn_pct"] else "PASS", "interval CV %.1f %% (limit %.0f %%)" % (j, L["jitter_warn_pct"]), cv_pct=j))
    dose = [_f(r["dose"]) for r in rows]
    if None not in dose:
        dec = sum(1 for a, b in zip(dose, dose[1:]) if b < a - 1e-9)
        checks.append(_chk("dose_monotonic", "FAIL" if dec else "PASS", "dose decreased %d time(s)" % dec if dec else "dose never decreases"))
        viol = sum(1 for i in range(1, n) if rows[i]["validity"] != "VALID" and dose[i] > dose[i - 1] + 1e-9)
        checks.append(_chk("dose_pauses_on_invalid", "FAIL" if viol else "PASS", "%d invalid sample(s) increased the dose" % viol if viol else "no dose accumulated on invalid samples"))
    run = best = 1
    for a, b in zip(rows, rows[1:]):
        same = all(a.get(c) == b.get(c) for c in ("clear", "red", "green", "blue")) and b.get("light_status") == "OK"
        run = run + 1 if same else 1; best = max(best, run)
    checks.append(_chk("stuck_sensor", "FAIL" if best >= L["stuck_fail"] else ("WARN" if best >= L["stuck_warn"] else "PASS"),
                       "longest run of identical raw RGBC readings: %d samples" % best, longest_run=best))
    inv = sum(1 for r in rows if r["validity"] != "VALID") / n * 100.0
    checks.append(_chk("validity_mix", "FAIL" if inv > L["invalid_fail_pct"] else ("WARN" if inv > L["invalid_warn_pct"] else "PASS"), "%.1f %% of samples not VALID" % inv, invalid_pct=inv))
    sat = sum(1 for r in rows if r["validity"] == "SATURATED") / n * 100.0
    checks.append(_chk("saturation", "WARN" if sat > L["saturated_warn_pct"] else "PASS", "%.1f %% saturated samples (limit %.0f %%)" % (sat, L["saturated_warn_pct"]), saturated_pct=sat))
    temps = [_f(r["temp_c"]) for r in rows if str(r["temp_c"]).strip() != ""]
    temps = [x for x in temps if x is not None]
    if not temps:
        checks.append(_chk("temperature", "WARN", "no temperature values recorded"))
    else:
        bad = [x for x in temps if not (-10 <= x <= 60)]
        checks.append(_chk("temperature", "WARN" if bad else "PASS", "%d value(s) outside -10..60 C" % len(bad) if bad else "range %.1f..%.1f C" % (min(temps), max(temps))))
    hashes = {r["profile_hash"] for r in rows}
    checks.append(_chk("profile_consistent", "PASS" if len(hashes) == 1 else "WARN", "one calibration profile throughout" if len(hashes) == 1 else "%d different profile hashes in one session" % len(hashes)))
    return _summary(checks, source, n, dur=dur, median_interval_s=med)


def _summary(checks, source, n, **extra):
    status = "FAIL" if any(c["status"] == "FAIL" for c in checks) else ("WARN" if any(c["status"] == "WARN" for c in checks) else "PASS")
    csv = [{"item": "%s [%s]" % (c["name"], c["status"]), "value": c["detail"]} for c in checks]
    return dict({"kind": "QUALITY", "source": source, "verdict": status, "verdict_scope": "SIMULATED_ONLY" if source == "SIMULATED" else "REAL", "n_rows": n, "checks": checks,
                 "csv_columns": ["item", "value"], "csv_rows": csv, "limits_note": "limits are placeholders, to be tuned on hardware",
                 "claim": {"physical_units_allowed": False, "scope": "data-quality screening only"}}, **extra)


def check_file(path: str, source, limits=None) -> dict:
    src = SRC_NAME[parse_source(source)]
    try:
        rows = read_dataset(path, parse_source(source))
    except DatasetSourceError as e:
        return _summary([_chk("source", "FAIL", str(e))], src, 0)
    return check_rows(rows, src, limits)
