"""External simulator client: runs the SAME virtual rig as the built-in simulator but as a separate process that
POSTs readings to a backend started with  `python run_dashboard.py --sensors external`.

    python examples/sim_client.py --url http://127.0.0.1:8765 --seconds 60

It tags every reading SIMULATED; a backend that expects REAL data refuses them (HTTP 409).
"""
import argparse, json, os, sys, time, urllib.request, urllib.error
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "core_python"))
from lumenest_app.simulator import VirtualRig


def post(url, payload):
    req = urllib.request.Request(url.rstrip("/") + "/api/ingest", data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def payload_from_rig(rig: VirtualRig, now_ms: int, source: str = "SIMULATED") -> dict:
    rig.advance(now_ms)
    L, I, T = rig.light_reading(now_ms, 1, 219), rig.imu_reading(now_ms), rig.temp_reading(now_ms)
    names = {0: "OK", 1: "NOT_RESPONDING", 2: "BUS_ERROR", 3: "TIMEOUT"}
    out = {"source": source}
    if L.status == 0:
        out["light"] = {"clear": L.clear, "red": L.red, "green": L.green, "blue": L.blue, "ambient_clear": L.ambient_clear}
    if I.status == 0:
        out["imu"] = {"ax": I.ax, "ay": I.ay, "az": I.az}
    if T.status == 0:
        out["temp"] = {"temp_c": T.temp_c}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8765"); ap.add_argument("--seconds", type=int, default=60)
    ap.add_argument("--interval", type=float, default=1.0); ap.add_argument("--source", default="SIMULATED")
    a = ap.parse_args(argv)
    rig = VirtualRig(seed=1)
    for i in range(a.seconds):
        status, body = post(a.url, payload_from_rig(rig, i * 1000, a.source))
        if status != 200:
            print("backend refused:", status, body["error"]["message"]); return 1
        time.sleep(a.interval)
    return 0


if __name__ == "__main__":
    sys.exit(main())
