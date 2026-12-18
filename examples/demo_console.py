"""Console demo of the Phase-3 core. ALL DATA HERE IS SIMULATED (mock sensors) - nothing is measured.

Run from the project root:   python examples/demo_console.py
Shows the OLED simulator, alert state and buzzer for a short scripted story:
normal -> head tilted -> saturated -> light sensor unplugged -> back to normal -> sustained low light.
"""
import math, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "core_python"))
from lumenest.types import AlertState
from lumenest.calibration import ProfileStore, default_relative_profile
from lumenest.engine import LumenestEngine, EngineConfig
from lumenest.alerts import AlertConfig
from lumenest.sensors import MockLightSensor, MockImuSensor, MockTempSensor, MockBuzzer, SensorHub, MonitorConfig
from lumenest.display import OledSimulator, BuzzerController


def story(t_s):
    """returns (light fields, imu fields) for second t_s of the scripted story"""
    light = dict(clear=1000, red=300, green=400, blue=500)
    imu = dict(az=1.0)
    if 10 <= t_s < 20:
        a = math.radians(30); imu = dict(ay=math.sin(a), az=math.cos(a))
    if 30 <= t_s < 34:
        light = dict(clear=40000, red=300, green=400, blue=39000)
    if t_s >= 50:
        light = dict(clear=120, red=30, green=40, blue=50)           # dim: below the threshold
    return light, imu


def main():
    store = ProfileStore(); store.add(default_relative_profile())
    eng = LumenestEngine(store, EngineConfig(alert=AlertConfig(low_threshold=2.0, low_duration_ms=20000, init_ms=3000)))
    light = MockLightSensor(lambda t: story(t // 1000)[0], fail_from_ms=40000, fail_until_ms=46000)
    imu = MockImuSensor(lambda t: story(t // 1000)[1]); temp = MockTempSensor(lambda t: {"temp_c": 26.0})
    mc = MonitorConfig(interval_ms=1000, fault_after_failures=3)
    hub = SensorHub(light, imu, temp, mc, mc, MonitorConfig(interval_ms=1000))
    oled, buzzer = OledSimulator(), MockBuzzer(); bc = BuzzerController(buzzer)
    eng.start_session(0)
    last = None
    for s in range(0, 80):
        t = s * 1000
        h = hub.poll(t)
        L = h.light; L.status = h.light_status
        I = h.imu; I.status = h.imu_status
        T = h.temp; T.status = h.temp_status
        o = eng.process(t, L, I, T)
        bc.update(t, o.pattern, o.alarm_active)
        if o.alert_state != last or s % 20 == 0:
            oled.show(eng.display_lines(o))
            print("t=%2ds  state=%-15s buzzer=%-3s  dose=%.2f a.u.*s" % (s, AlertState(o.alert_state).name, "ON" if buzzer.on else "off", o.dose))
            print(oled.render_ascii()); print()
        last = o.alert_state
    print("Events:", [(e.t_ms // 1000, AlertState(e.to_state).name) for e in eng.alerts.events])


if __name__ == "__main__":
    main()
