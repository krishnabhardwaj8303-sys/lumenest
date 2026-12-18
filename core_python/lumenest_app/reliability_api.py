"""REST endpoints for reliability work (prefix /api/reliability): data quality, stability, fault campaign, long runs, ambient conformance.
Fault campaigns and long runs drive a private headless SIMULATED service and are refused on a REAL backend; quality and stability
analysis of recorded sessions work for both sources (each backend only sees its own source's files)."""
import os
import re
import threading
import time
import uuid

from lumenest_analysis import report
from lumenest_analysis.studyio import StudyError, sha256_file
from lumenest_calib import quality, stability, faults, longrun
from .ext import Extension
from .service import ServiceError

FILE_RE = re.compile(r"^[A-Za-z0-9_.-]+\.csv$")


def _num(b, key, default, lo, hi):
    v = b.get(key, default)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or not (lo <= v <= hi):
        raise ServiceError("bad_request", "%s must be a number between %s and %s" % (key, lo, hi), 400)
    return v


class ReliabilityExtension(Extension):
    prefix = "/reliability"

    def __init__(self, service):
        self.svc = service
        self.data_root = os.path.dirname(service.recorder.dir)
        self.run = None
        self.lock = threading.Lock()

    def _session_path(self, name):
        if not isinstance(name, str) or not FILE_RE.match(name):
            raise ServiceError("bad_request", "invalid file name", 400)
        p = os.path.join(self.svc.recorder.dir, name)
        if not os.path.isfile(p):
            raise ServiceError("not_found", "session file %s not found for %s data" % (name, self.svc.source.name), 404)
        return p

    def _simulated_only(self):
        if self.svc.source.name != "SIMULATED":
            raise ServiceError("source_mismatch", "This action drives the software simulator and is not available on a REAL backend.", 409)

    def _save(self, res, inputs, params):
        rep = report.envelope("REL", self.svc.source, res, inputs, params)
        report.save_report(rep, self.data_root)
        return {"report_id": rep["report_id"], "report": rep}

    def handle(self, method, sub, q, body):
        try:
            if sub == "/sessions" and method == "GET":
                d = self.svc.recorder.dir
                fs = sorted(f for f in os.listdir(d) if f.endswith(".csv")) if os.path.isdir(d) else []
                return {"source": self.svc.source.name, "files": [{"file": f, "bytes": os.path.getsize(os.path.join(d, f))} for f in fs]}
            if sub == "/quality" and method == "POST":
                p = self._session_path((body() or {}).get("file"))
                return self._save(quality.check_file(p, self.svc.source), {os.path.basename(p): sha256_file(p)}, {"analysis": "quality"})
            if sub == "/stability" and method == "POST":
                b = body() or {}; p = self._session_path(b.get("file"))
                kw = {}
                if b.get("start_s") is not None: kw["start_s"] = _num(b, "start_s", 0, 0, 1e7)
                if b.get("end_s") is not None: kw["end_s"] = _num(b, "end_s", 0, 0, 1e7)
                return self._save(stability.analyse_file(p, self.svc.source, **kw), {os.path.basename(p): sha256_file(p)}, dict({"analysis": "stability"}, **kw))
            if sub == "/faults" and method == "POST":
                self._simulated_only()
                return self._save(faults.run_campaign(int(_num(body() or {}, "seed", 1, 0, 10 ** 6)), self.svc.root), {}, {"analysis": "fault_campaign"})
            if sub == "/longrun" and method == "POST":
                self._simulated_only(); b = body() or {}
                hours = _num(b, "hours", 1, 0.01, 24); seed = int(_num(b, "seed", 1, 0, 10 ** 6))
                warm = b.get("warmup", True); inj = b.get("inject_faults", False)
                if not isinstance(warm, bool) or not isinstance(inj, bool):
                    raise ServiceError("bad_request", "warmup and inject_faults must be true/false", 400)
                with self.lock:
                    if self.run and self.run["state"] == "running":
                        raise ServiceError("conflict", "a long run is already in progress", 409)
                    rid = uuid.uuid4().hex[:8]
                    self.run = {"id": rid, "state": "running", "progress": 0.0, "hours": hours, "report_id": None, "error": None}
                out = os.path.join(self.svc.recorder.dir, "reliability_runs", rid)
                os.makedirs(out, exist_ok=True)
                threading.Thread(target=self._do_run, args=(rid, hours, seed, warm, inj, out), daemon=True, name="lumenest-longrun").start()
                return dict(self.run)
            if sub == "/longrun" and method == "GET":
                return dict(self.run) if self.run else {"state": "idle"}
            if sub == "/ambient" and method == "GET":
                from lumenest_calib import ambient
                return ambient.conformance()
        except StudyError as e:
            raise ServiceError("reliability_error", str(e).replace(self.data_root, "<data>"), 400)
        raise ServiceError("not_found", "unknown reliability endpoint %s" % sub, 404)

    def _do_run(self, rid, hours, seed, warm, inj, out):
        try:
            def prog(f):
                self.run["progress"] = round(f, 3)
            r = longrun.run_long(hours, seed, out, warmup=warm, inject_faults=inj, root=self.svc.root, progress=prog)
            q, s = r["quality"], r["stability"]
            worst = "FAIL" if q["verdict"] == "FAIL" else ("WARN" if q["verdict"] == "WARN" or s["verdict"] in ("DRIFTING", "NOISY", "INSUFFICIENT_DATA") else "PASS")
            res = {"kind": "LONGRUN", "source": "SIMULATED", "verdict": worst, "verdict_scope": "SIMULATED_ONLY", "run": {k: r[k] for k in ("hours", "seed", "ticks", "wall_s", "warmup", "inject_faults")},
                   "quality": q, "stability": s, "warnings": s.get("warnings", []),
                   "csv_columns": ["item", "value"], "csv_rows": q["csv_rows"] + s.get("csv_rows", []),
                   "claim": {"physical_units_allowed": False, "scope": "software long-run behaviour in the simulator"}}
            out_rep = self._save(res, {os.path.basename(r["session_file"]): sha256_file(r["session_file"])}, {"analysis": "longrun", "hours": hours, "seed": seed})
            self.run.update(state="done", progress=1.0, report_id=out_rep["report_id"])
        except Exception as e:
            self.run.update(state="error", error="%s: %s" % (type(e).__name__, e))
