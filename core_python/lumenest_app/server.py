"""REST API + static file server (standard library only; no third-party dependencies).

Endpoints (the same names will be served by the ESP32 firmware, see docs/API_CONTRACT.md):
  GET  /api/health            GET  /api/state             GET /api/history?since=N&limit=M
  GET  /api/alerts            POST /api/alerts/ack
  POST /api/session/start|stop|reset      GET /api/sessions      GET /api/sessions/<id>/export.csv
  GET  /api/export.csv        (current session)
  GET  /api/settings          POST /api/settings          GET /api/profiles
PC-only extras:
  GET/POST /api/sim           POST /api/sim/scenario      POST /api/sim/action      POST /api/ingest
"""
import json
import logging
import mimetypes
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from .ext import FileResponse
from .service import LumenestService, ServiceError
from .settings import SettingsError

log = logging.getLogger("lumenest.server")
MAX_BODY = 64 * 1024


def _json_default(o):
    raise TypeError("not JSON serialisable: %r" % (o,))


def dumps(obj) -> bytes:
    return json.dumps(obj, default=_json_default, allow_nan=False, separators=(",", ":")).encode()


class Handler(BaseHTTPRequestHandler):
    server_version = "LumenestDashboard/0.4"
    protocol_version = "HTTP/1.1"
    service: LumenestService = None          # set by DashboardServer
    frontend_dir: str = ""

    # ------------------------------------------------------------- plumbing
    def log_message(self, fmt, *args):       # keep the console quiet; errors are logged explicitly
        log.debug("%s %s", self.address_string(), fmt % args)

    def _send(self, code: int, body: bytes, ctype: str, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code: int, obj):
        self._send(code, dumps(obj), "application/json; charset=utf-8")

    def _error(self, code: int, err_code: str, message: str, details=None):
        self._json(code, {"error": {"code": err_code, "message": message, "details": details}})

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            raise ServiceError("too_large", "request body too large", 413)
        if n == 0:
            return {}
        try:
            data = json.loads(self.rfile.read(n).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise ServiceError("bad_json", "request body is not valid JSON", 400)
        if not isinstance(data, dict):
            raise ServiceError("bad_json", "request body must be a JSON object", 400)
        return data

    def _dispatch(self, method: str):
        url = urlparse(self.path)
        path, q = url.path, parse_qs(url.query)
        try:
            if path.startswith("/api/"):
                self._api(method, path, q)
            elif method == "GET":
                self._static(path)
            else:
                self._error(405, "method_not_allowed", "method not allowed")
        except ServiceError as e:
            self._error(e.http, e.code, e.message, e.details)
        except SettingsError as e:
            self._error(400, "invalid_settings", "; ".join(e.problems), e.problems)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:                                    # never leak internals to the client
            log.exception("unhandled error on %s %s", method, self.path)
            self._error(500, "internal_error", "internal server error (see the console log)")

    def do_GET(self): self._dispatch("GET")
    def do_POST(self): self._dispatch("POST")
    def do_HEAD(self): self._dispatch("GET")

    # ------------------------------------------------------------------ API
    def _api(self, method: str, path: str, q: dict):
        s = self.service
        def need(m):
            if method != m:
                raise ServiceError("method_not_allowed", "use %s for %s" % (m, path), 405)
        def qint(name, default, lo, hi):
            try:
                v = int(q.get(name, [default])[0])
            except ValueError:
                raise ServiceError("bad_request", "%s must be an integer" % name, 400)
            return max(lo, min(hi, v))

        if path == "/api/health": need("GET"); return self._json(200, s.health())
        if path == "/api/state": need("GET"); return self._json(200, s.state())
        if path == "/api/history":
            need("GET"); return self._json(200, s.history_since(qint("since", 0, 0, 2**31), qint("limit", 3600, 1, 7200)))
        if path == "/api/alerts": need("GET"); return self._json(200, s.alerts(qint("limit", 100, 1, 500)))
        if path == "/api/alerts/ack": need("POST"); return self._json(200, s.acknowledge())
        m = re.fullmatch(r"/api/session/(start|stop|reset)", path)
        if m:
            need("POST"); return self._json(200, getattr(s, "session_" + m.group(1))())
        if path == "/api/sessions": need("GET"); return self._json(200, {"sessions": s.sessions(), "source": s.source.name})
        m = re.fullmatch(r"/api/sessions/(\d+)/export\.csv", path)
        if m:
            need("GET"); return self._csv(s.export_path(int(m.group(1))))
        if path == "/api/export.csv": need("GET"); return self._csv(s.export_path())
        if path == "/api/settings":
            if method == "GET":
                return self._json(200, s.get_settings())
            need("POST"); return self._json(200, s.apply_settings(self._body()))
        if path == "/api/profiles": need("GET"); return self._json(200, {"profiles": s.profiles()})
        if path == "/api/sim":
            if method == "GET":
                return self._json(200, s.sim_get())
            need("POST"); return self._json(200, s.sim_set(self._body()))
        if path == "/api/sim/scenario":
            need("POST"); return self._json(200, s.sim_scenario(str(self._body().get("name", ""))))
        if path == "/api/sim/action":
            need("POST"); return self._json(200, s.sim_action(str(self._body().get("action", ""))))
        if path == "/api/ingest": need("POST"); return self._json(200, s.ingest(self._body()))
        for ext in getattr(s, "extensions", ()):                      # Phase 5+ extensions (see ext.py)
            if path == "/api" + ext.prefix or path.startswith("/api" + ext.prefix + "/"):
                if method not in ("GET", "POST"):
                    raise ServiceError("method_not_allowed", "method not allowed", 405)
                resp = ext.handle(method, path[len("/api" + ext.prefix):], q, self._body)
                if isinstance(resp, FileResponse):
                    return self._file(resp)
                if isinstance(resp, tuple):
                    return self._json(resp[0], resp[1])
                return self._json(200, resp)
        raise ServiceError("not_found", "unknown API endpoint %s" % path, 404)

    def _file(self, fr):
        with open(fr.path, "rb") as f:
            data = f.read()
        self._send(200, data, fr.ctype, {"Content-Disposition": 'attachment; filename="%s"' % fr.download_name})

    def _csv(self, filepath: str):
        with open(filepath, "rb") as f:
            data = f.read()
        self._send(200, data, "text/csv; charset=utf-8",
                   {"Content-Disposition": 'attachment; filename="%s"' % os.path.basename(filepath)})

    # --------------------------------------------------------------- static
    def _static(self, path: str):
        rel = "index.html" if path in ("/", "") else path.lstrip("/")
        full = os.path.realpath(os.path.join(self.frontend_dir, rel))
        root = os.path.realpath(self.frontend_dir)
        if not (full == root or full.startswith(root + os.sep)) or not os.path.isfile(full):
            return self._error(404, "not_found", "not found")
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        with open(full, "rb") as f:
            self._send(200, f.read(), ctype)


class DashboardServer:
    def __init__(self, service: LumenestService, host: str = "127.0.0.1", port: int = 8765, frontend_dir: str = None):
        frontend_dir = frontend_dir or os.path.join(service.root, "dashboard", "frontend")
        handler = type("BoundHandler", (Handler,), {"service": service, "frontend_dir": frontend_dir})
        self.httpd = ThreadingHTTPServer((host, port), handler)
        self.httpd.daemon_threads = True
        self.service, self.host = service, host
        self.port = self.httpd.server_address[1]
        self._thread = None

    @property
    def url(self) -> str:
        return "http://%s:%d/" % (self.host, self.port)

    def start(self) -> None:
        self._thread = threading.Thread(target=self.httpd.serve_forever, name="lumenest-http", daemon=True)
        self._thread.start()

    def serve_forever(self) -> None:
        self.httpd.serve_forever()

    def shutdown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
