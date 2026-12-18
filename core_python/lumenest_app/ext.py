"""Extension mechanism for the REST server (Phase 5+). An extension owns one URL prefix below /api/ and returns
JSON-able objects, (status, object) tuples or FileResponse. Core Phase-4 endpoints are never routed through here."""
import os
from typing import Optional


class FileResponse:
    def __init__(self, path: str, ctype: str = "application/octet-stream", download_name: Optional[str] = None):
        self.path, self.ctype = path, ctype
        self.download_name = download_name or os.path.basename(path)


CTYPES = {"json": "application/json; charset=utf-8", "csv": "text/csv; charset=utf-8", "md": "text/markdown; charset=utf-8"}


class Extension:
    prefix = ""                       # e.g. "/analysis"  (served below /api)

    def handle(self, method: str, sub: str, query: dict, body):          # body: callable returning the JSON object
        raise NotImplementedError


def build_extensions(service) -> list:
    from .analysis_api import AnalysisExtension
    from .system_api import SystemExtension
    exts = [AnalysisExtension(service), SystemExtension(service)]
    try:                                                                 # later phases register themselves if present
        from .calibration_api import CalibrationExtension
        exts.append(CalibrationExtension(service))
    except ImportError:
        pass
    try:
        from .reliability_api import ReliabilityExtension
        exts.append(ReliabilityExtension(service))
    except ImportError:
        pass
    try:
        from .hardware_api import HardwareExtension
        exts.append(HardwareExtension(service))
    except ImportError:
        pass
    return exts
