"""REST endpoints for the hardware bridge (prefix /api/hardware). Only present for --sensors device; on the built-in
simulator backend /api/hardware/status says so and every action returns 409."""
from lumenest_hw.config import HardwareConfigError, validate
from lumenest_hw.transport import list_serial_ports
from .ext import Extension
from .service import ServiceError


class HardwareExtension(Extension):
    prefix = "/hardware"

    def __init__(self, service):
        self.svc = service

    def _bridge(self):
        b = self.svc.bridge
        if b is None:
            raise ServiceError("no_bridge", "This backend does not use a hardware bridge (start with --sensors device).", 409)
        return b

    def handle(self, method, sub, q, body):
        try:
            if sub == "/status" and method == "GET":
                b = self.svc.bridge
                if b is None:
                    return {"bridge": False, "mode": self.svc.mode_name, "data_source": self.svc.source.name,
                            "message": "Hardware bridge not active. Start with: python run_dashboard.py --sensors device --device <serial:COM5|tcp:HOST:PORT|http://HOST|emulator>"}
                s = b.status(); s["bridge"] = True; return s
            if sub == "/ports" and method == "GET":
                return {"ports": list_serial_ports()}
            if sub == "/config" and method == "GET":
                return dict(vars(self._bridge().store.cfg))
            if sub == "/config" and method == "POST":
                b = self._bridge(); new = b.store.update(body() or {})
                return dict(vars(new), saved=True, note="applies at the next (re)connect")
            if sub == "/connect" and method == "POST":
                self._bridge().connect(); return {"ok": True}
            if sub == "/disconnect" and method == "POST":
                self._bridge().disconnect(); return {"ok": True}
            if sub == "/emulator/fault" and method == "POST":
                b = self._bridge(); d = body() or {}
                b.emulator_fault(str(d.get("fault", "")), d.get("value", 0)); return {"ok": True}
            if sub == "/emulator/controls" and method == "POST":
                return self._bridge().emulator_controls(body() or {})
        except HardwareConfigError as e:
            raise ServiceError("bad_request", str(e), 400)
        raise ServiceError("not_found", "unknown hardware endpoint %s" % sub, 404)
