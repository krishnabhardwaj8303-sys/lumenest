"""Phase-4 API backward compatibility: every field present in the Phase-4 baseline responses must still be present
(new fields may be added; none may disappear)."""
import json, os
from conftest import ROOT

SNAP = json.load(open(os.path.join(ROOT, "tests", "regression", "phase4_api_snapshot.json")))


def shape(o, pre=""):
    out = []
    if isinstance(o, dict):
        for k, v in o.items():
            out.append(pre + k); out += shape(v, pre + k + ".")
    return out


def test_phase4_response_fields_still_present(web):
    s, c, _ = web; s.step(5)
    got = {"state": c.get("/api/state")[1], "health": c.get("/api/health")[1], "alerts": c.get("/api/alerts")[1],
           "settings": c.get("/api/settings")[1], "profiles0": c.get("/api/profiles")[1]["profiles"][0],
           "history": c.get("/api/history")[1], "history_point": c.get("/api/history")[1]["points"][0], "sim": c.get("/api/sim")[1]}
    for k, expected in SNAP.items():
        missing = sorted(set(expected) - set(shape(got[k])))
        assert not missing, "%s lost fields: %s" % (k, missing)
