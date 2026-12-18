"""Shared helpers for the Phase 5+ test suites (HTTP client, service factory)."""
import http.client, json, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "core_python"))
from lumenest.types import DataSource
from lumenest_app.service import LumenestService


def make_service(tmp_path, source=DataSource.SIMULATED, sensors="internal", seed=1, name="a", **kw):
    d = tmp_path / name
    return LumenestService(ROOT, source, sensors, data_root=str(d / "data"), settings_path=str(d / "settings.json"), seed=seed, **kw)


class Client:
    def __init__(self, port): self.port = port

    def call(self, method, path, body=None, raw=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        h = dict(headers or {}); data = raw
        if body is not None:
            data = json.dumps(body).encode(); h["Content-Type"] = "application/json"
        c.request(method, path, body=data, headers=h)
        r = c.getresponse(); payload = r.read(); c.close()
        ctype = r.getheader("Content-Type", "")
        return r.status, (json.loads(payload) if "json" in ctype and payload else payload), r

    def get(self, p): return self.call("GET", p)
    def post(self, p, b=None): return self.call("POST", p, b if b is not None else {})
