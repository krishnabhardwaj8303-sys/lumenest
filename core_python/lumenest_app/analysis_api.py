"""REST endpoints for the E1/E2/E3 pipelines (prefix /api/analysis). Only data of THIS backend's source is reachable:
a SIMULATED backend reads <data>/simulated/studies, a REAL backend <data>/real/studies. Nothing here can create REAL data."""
import os
import re

from lumenest.types import DataSource
from lumenest_analysis import e1, e2, e3, report, synth
from lumenest_analysis.studyio import StudyError, load_study, sha256_file
from .ext import Extension, FileResponse, CTYPES
from .service import ServiceError

FILE_RE = re.compile(r"^[A-Za-z0-9_.-]+\.csv$")
KINDS = {"e1": "e1", "e2": "e2", "e3": "e3"}


def _f(params, key, default, lo, hi):
    v = params.get(key, default)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        raise ServiceError("bad_request", "%s must be a number" % key, 400)
    if not (lo <= v <= hi):
        raise ServiceError("bad_request", "%s must be between %s and %s" % (key, lo, hi), 400)
    return v


class AnalysisExtension(Extension):
    prefix = "/analysis"

    def __init__(self, service):
        self.svc = service
        self.src_dir = service.recorder.dir
        self.data_root = os.path.dirname(self.src_dir)
        self.studies = os.path.join(self.src_dir, "studies")
        self.source = service.source

    # ----------------------------------------------------------------- helpers
    def _study_path(self, name):
        if not isinstance(name, str) or not FILE_RE.match(name):
            raise ServiceError("bad_request", "invalid file name", 400)
        p = os.path.join(self.studies, name)
        if not os.path.isfile(p):
            raise ServiceError("not_found", "study file %s not found for %s data" % (name, self.source.name), 404)
        return p

    def _kind_of(self, f):
        m = re.match(r"^(?:sim|real)_(e1|e2|e3_device|e3_reference)_", f)
        return m.group(1) if m else None

    def _list(self):
        out = []
        if os.path.isdir(self.studies):
            for f in sorted(os.listdir(self.studies)):
                k = self._kind_of(f)
                if f.endswith(".csv") and k:
                    p = os.path.join(self.studies, f)
                    out.append({"file": f, "kind": k, "bytes": os.path.getsize(p),
                                "has_meta": os.path.exists(p[:-4] + ".meta.json"),
                                "committed": os.path.exists(e3.commit_path(p)) if k == "e3_device" else None})
        return out

    def _save(self, kind, result, inputs, params):
        rep = report.envelope(kind, self.source, result, inputs, params)
        paths = report.save_report(rep, self.data_root)
        return rep, paths

    # ---------------------------------------------------------------- dispatch
    def handle(self, method, sub, q, body):
        try:
            if sub == "/datasets" and method == "GET":
                return {"source": self.source.name, "studies": self._list(), "folder": "%s/studies" % self.source.name.lower()}
            if sub == "/demo" and method == "POST":
                if self.source != DataSource.SIMULATED:
                    raise ServiceError("source_mismatch", "Demo studies are SIMULATED; this backend only handles REAL data.", 409)
                seed = int(_f(body() or {}, "seed", 1, 0, 10 ** 6))
                files = synth.make_demo_studies(self.studies, seed)
                return {"source": "SIMULATED", "created": [os.path.basename(v) for v in files.values()]}
            if sub == "/run" and method == "POST":
                return self._run(body() or {})
            if sub == "/commit" and method == "POST":
                b = body() or {}
                p = self._study_path(b.get("dataset"))
                if self._kind_of(os.path.basename(p)) != "e3_device":
                    raise ServiceError("bad_request", "only an E3 device file can be committed", 400)
                return e3.commit_device_results(p, self.source)
            if sub == "/reports" and method == "GET":
                return {"source": self.source.name, "reports": report.list_reports(self.data_root, self.source)}
            m = re.fullmatch(r"/reports/([\w]+)(?:/export\.(json|csv|md))?", sub)
            if m and method == "GET":
                if m.group(2):
                    return FileResponse(report.report_path(self.data_root, m.group(1), self.source, m.group(2)), CTYPES[m.group(2)])
                return report.load_report(self.data_root, m.group(1), self.source)
        except StudyError as e:
            msg = str(e).replace(self.data_root, "<data>")           # do not expose absolute server paths
            raise ServiceError("analysis_error", msg, 404 if "not found" in msg else 400)
        raise ServiceError("not_found", "unknown analysis endpoint %s" % sub, 404)

    def _run(self, b):
        kind = b.get("kind")
        if kind not in KINDS:
            raise ServiceError("bad_request", "kind must be e1, e2 or e3", 400)
        params = b.get("params") or {}
        if not isinstance(params, dict):
            raise ServiceError("bad_request", "params must be an object", 400)
        dp = self._study_path(b.get("dataset"))
        want = {"e1": "e1", "e2": "e2", "e3": "e3_device"}[kind]
        if self._kind_of(os.path.basename(dp)) != want:
            raise ServiceError("bad_request", "file %s is not an %s study file" % (b.get("dataset"), want), 400)
        inputs = {os.path.basename(dp): sha256_file(dp)}
        if kind == "e1":
            cfg = e1.E1Config(degree=int(_f(params, "degree", 1, 1, 3)), heldout_fraction=_f(params, "heldout_fraction", 0.3, 0.1, 0.5),
                              seed=int(_f(params, "seed", 1, 0, 10 ** 6)), min_levels=int(_f(params, "min_levels", 6, 4, 100)))
            rows, meta = load_study(dp, self.source, e1.REQUIRED)
            result = e1.run_e1(rows, meta, self.source, cfg)
            used = dict(vars(cfg))
        elif kind == "e2":
            cfg = e2.E2Config(k_rep=_f(params, "k_rep", 1.0, 0.0, 10.0))
            rows, meta = load_study(dp, self.source, e2.REQUIRED)
            result = e2.run_e2(rows, meta, self.source, cfg)
            used = dict(vars(cfg))
        else:
            rp = self._study_path(b.get("reference"))
            if self._kind_of(os.path.basename(rp)) != "e3_reference":
                raise ServiceError("bad_request", "'reference' must be an E3 reference file", 400)
            cfg = e3.E3Config(threshold=_f(params, "threshold", 0, 0, 1e9), guard_pct=_f(params, "guard_pct", 10.0, 0, 50),
                              min_levels=int(_f(params, "min_levels", 20, 2, 1000)),
                              agreement_target_pct=_f(params, "agreement_target_pct", 95.0, 50, 100))
            inputs[os.path.basename(rp)] = sha256_file(rp)
            result = e3.run_e3(dp, rp, self.source, cfg)
            used = dict(vars(cfg))
        rep, paths = self._save(kind.upper(), result, inputs, used)
        return {"report_id": rep["report_id"], "report": rep, "files": {k: os.path.basename(v) for k, v in paths.items()}}
