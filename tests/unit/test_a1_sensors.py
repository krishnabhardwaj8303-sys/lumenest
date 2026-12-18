"""A1 - sensor abstraction layer tests (no hardware needed)."""
import pytest
from lumenest.types import (SensorStatus, ChannelState, DataSource, elapsed_ms)
from lumenest.sensors import (MockLightSensor, MockImuSensor, MockTempSensor, MockBuzzer, MockDisplay,
                              ChannelMonitor, MonitorConfig, SensorHub, effective_status,
                              LightSensor, ImuSensor, TempSensor)


def test_mocks_implement_interfaces_and_are_tagged_simulated():
    assert isinstance(MockLightSensor(), LightSensor)
    assert isinstance(MockImuSensor(), ImuSensor)
    assert isinstance(MockTempSensor(), TempSensor)
    r = MockLightSensor().read(0)
    assert r.source == DataSource.SIMULATED
    assert MockImuSensor().read(0).source == DataSource.SIMULATED
    assert MockTempSensor().read(0).source == DataSource.SIMULATED


def test_scripted_values_pass_through():
    s = MockLightSensor(lambda t: {"clear": 1000 + t, "blue": 400})
    r = s.read(5)
    assert (r.clear, r.blue, r.t_ms) == (1005, 400, 5)


def test_list_script_is_consumed_in_order_then_holds_last():
    s = MockTempSensor([{"temp_c": 20.0}, {"temp_c": 21.0}])
    assert [s.read(i).temp_c for i in range(4)] == [20.0, 21.0, 21.0, 21.0]


def test_fault_injection_window():
    s = MockLightSensor(lambda t: {"clear": 100}, fail_from_ms=1000, fail_until_ms=2000)
    assert s.read(999).status == SensorStatus.OK
    assert s.read(1000).status == SensorStatus.NOT_RESPONDING
    assert s.read(1999).status == SensorStatus.NOT_RESPONDING
    assert s.read(2000).status == SensorStatus.OK


def test_fault_status_is_selectable():
    s = MockImuSensor(None, fail_from_ms=0, fail_status=SensorStatus.BUS_ERROR)
    assert s.read(10).status == SensorStatus.BUS_ERROR


def test_configure_can_be_rejected():
    s = MockLightSensor()
    assert s.configure(4, 200) is True
    assert (s.gain_x, s.atime) == (4, 200)
    s.accept_config = False
    assert s.configure(16, 100) is False
    assert (s.gain_x, s.atime) == (4, 200)


# --------------------------------------------------------------- ChannelMonitor
def test_monitor_unknown_until_first_update():
    m = ChannelMonitor()
    assert m.state(0) == ChannelState.UNKNOWN


def test_monitor_ok_degraded_disconnected_and_recovery():
    m = ChannelMonitor(MonitorConfig(interval_ms=1000, fault_after_failures=3))
    m.update(0, True);   assert m.state(0) == ChannelState.OK
    m.update(1000, False); assert m.state(1000) == ChannelState.DEGRADED
    m.update(2000, False); assert m.state(2000) == ChannelState.DEGRADED
    m.update(3000, False); assert m.state(3000) == ChannelState.DISCONNECTED
    m.update(4000, True);  assert m.state(4000) == ChannelState.OK   # one good read recovers


def test_monitor_boundary_exactly_n_failures():
    m = ChannelMonitor(MonitorConfig(fault_after_failures=1))
    m.update(0, False)
    assert m.state(0) == ChannelState.DISCONNECTED


def test_monitor_stale_boundary():
    m = ChannelMonitor(MonitorConfig(interval_ms=1000, stale_factor=5))
    m.update(0, True)
    assert m.state(5000) == ChannelState.OK      # exactly 5 intervals: not yet stale
    assert m.state(5001) == ChannelState.STALE   # one ms later: stale


def test_monitor_due_respects_interval_and_wraparound():
    m = ChannelMonitor(MonitorConfig(interval_ms=500))
    assert m.due(0)
    m.mark_polled(0)
    assert not m.due(499)
    assert m.due(500)
    m.mark_polled(0xFFFFFF00)         # near uint32 wrap
    assert not m.due(0xFFFFFF00 + 100 & 0xFFFFFFFF)
    assert m.due((0xFFFFFF00 + 600) & 0xFFFFFFFF)


def test_elapsed_ms_wraps():
    assert elapsed_ms(0xFFFFFFF0, 0x10) == 0x20


def test_effective_status_never_trusts_cached_data_from_dead_sensor():
    assert effective_status(SensorStatus.OK, ChannelState.OK) == SensorStatus.OK
    assert effective_status(SensorStatus.OK, ChannelState.DISCONNECTED) == SensorStatus.NOT_RESPONDING
    assert effective_status(SensorStatus.BUS_ERROR, ChannelState.DISCONNECTED) == SensorStatus.BUS_ERROR
    assert effective_status(SensorStatus.OK, ChannelState.STALE) == SensorStatus.TIMEOUT
    assert effective_status(SensorStatus.OK, ChannelState.UNKNOWN) == SensorStatus.TIMEOUT


# ---------------------------------------------------------------------- hub
def test_hub_polls_each_sensor_at_its_own_interval():
    light = MockLightSensor(lambda t: {"clear": 1})
    imu = MockImuSensor(None)
    temp = MockTempSensor(None)
    hub = SensorHub(light, imu, temp, MonitorConfig(interval_ms=100), MonitorConfig(interval_ms=100),
                    MonitorConfig(interval_ms=1000))
    for t in range(0, 1000, 50):
        hub.poll(t)
    assert light.read_count == 10     # every 100 ms for 1 s
    assert imu.read_count == 10
    assert temp.read_count == 1       # once per second


def test_hub_detects_disconnection_and_recovery():
    light = MockLightSensor(lambda t: {"clear": 1}, fail_from_ms=300, fail_until_ms=700)
    hub = SensorHub(light, MockImuSensor(None), MockTempSensor(None),
                    MonitorConfig(interval_ms=100, fault_after_failures=3))
    states = {}
    for t in range(0, 1000, 100):
        snap = hub.poll(t)
        states[t] = (snap.light_state, snap.light_status)
    assert states[200][0] == ChannelState.OK
    assert states[300][0] == ChannelState.DEGRADED
    assert states[500][0] == ChannelState.DISCONNECTED
    assert states[500][1] == SensorStatus.NOT_RESPONDING
    assert states[700][0] == ChannelState.OK


def test_hub_with_missing_sensor_object_reports_timeout_not_crash():
    hub = SensorHub(MockLightSensor(lambda t: {}), None, None)
    snap = hub.poll(0)
    assert snap.imu is None and snap.imu_status == SensorStatus.TIMEOUT


def test_mock_buzzer_and_display_record():
    b = MockBuzzer(); b.set(True); b.set(True); b.set(False)
    assert b.transitions == [True, False]
    d = MockDisplay(); d.show(["a"]); assert d.frames == [["a"]]
