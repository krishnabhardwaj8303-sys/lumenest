"""docs/API_REFERENCE.md must match the running server and the source code."""
import os, re, pytest
from helpers import make_service, Client, ROOT
from lumenest.types import DataSource
from lumenest_app.server import DashboardServer

DOC = open(os.path.join(ROOT, "docs", "API_REFERENCE.md")).read()
ROWS = re.findall(r"^\| (GET|POST) \| `(/api/[^`]+)` \|", DOC, re.M)
SUBS = {"<id>": "1", "<sid>": "cal_20260101_000000_abcd", "<rid>": "sim_e1_20260101_000000_abcdef01", "<pid>": "x", "<ver>": "1.0.0"}

def concrete(p):
    for k, v in SUBS.items(): p = p.replace(k, v)
    return p

@pytest.fixture(scope="module")
def live(tmp_path_factory):
    d = tmp_path_factory.mktemp("docs")
    s = make_service(d, DataSource.SIMULATED, "device", device="emulator", hardware_config_path=str(d / "hw.json"))
    srv = DashboardServer(s, port=0); srv.start(); s.start()
    yield Client(srv.port)
    srv.shutdown(); s.stop()

def test_the_reference_lists_a_substantial_number_of_endpoints():
    assert len(ROWS) >= 60

@pytest.mark.parametrize("method,path", ROWS)
def test_every_documented_endpoint_exists_with_the_documented_method(live, method, path):
    st, body, r = live.call(method, concrete(path), {} if method == "POST" else None)
    assert st != 405, "method not allowed"
    if st == 404 and isinstance(body, dict):
        assert "unknown" not in body["error"]["message"].lower(), "endpoint does not exist: %s" % body["error"]["message"]
    assert st < 500, "server error %s %s" % (st, path)

def test_every_route_in_the_code_is_documented():
    src = open(os.path.join(ROOT, "core_python", "lumenest_app", "server.py")).read()
    missing = [p for p in re.findall(r'path == "(/api/[^"]+)"', src) if p not in DOC]
    for fname, prefix in (("analysis_api.py", "/api/analysis"), ("calibration_api.py", "/api/calibration"), ("reliability_api.py", "/api/reliability"),
                          ("hardware_api.py", "/api/hardware"), ("system_api.py", "/api/system")):
        code = open(os.path.join(ROOT, "core_python", "lumenest_app", fname)).read()
        for sub in re.findall(r'sub == "(/[^"]+)"', code):
            if prefix + sub not in DOC: missing.append(prefix + sub)
    assert not missing, "undocumented endpoints: %s" % missing

def test_error_shape_claim_holds(live):
    st, body, _ = live.get("/api/nothing"); assert st == 404 and set(body["error"]) >= {"code", "message"}
