"""REST endpoints for the calibration workflow (prefix /api/calibration)."""
import os
import re
from dataclasses import asdict

from lumenest_analysis import report
from lumenest_analysis.studyio import StudyError, load_study, sha256_file
from lumenest_calib import ambient
from lumenest_calib.history import HistoryError
from lumenest_calib.workflow import CalibrationManager, CalibError
from .ext import Extension
from .service import ServiceError

FILE_RE = re.compile(r"^[A-Za-z0-9_.-]+\.csv$")


class CalibrationExtension(Extension):
    prefix = "/calibration"

    def __init__(self, service):
        self.svc = service
        self.mgr = CalibrationManager(service)
        service.calibration = self.mgr

    def handle(self, method, sub, q, body):
        m = self.mgr
        try:
            if sub == "/profiles" and method == "GET":
                return {"source": self.svc.source.name, "active": self.svc.settings.profile_id, "versions": m.profile_versions()}
            r = re.fullmatch(r"/profiles/([A-Za-z0-9_.-]+)/([0-9]+\.[0-9]+\.[0-9]+)", sub)
            if r and method == "GET":
                from lumenest.calibration import export_profile_json
                p = m.get_profile(r.group(1), r.group(2)); return {"profile_json": export_profile_json(p), "hash": p.content_hash}
            if sub == "/profiles/import" and method == "POST":
                return m.import_profile((body() or {}).get("profile_json"))
            if sub == "/profiles/compare" and method == "POST":
                b = body() or {}
                try:
                    return m.compare((b["a"]["id"], b["a"]["version"]), (b["b"]["id"], b["b"]["version"]))
                except (KeyError, TypeError):
                    raise CalibError("body needs a:{id,version} and b:{id,version}")
            if sub == "/history" and method == "GET":
                h = m.history
                return {"source": self.svc.source.name, "entries": h.read()[-200:], "verify": h.verify()}
            if sub == "/capture-config" and method == "GET":
                return asdict(m.cfg)
            if sub == "/sessions" and method == "GET":
                return {"source": self.svc.source.name, "sessions": m.list(), "capture": m.capture_status()}
            if sub == "/sessions" and method == "POST":
                return m.new_session(body() or {})
            s = re.fullmatch(r"/sessions/([A-Za-z0-9_]+)(?:/([a-z]+))?", sub)
            if s:
                sid, act = s.group(1), s.group(2)
                if act is None and method == "GET":
                    return m.view(m._get(sid))
                if method == "POST":
                    b = body() or {}
                    if act == "capture":
                        return m.start_capture(sid, b.get("level_id"), b.get("reference"), b.get("n_samples", 30))
                    if act == "abort":
                        m.abort_capture(); return m.view(m._get(sid))
                    if act == "discard": return m.discard_level(sid, b.get("level_id"))
                    if act == "finalize": return m.finalize(sid, b)
                    if act == "accept": return m.accept(sid, b.get("note", ""))
                    if act == "reject": return m.reject(sid, b.get("note", ""))
            if sub == "/ambient/conformance" and method == "GET":
                return ambient.conformance()
            if sub == "/ambient/evaluate" and method == "POST":
                name = (body() or {}).get("dataset")
                if not isinstance(name, str) or not FILE_RE.match(name):
                    raise CalibError("invalid file name")
                p = os.path.join(self.svc.recorder.dir, "studies", name)
                if not os.path.isfile(p):
                    raise CalibError("study file not found for %s data" % self.svc.source.name, "not_found", 404)
                rows, _ = load_study(p, self.svc.source, ("clear", "ambient_clear", "contaminated"))
                res = ambient.evaluate_labelled(rows, self.svc.source.name)
                data_root = os.path.dirname(self.svc.recorder.dir)
                res["csv_columns"] = ["item", "value"]
                res["csv_rows"] = [{"item": k, "value": v} for k, v in res["confusion"].items()]
                rep = report.envelope("CAL", self.svc.source, res, {name: sha256_file(p)}, {})
                report.save_report(rep, data_root)
                return {"report_id": rep["report_id"], "report": rep}
        except CalibError as e:
            raise ServiceError(e.code, str(e), e.http)
        except (StudyError, HistoryError, ValueError) as e:
            raise ServiceError("calibration_error", str(e).replace(self.svc.recorder.dir, "<data>"), 400)
        raise ServiceError("not_found", "unknown calibration endpoint %s" % sub, 404)
