import http.client, json, os, shutil, sys, threading
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "core_python"))
sys.path.insert(0, os.path.join(ROOT, "examples"))

from lumenest.types import DataSource
from lumenest_app.service import LumenestService
from lumenest_app.server import DashboardServer


def make_service(tmp_path, source=DataSource.SIMULATED, sensors="internal", seed=1, name="a"):
    d = tmp_path / name
    return LumenestService(ROOT, source, sensors, data_root=str(d / "data"), settings_path=str(d / "settings.json"), seed=seed)


class Client:
    def __init__(self, port): self.port = port

    def call(self, method, path, body=None, raw=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = dict(headers or {})
        data = raw
        if body is not None:
            data = json.dumps(body).encode(); h["Content-Type"] = "application/json"
        c.request(method, path, body=data, headers=h)
        r = c.getresponse(); payload = r.read(); c.close()
        ctype = r.getheader("Content-Type", "")
        parsed = json.loads(payload) if "json" in ctype and payload else payload
        return r.status, parsed, r

    def get(self, p): return self.call("GET", p)
    def post(self, p, b=None): return self.call("POST", p, b if b is not None else {})


@pytest.fixture
def svc(tmp_path):
    s = make_service(tmp_path)
    yield s
    s.stop()


@pytest.fixture
def web(tmp_path):
    s = make_service(tmp_path)
    srv = DashboardServer(s, port=0); srv.start()
    yield s, Client(srv.port), srv
    srv.shutdown(); s.stop()


def run_until(svc, predicate, max_ticks=200):
    for _ in range(max_ticks):
        svc.step(1)
        if predicate(svc.state()):
            return True
    return False
