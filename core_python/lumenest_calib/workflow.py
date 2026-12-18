"""Reference calibration workflow.

  new_session  -> capture (one level at a time, operator enters the reference radiometer reading) -> finalize (fit + checks)
  -> candidate profile (NOT active) -> accept (versioned, saved, history entry) | reject.

Coefficients come only from the fit of operator-entered (level, reference) pairs. Nothing is pre-filled. The fit, held-out split
and the physical-units rule are the frozen Phase-3 functions (build_profile / physical_allowed). SIMULATED sessions create
SIMULATED-only profiles (never physical). Profiles are stored per data source and loaded only by a backend of that source."""
import dataclasses
import datetime
import json
import os
import re
import secrets
import threading
from dataclasses import asdict
from typing import Dict, Optional

from lumenest.calibration import (build_profile, physical_allowed, export_profile_json, import_profile_json, CalibrationError, CalibrationProfile)
from lumenest.types import DataSource
from lumenest_analysis import e1 as e1mod
from lumenest_analysis.studyio import write_study, StudyError, reference_meta_complete, sha256_file
from .capture import CaptureConfig, sample_ok, summarise
from .history import CalibrationHistory

ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,40}$")
SID_RE = re.compile(r"^cal_[0-9]{8}_[0-9]{6}_[0-9a-f]{4}$")
LEVEL_RE = re.compile(r"^[A-Za-z0-9_-]{1,24}$")
META_KEYS = ("instrument", "model", "serial", "calibration_date", "traceability")


class CalibError(ValueError):
    def __init__(self, message, code="bad_request", http=400):
        super().__init__(message); self.code, self.http = code, http


def _utc():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _text(v, name, n=80, required=False):
    if v is None or v == "":
        if required: raise CalibError("%s is required" % name)
        return ""
    if not isinstance(v, str) or len(v) > n or any(ord(c) < 32 for c in v):
        raise CalibError("%s must be text of at most %d characters" % (name, n))
    return v


def bump_version(prev: Optional[str]) -> str:
    if not prev: return "1.0.0"
    a, b, c = (int(x) for x in prev.split("."))
    return "%d.%d.0" % (a, b + 1)


class CalibrationManager:
    def __init__(self, service):
        self.svc = service
        self.src = service.source
        self.dir = os.path.join(os.path.dirname(service.recorder.dir), service.source.name.lower(), "calibration")
        self.history = CalibrationHistory(os.path.join(self.dir, "history.jsonl"), service.source.name)
        self.lock = threading.RLock()
        self.sessions: Dict[str, dict] = {}
        self.capture = None                                   # active capture dict
        self.cfg = CaptureConfig()
        os.makedirs(self.dir, exist_ok=True)
        for f in sorted(os.listdir(self.dir)):
            if f.startswith("session_") and f.endswith(".json"):
                try:
                    s = json.load(open(os.path.join(self.dir, f)))
                    if s.get("source") == self.src.name and SID_RE.match(s.get("id", "")):
                        self.sessions[s["id"]] = s
                except ValueError:
                    pass
        service.observers.append(self._on_tick)

    # ------------------------------------------------------------ persistence
    def _save(self, s):
        p = os.path.join(self.dir, "session_%s.json" % s["id"])
        tmp = p + ".tmp"
        json.dump(s, open(tmp, "w"), indent=1, default=str); os.replace(tmp, p)

    def _get(self, sid) -> dict:
        if not isinstance(sid, str) or not SID_RE.match(sid) or sid not in self.sessions:
            raise CalibError("calibration session not found", "not_found", 404)
        return self.sessions[sid]

    # ------------------------------------------------------------ sessions
    def new_session(self, b: dict) -> dict:
        pid = b.get("profile_id", "")
        if not isinstance(pid, str) or not ID_RE.match(pid):
            raise CalibError("profile_id must be 1-40 characters of A-Z a-z 0-9 _ . -")
        meta = {k: _text((b.get("reference") or {}).get(k), "reference." + k) for k in META_KEYS}
        s = {"id": "cal_%s_%s" % (datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S"), secrets.token_hex(2)),
             "source": self.src.name, "created_utc": _utc(), "state": "open", "profile_id": pid, "lamp_type": _text(b.get("lamp_type"), "lamp_type", required=True),
             "operator": _text(b.get("operator"), "operator"), "notes": _text(b.get("notes"), "notes", 200), "reference": meta,
             "reference_complete": reference_meta_complete({"reference": meta}), "levels": [], "candidate": None}
        with self.lock:
            self.sessions[s["id"]] = s; self._save(s)
            self.history.append("session_created", session=s["id"], profile_id=pid, lamp_type=s["lamp_type"], reference_complete=s["reference_complete"])
        return self.view(s)

    def view(self, s) -> dict:
        v = dict(s); v["capture"] = self.capture_status(s["id"]); return v

    def list(self) -> list:
        return [{"id": s["id"], "state": s["state"], "profile_id": s["profile_id"], "created_utc": s["created_utc"], "levels": len(s["levels"]),
                 "levels_ok": sum(1 for l in s["levels"] if l["quality_ok"])} for s in sorted(self.sessions.values(), key=lambda x: x["id"], reverse=True)]

    # ------------------------------------------------------------ capture
    def start_capture(self, sid, level_id, reference, n_samples) -> dict:
        with self.lock:
            s = self._get(sid)
            if s["state"] not in ("open", "candidate"):
                raise CalibError("session is %s" % s["state"], "conflict", 409)
            if not isinstance(level_id, str) or not LEVEL_RE.match(level_id):
                raise CalibError("level_id must be 1-24 characters of A-Z a-z 0-9 _ -")
            if any(l["level_id"] == level_id for l in s["levels"]):
                raise CalibError("level %s already captured (discard it first)" % level_id, "conflict", 409)
            if isinstance(reference, bool) or not isinstance(reference, (int, float)) or not (0 < reference <= 1e6) or reference != reference:
                raise CalibError("reference must be a number > 0 (the reference radiometer reading for this level)")
            if isinstance(n_samples, bool) or not isinstance(n_samples, int) or not (5 <= n_samples <= 600):
                raise CalibError("n_samples must be an integer 5..600")
            if self.capture is not None:
                raise CalibError("another capture is running (%s)" % self.capture["level_id"], "conflict", 409)
            self.capture = {"sid": sid, "level_id": level_id, "reference": float(reference), "n_target": n_samples, "samples": [], "rejected": {}, "total": 0}
        return self.capture_status(sid)

    def abort_capture(self):
        with self.lock:
            self.capture = None

    def capture_status(self, sid=None) -> Optional[dict]:
        c = self.capture
        if c is None or (sid and c["sid"] != sid):
            return None
        return {"level_id": c["level_id"], "reference": c["reference"], "n_target": c["n_target"], "n_valid": len(c["samples"]), "n_rejected": sum(c["rejected"].values()),
                "rejected_by_reason": dict(c["rejected"])}

    def _on_tick(self, o, L, snap):
        with self.lock:
            c = self.capture
            if c is None:
                return
            c["total"] += 1
            why = sample_ok(o)
            if why:
                c["rejected"][why] = c["rejected"].get(why, 0) + 1
            else:
                c["samples"].append({"t_ms": o.t_ms, "rel": o.relative_response, "tilt": o.tilt_deg, "temp_c": o.temp_c if o.temp_valid else None})
            if len(c["samples"]) >= c["n_target"] or c["total"] >= 3 * c["n_target"]:
                self.capture = None
                lv = summarise(c["level_id"], c["reference"], c["samples"], c["rejected"], self.cfg)
                lv["samples"] = [{"t_ms": x["t_ms"], "rel": x["rel"], "tilt": x["tilt"], "temp_c": x["temp_c"]} for x in c["samples"]]
                s = self.sessions[c["sid"]]; s["levels"].append(lv); self._save(s)
                self.history.append("level_captured", session=s["id"], level=lv["level_id"], reference=lv["reference"], n_valid=lv["n_valid"],
                                    quality_ok=lv["quality_ok"], problems=lv["problems"])

    def discard_level(self, sid, level_id):
        with self.lock:
            s = self._get(sid)
            if s["state"] not in ("open", "candidate"):
                raise CalibError("session is %s" % s["state"], "conflict", 409)
            keep = [l for l in s["levels"] if l["level_id"] != level_id]
            if len(keep) == len(s["levels"]):
                raise CalibError("level not found", "not_found", 404)
            s["levels"], s["state"], s["candidate"] = keep, "open", None; self._save(s)
            self.history.append("level_discarded", session=sid, level=level_id)
        return self.view(s)

    # ------------------------------------------------------------ finalize
    def finalize(self, sid, b: dict) -> dict:
        with self.lock:
            s = self._get(sid)
            if s["state"] not in ("open", "candidate"):
                raise CalibError("session is %s" % s["state"], "conflict", 409)
            if self.capture is not None:
                raise CalibError("a capture is still running", "conflict", 409)
            degree = b.get("degree", 1)
            if isinstance(degree, bool) or degree not in (1, 2, 3):
                raise CalibError("degree must be 1, 2 or 3")
            hf = b.get("heldout_fraction", 0.3)
            if isinstance(hf, bool) or not isinstance(hf, (int, float)) or not (0.1 <= hf <= 0.5):
                raise CalibError("heldout_fraction must be 0.1..0.5")
            min_levels = b.get("min_levels", 6)
            if isinstance(min_levels, bool) or not isinstance(min_levels, int) or not (4 <= min_levels <= 50):
                raise CalibError("min_levels must be an integer 4..50")
            good = sorted([l for l in s["levels"] if l["quality_ok"]], key=lambda l: l["reference"])
            excluded = [{"level_id": l["level_id"], "problems": l["problems"]} for l in s["levels"] if not l["quality_ok"]]
            if len(good) < min_levels:
                raise CalibError("need at least %d levels that passed the quality gates, have %d (no coefficients are invented to fill the gap)" % (min_levels, len(good)), "insufficient_data", 422)
            if len({l["reference"] for l in good}) < len(good):
                raise CalibError("two levels have the same reference value; use distinct irradiance levels")
            parent_hist = self.svc.store._history.get(s["profile_id"], [])
            parent = parent_hist[-1] if parent_hist else self.svc.store.active()
            version = bump_version(parent_hist[-1].profile_version if parent_hist else None)
            meta = dict(s["reference"], units="uW/cm2/nm", notes="calibration session %s" % s["id"]) if (self.src == DataSource.REAL and s["reference_complete"]) else None
            try:
                prof, rep = build_profile(s["profile_id"], s["lamp_type"], version, 1, rel=[l["mean_rel"] for l in good], ref=[l["reference"] for l in good],
                                          source=self.src, reference_meta=meta, degree=degree, heldout_fraction=hf, seed=1, created_utc=_utc(),
                                          channel=parent.channel, sensor_gain_x=parent.sensor_gain_x, sensor_atime=parent.sensor_atime,
                                          bg_window=dataclasses.replace(parent.bg_window), tilt=dataclasses.replace(parent.tilt),
                                          temperature=dataclasses.replace(parent.temperature), supersedes=parent.content_hash if parent_hist else None)
            except (CalibrationError, ValueError) as e:
                raise CalibError("fit failed: %s" % e, "fit_failed", 422)
            # evidence: the study file, so the E1 pipeline can be re-run on exactly this data
            pre = "sim" if self.src == DataSource.SIMULATED else "real"
            sdir = os.path.join(self.svc.recorder.dir, "studies"); study = os.path.join(sdir, "%s_e1_%s.csv" % (pre, s["id"]))
            rows = []
            for l in s["levels"]:
                for i, x in enumerate(l["samples"], start=1):
                    rows.append({"source": self.src.name, "level_id": l["level_id"], "repeat": i, "rel_response": "%.6f" % x["rel"], "reference": "%.6f" % l["reference"],
                                 "valid": 1 if l["quality_ok"] else 0, "tilt_deg": "%.3f" % x["tilt"], "temp_c": "" if x["temp_c"] is None else "%.3f" % x["temp_c"]})
            write_study(study, self.src, ["source", "level_id", "repeat", "rel_response", "reference", "valid", "tilt_deg", "temp_c"], rows,
                        {"reference": s["reference"], "calibration_session": s["id"], "note": "captured by the calibration workflow"})
            from lumenest_analysis.studyio import load_study
            erows, emeta = load_study(study, self.src, e1mod.REQUIRED)
            e1 = e1mod.run_e1(erows, emeta, self.src, e1mod.E1Config(degree=degree, heldout_fraction=hf, min_levels=min_levels))
            phys = physical_allowed(prof)
            cand = {"profile_id": prof.profile_id, "version": prof.profile_version, "revision": prof.revision, "poly": list(prof.poly), "degree": degree,
                    "data_source": prof.data_source, "physical_allowed": bool(phys), "unit": "uW/cm2/nm" if phys else "relative", "content_hash": prof.content_hash,
                    "supersedes": prof.supersedes, "n_levels": len(good), "heldout_mean_abs_pct_error": rep.heldout_mean_abs_pct_error,
                    "heldout_max_abs_pct_error": rep.heldout_max_abs_pct_error, "n_train": rep.n_train, "n_heldout": rep.n_heldout,
                    "inherited_models": {"tilt": {"c1": prof.tilt.c1, "c2": prof.tilt.c2, "validated": prof.tilt.validated},
                                         "temperature": {"coeff_per_c": prof.temperature.coeff_per_c, "validated": prof.temperature.validated}},
                    "e1_verdict": e1["verdict"], "e1_scope": e1["claim"]["scope"], "study_file": os.path.basename(study), "study_sha256": sha256_file(study),
                    "excluded_levels": excluded, "profile_json": export_profile_json(prof), "warnings": list(e1.get("warnings", []))}
            if self.src == DataSource.SIMULATED:
                cand["warnings"].append("SIMULATED calibration: the profile is permanently SIMULATED and can never produce physical units")
            elif not s["reference_complete"]:
                cand["warnings"].append("reference radiometer metadata incomplete: relative units only")
            s["candidate"], s["state"] = cand, "candidate"; self._save(s)
            self.history.append("candidate_built", session=sid, profile_id=prof.profile_id, version=prof.profile_version, hash=prof.content_hash,
                                physical_allowed=bool(phys), heldout_mean_abs_pct_error=rep.heldout_mean_abs_pct_error, study_sha256=cand["study_sha256"])
        return self.view(s)

    def accept(self, sid, note="") -> dict:
        with self.lock:
            s = self._get(sid)
            if s["state"] != "candidate" or not s["candidate"]:
                raise CalibError("no candidate profile to accept (run finalize first)", "conflict", 409)
            try:
                prof = import_profile_json(s["candidate"]["profile_json"])
            except (CalibrationError, ValueError, KeyError, TypeError) as e:
                raise CalibError("the stored candidate profile failed its integrity check (%s); the session file was modified" % e, "integrity", 409)
            if prof.data_source not in (self.src.name,):
                raise CalibError("profile data_source %s does not match this %s backend" % (prof.data_source, self.src.name), "source_mismatch", 409)
            try:
                self.svc.store.add(prof)
            except CalibrationError as e:
                raise CalibError(str(e), "conflict", 409)
            os.makedirs(self.svc.cal_profiles_dir, exist_ok=True)
            path = os.path.join(self.svc.cal_profiles_dir, "%s_v%s_r%d.json" % (prof.profile_id, prof.profile_version, prof.revision))
            open(path, "w").write(export_profile_json(prof))
            s["state"] = "accepted"; s["accepted_utc"] = _utc(); s["accept_note"] = _text(note, "note", 200); self._save(s)
            self.history.append("accepted", session=sid, profile_id=prof.profile_id, version=prof.profile_version, hash=prof.content_hash,
                                supersedes=prof.supersedes, physical_allowed=bool(physical_allowed(prof)), note=s["accept_note"], file=os.path.basename(path))
        return self.view(s)

    def reject(self, sid, note="") -> dict:
        with self.lock:
            s = self._get(sid)
            if s["state"] not in ("open", "candidate"):
                raise CalibError("session is %s" % s["state"], "conflict", 409)
            s["state"] = "rejected"; s["candidate"] = None; self._save(s)
            self.history.append("rejected", session=sid, note=_text(note, "note", 200))
        return self.view(s)

    # ------------------------------------------------------------ profile management
    def import_profile(self, text) -> dict:
        if not isinstance(text, str) or len(text) > 20000:
            raise CalibError("profile JSON must be text (<= 20000 characters)")
        try:
            prof = import_profile_json(text)
        except (CalibrationError, ValueError, KeyError, TypeError) as e:
            raise CalibError("not a valid profile: %s" % e)
        if prof.data_source not in (self.src.name, "NONE"):
            raise CalibError("a %s-data profile cannot be imported into a %s backend" % (prof.data_source, self.src.name), "source_mismatch", 409)
        with self.lock:
            try:
                self.svc.store.add(prof)
            except CalibrationError as e:
                raise CalibError(str(e), "conflict", 409)
            os.makedirs(self.svc.cal_profiles_dir, exist_ok=True)
            open(os.path.join(self.svc.cal_profiles_dir, "%s_v%s_r%d.json" % (prof.profile_id, prof.profile_version, prof.revision)), "w").write(export_profile_json(prof))
            self.history.append("imported", profile_id=prof.profile_id, version=prof.profile_version, hash=prof.content_hash)
        return {"profile_id": prof.profile_id, "version": prof.profile_version, "hash": prof.content_hash}

    def profile_versions(self) -> list:
        out = []
        for pid in self.svc.store.ids():
            for p in self.svc.store._history[pid]:
                out.append({"id": pid, "version": p.profile_version, "revision": p.revision, "data_source": p.data_source, "physical_allowed": bool(physical_allowed(p)),
                            "hash": p.content_hash, "supersedes": p.supersedes, "created_utc": p.created_utc, "poly": list(p.poly),
                            "calibrated_against_reference": p.reference.calibrated_against_reference, "instrument": p.reference.instrument, "serial": p.reference.serial,
                            "calibration_date": p.reference.calibration_date, "heldout_mean_abs_pct_error": p.reference.heldout_mean_abs_pct_error,
                            "tilt_validated": p.tilt.validated, "temperature_validated": p.temperature.validated,
                            "active": pid == self.svc.settings.profile_id})
        return out

    def get_profile(self, pid, version):
        for p in self.svc.store._history.get(pid, []):
            if p.profile_version == version:
                return p
        raise CalibError("profile version not found", "not_found", 404)

    def compare(self, a, b) -> dict:
        pa, pb = self.get_profile(*a), self.get_profile(*b)
        n = max(len(pa.poly), len(pb.poly)); ca = list(pa.poly) + [0.0] * (n - len(pa.poly)); cb = list(pb.poly) + [0.0] * (n - len(pb.poly))
        xs = [10.0, 50.0, 100.0, 200.0]; ev = lambda c, x: sum(k * x ** i for i, k in enumerate(c))
        return {"a": "%s@%s" % a, "b": "%s@%s" % b, "poly_a": list(pa.poly), "poly_b": list(pb.poly), "poly_delta": [y - x for x, y in zip(ca, cb)],
                "output_change_pct": [{"relative_response": x, "pct": ((ev(cb, x) - ev(ca, x)) / ev(ca, x) * 100.0) if ev(ca, x) else None} for x in xs],
                "same_data_source": pa.data_source == pb.data_source, "physical_a": bool(physical_allowed(pa)), "physical_b": bool(physical_allowed(pb)),
                "tilt_changed": asdict(pa.tilt) != asdict(pb.tilt), "temperature_changed": asdict(pa.temperature) != asdict(pb.temperature)}
