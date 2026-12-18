"""REST endpoints /api/system/info and /api/system/selfcheck: versions, configuration locations and a runtime self-check that a
user (or a support person) can run on any installation."""
import hashlib
import json
import os
import platform
import sys
import tempfile

from lumenest_analysis import ANALYSIS_VERSION
from lumenest_calib import CALIB_VERSION
from lumenest_hw import HW_VERSION
from lumenest.datasets import DatasetWriter, read_dataset, DatasetSourceError
from lumenest.types import DataSource
from . import APP_VERSION, API_VERSION
from .ext import Extension
from .service import ServiceError


def _chk(name, ok, detail, warn=False):
    return {"name": name, "status": "PASS" if ok else ("WARN" if warn else "FAIL"), "detail": detail}


class SystemExtension(Extension):
    prefix = "/system"

    def __init__(self, service):
        self.svc = service

    def info(self):
        s = self.svc
        try:
            import serial
            pyserial = getattr(serial, "__version__", "installed")
        except ImportError:
            pyserial = None
        return {"app_version": APP_VERSION, "api_version": API_VERSION, "components": {"analysis": ANALYSIS_VERSION, "hardware": HW_VERSION, "calibration": CALIB_VERSION},
                "python": platform.python_version(), "platform": platform.system(), "mode": s.mode_name, "source": s.source.name,
                "data_folder": "data/%s" % s.source.name.lower(), "settings_file": os.path.basename(getattr(s.settings_store, "path", "") or "") or None,
                "pyserial": pyserial, "extensions": [e.prefix for e in s.extensions], "bridge": bool(s.bridge),
                "profiles": s.store.ids(), "active_profile": s.settings.profile_id}

    def selfcheck(self):
        s = self.svc; checks = []
        d = s.recorder.dir
        try:
            os.makedirs(d, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=d, prefix=".selfcheck", delete=True) as f:
                f.write(b"x")
            checks.append(_chk("data folder writable", True, "data/%s" % s.source.name.lower()))
        except OSError as e:
            checks.append(_chk("data folder writable", False, str(e)))
        checks.append(_chk("calibration profiles loaded", len(s.store.ids()) >= 1, "%d profile(s): %s" % (len(s.store.ids()), ", ".join(s.store.ids()))))
        checks.append(_chk("startup warnings", not s.warnings, "none" if not s.warnings else "; ".join(s.warnings[:3]), warn=True))
        checks.append(_chk("extensions loaded", len(s.extensions) >= 5, ", ".join(e.prefix for e in s.extensions)))
        # live source-isolation self-test: a SIMULATED file must be refused when REAL is expected (and vice versa)
        try:
            with tempfile.TemporaryDirectory() as t:
                sim = os.path.join(t, "simulated"); os.makedirs(sim)
                p = os.path.join(sim, "sim_selfcheck.csv")
                with DatasetWriter(p, DataSource.SIMULATED, ["source", "x"]) as w:
                    w.write({"source": "SIMULATED", "x": 1})
                refused = False
                try:
                    read_dataset(p, DataSource.REAL)
                except DatasetSourceError:
                    refused = True
                accepted = len(read_dataset(p, DataSource.SIMULATED)) == 1
            checks.append(_chk("SIMULATED/REAL isolation", refused and accepted, "a SIMULATED file is refused as REAL data and accepted as SIMULATED"))
        except Exception as e:
            checks.append(_chk("SIMULATED/REAL isolation", False, "%s: %s" % (type(e).__name__, e)))
        # frozen Phase-3 core integrity (only when the manifest ships with the installation)
        root = s.root; man = os.path.join(root, "tests", "regression", "baseline_manifest.json")
        if os.path.exists(man):
            try:
                files = json.load(open(man))["phase3_files"]; bad = []
                for rel, digest in files.items():
                    fp = os.path.join(root, rel)
                    if not os.path.isfile(fp) or hashlib.sha256(open(fp, "rb").read()).hexdigest() != digest:
                        bad.append(rel)
                checks.append(_chk("Phase-3 core unchanged", not bad, "%d files verified" % len(files) if not bad else "modified: " + ", ".join(bad[:3])))
            except (OSError, ValueError, KeyError) as e:
                checks.append(_chk("Phase-3 core unchanged", False, "manifest unreadable: %s" % e, warn=True))
        else:
            checks.append(_chk("Phase-3 core unchanged", False, "manifest not installed; check skipped", warn=True))
        if s.bridge:
            st = s.bridge.status()
            checks.append(_chk("hardware link", st["state"] == "STREAMING", "%s (%s)" % (st["state"], st["last_error"] or "no error"), warn=True))
        checks.append(_chk("simulator banner consistent", bool(s.state()["simulated"]) == (s.source == DataSource.SIMULATED), "source=%s simulated flag=%s" % (s.source.name, s.state()["simulated"])))
        status = "FAIL" if any(c["status"] == "FAIL" for c in checks) else ("WARN" if any(c["status"] == "WARN" for c in checks) else "PASS")
        return {"status": status, "checks": checks, "app_version": APP_VERSION}

    def handle(self, method, sub, q, body):
        if method == "GET" and sub == "/info":
            return self.info()
        if method == "GET" and sub == "/selfcheck":
            return self.selfcheck()
        raise ServiceError("not_found", "unknown system endpoint %s" % sub, 404)
