import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "core_python"))
import pytest
from helpers import make_service, Client, ROOT
from lumenest_app.server import DashboardServer
from lumenest.types import DataSource


@pytest.fixture
def web(tmp_path):
    s = make_service(tmp_path); srv = DashboardServer(s, port=0); srv.start()
    yield s, Client(srv.port), srv
    srv.shutdown(); s.stop()


@pytest.fixture
def realweb(tmp_path):
    s = make_service(tmp_path, DataSource.REAL, "external"); srv = DashboardServer(s, port=0); srv.start()
    yield s, Client(srv.port), srv
    srv.shutdown(); s.stop()
