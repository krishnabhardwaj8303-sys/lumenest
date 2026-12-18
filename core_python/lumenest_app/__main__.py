"""Command line entry:  python -m lumenest_app   (or  python run_dashboard.py)"""
import argparse
import logging
import os
import sys
import webbrowser

from lumenest.types import DataSource
from .service import LumenestService, ServiceError
from .server import DashboardServer

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="lumenest", description="Lumenest dashboard + PC simulator (bench study, not a medical device)")
    ap.add_argument("--host", default="127.0.0.1", help="bind address (default 127.0.0.1 = this computer only)")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--sensors", choices=("internal", "external", "device"), default="internal",
                    help="internal = built-in simulator (default); external = readings arrive via POST /api/ingest; "
                         "device = a LUMENEST/1 device through the hardware bridge (see --device)")
    ap.add_argument("--source", choices=("simulated", "real"), default="simulated",
                    help="data source of this backend; 'real' needs --sensors external")
    ap.add_argument("--seed", type=int, default=None, help="random seed for reproducible simulator noise")
    ap.add_argument("--data-dir", default=os.path.join(ROOT, "data"))
    ap.add_argument("--settings", default=os.path.join(ROOT, "config", "app_settings.json"))
    ap.add_argument("--device", default=None, help="with --sensors device: serial:COM5[@baud] | tcp:HOST:PORT | http://HOST | emulator "
                                                   "(emulator needs --source simulated)")
    ap.add_argument("--hardware-config", default=None, help="path of hardware.json (default config/hardware.json)")
    ap.add_argument("--selfcheck", action="store_true", help="run the installation self-check, print the result and exit (0 = PASS/WARN, 1 = FAIL)")
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        svc = LumenestService(ROOT, DataSource.SIMULATED if a.source == "simulated" else DataSource.REAL, a.sensors,
                              data_root=a.data_dir, settings_path=a.settings, seed=a.seed,
                              device=a.device, hardware_config_path=a.hardware_config)
        srv = DashboardServer(svc, a.host, a.port)
    except OSError as e:
        print("ERROR: cannot start the web server on %s:%d (%s). Is another copy already running? Try --port 8766." % (a.host, a.port, e), file=sys.stderr)
        return 2
    except (ServiceError, ValueError) as e:
        print("ERROR:", getattr(e, "message", str(e)), file=sys.stderr); return 2
    if a.selfcheck:
        r = [e for e in svc.extensions if e.prefix == "/system"][0].selfcheck()
        for c in r["checks"]:
            print("%-5s %-28s %s" % (c["status"], c["name"], c["detail"]))
        print("SELF-CHECK:", r["status"])
        return 1 if r["status"] == "FAIL" else 0
    for w in svc.warnings:
        print("WARNING:", w)
    svc.start()
    print("\nLumenest dashboard (%s data, %s) running at  %s\nPress Ctrl+C to stop.\n" % (svc.source.name, svc.sensor_mode, srv.url))
    if not a.no_browser:
        try: webbrowser.open(srv.url)
        except Exception: pass
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping ...")
    finally:
        srv.shutdown(); svc.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
