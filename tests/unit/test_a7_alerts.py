"""A7 - alert state machine tests (priority, 60 s rule, hysteresis, ack, events)."""
import itertools
import pytest
from lumenest.types import AlertState as S, BuzzerPattern as B, ALERT_PRIORITY, EVENT_ACK, EVENT_STATE_CHANGE
from lumenest.alerts import AlertMachine, AlertConfig, AlertInput, ALARM_STATES, EVENT_CAPACITY

CFG = AlertConfig(low_threshold=10.0, low_duration_ms=60000, low_hyst_frac=0.05, recover_ms=2000, init_ms=3000)


def tick(m, t, value=20.0, ok=True, **flags):
    return m.update(AlertInput(now_ms=t, value_valid=ok, value=value, **flags))


def warm(m=None, until=5000):
    m = m or AlertMachine(CFG)
    for t in range(0, until + 1, 1000):
        tick(m, t)
    return m


def test_starts_initializing_then_normal_after_init_period():
    m = AlertMachine(CFG)
    assert tick(m, 0).state == S.INITIALIZING
    assert tick(m, 2999).state == S.INITIALIZING
    assert tick(m, 3000).state == S.NORMAL


def test_priority_order_matches_brief_exactly():
    assert ALERT_PRIORITY == (S.SENSOR_FAULT, S.SATURATED, S.INVALID, S.REPOSITION, S.LOW_IRRADIANCE, S.NORMAL)


@pytest.mark.parametrize("flags", list(itertools.product([False, True], repeat=4)))
def test_strict_priority_for_every_flag_combination(flags):
    fault, sat, inval, repos = flags
    m = warm()
    out = tick(m, 6000, sensor_fault=fault, saturated=sat, invalid=inval, reposition=repos)
    expected = (S.SENSOR_FAULT if fault else S.SATURATED if sat else S.INVALID if inval
                else S.REPOSITION if repos else S.NORMAL)
    assert out.state == expected


def test_low_priority_below_all_others_and_above_normal():
    m = warm()
    for t in range(6000, 6000 + 61000, 1000):
        out = tick(m, t, value=5.0)
    assert out.state == S.LOW_IRRADIANCE
    assert tick(m, 68000, value=5.0, reposition=True).state == S.REPOSITION
    assert tick(m, 69000, value=5.0, reposition=True, invalid=True).state == S.INVALID


def test_sustained_low_alert_after_exactly_configured_duration():
    m = warm()
    start = 10000
    for t in range(start, start + 60000, 1000):               # 0..59 s below threshold
        assert tick(m, t, value=5.0).state == S.NORMAL
    assert tick(m, start + 60000, value=5.0).state == S.LOW_IRRADIANCE     # at 60 s


def test_low_timer_resets_when_value_recovers_above_upper_band():
    m = warm(); start = 10000
    for t in range(start, start + 40000, 1000): tick(m, t, value=5.0)
    tick(m, start + 40000, value=10.6)                         # >= 10.5 -> reset
    for t in range(start + 41000, start + 41000 + 59000, 1000):
        assert tick(m, t, value=5.0).state == S.NORMAL
    assert tick(m, start + 41000 + 60000, value=5.0).state == S.LOW_IRRADIANCE


def test_hysteresis_band_holds_the_timer_it_does_not_reset_or_advance_state():
    m = warm(); start = 10000
    for t in range(start, start + 30000, 1000): tick(m, t, value=5.0)
    for t in range(start + 30000, start + 40000, 1000): tick(m, t, value=10.2)   # inside band (10..10.5)
    out = tick(m, start + 40000, value=5.0)
    assert out.state == S.NORMAL
    assert tick(m, start + 60000, value=5.0).state == S.LOW_IRRADIANCE     # counted from the original start


def test_low_alert_clears_only_after_recovery_hold_and_not_in_band():
    m = warm(); t = 10000
    for _ in range(61):
        tick(m, t, value=5.0); t += 1000
    assert m.state == S.LOW_IRRADIANCE
    assert tick(m, t, value=10.3).state == S.LOW_IRRADIANCE; t += 1000        # band: still low
    assert tick(m, t, value=10.6).state == S.LOW_IRRADIANCE; t += 1000        # starts recovery
    assert tick(m, t, value=10.6).state == S.LOW_IRRADIANCE; t += 1000        # 1 s
    assert tick(m, t, value=10.6).state == S.NORMAL                           # 2 s -> clear


def test_recovery_is_cancelled_if_value_dips_again():
    m = warm(); t = 10000
    for _ in range(61): tick(m, t, value=5.0); t += 1000
    tick(m, t, value=11.0); t += 1000
    tick(m, t, value=5.0); t += 1000
    out = tick(m, t, value=11.0); t += 1000
    assert out.state == S.LOW_IRRADIANCE            # recovery restarted


def test_unusable_samples_never_count_towards_low():
    m = warm(); t = 10000
    for _ in range(100):                            # 100 s of invalid-value samples
        out = tick(m, t, value=0.0, ok=False); t += 1000
    assert out.state == S.NORMAL
    for _ in range(100):                            # 100 s of reposition (value low but unusable)
        out = tick(m, t, value=0.0, reposition=True); t += 1000
    assert out.state == S.REPOSITION and m.low.active is False


def test_unusable_interval_resets_low_timer():
    m = warm(); t = 10000
    for _ in range(50): tick(m, t, value=5.0); t += 1000
    tick(m, t, value=5.0, invalid=True); t += 1000
    for _ in range(59):
        assert tick(m, t, value=5.0, ok=True).state != S.LOW_IRRADIANCE; t += 1000


@pytest.mark.parametrize("name,flag,state", [("fault", "sensor_fault", S.SENSOR_FAULT), ("sat", "saturated", S.SATURATED),
                                              ("inval", "invalid", S.INVALID), ("repos", "reposition", S.REPOSITION)])
def test_condition_raised_immediately_released_after_recover_ms(name, flag, state):
    m = warm()
    assert tick(m, 6000, **{flag: True}).state == state
    assert tick(m, 7000).state == state                         # clear for 0 s -> pending
    assert tick(m, 8999).state == state
    assert tick(m, 9000).state == S.NORMAL                      # 2 s after first clear tick


def test_flicker_suppression():
    m = warm(); states = []
    for i, bad in enumerate([True, False, True, False, True, False, False]):
        states.append(tick(m, 6000 + i * 500, reposition=bad).state)
    assert states[:6] == [S.REPOSITION] * 6                     # no flicker
    assert states[6] == S.REPOSITION                            # 500 ms after last bad: still held


def test_fault_beats_everything_even_when_it_arrives_later():
    m = warm()
    tick(m, 6000, reposition=True)
    assert tick(m, 7000, reposition=True, sensor_fault=True).state == S.SENSOR_FAULT
    assert tick(m, 8000, reposition=True).state == S.SENSOR_FAULT        # held during recovery
    assert tick(m, 10000, reposition=True).state == S.REPOSITION         # fault released, reposition remains


def test_acknowledge_silences_current_alert_only():
    m = warm()
    out = tick(m, 6000, reposition=True)
    assert out.alarm_active and out.pattern == B.INVALID_POSITION
    assert m.acknowledge(6100) is True
    out = tick(m, 7000, reposition=True)
    assert out.state == S.REPOSITION and not out.alarm_active and out.pattern == B.NONE and out.acknowledged
    out = tick(m, 8000, reposition=True, sensor_fault=True)          # escalation re-arms
    assert out.state == S.SENSOR_FAULT and out.alarm_active and out.pattern == B.SENSOR_FAILURE
    assert m.acknowledge(8100) and not m.acknowledge(8200)           # second ack is a no-op


def test_acknowledge_when_normal_does_nothing():
    m = warm()
    assert m.acknowledge(6000) is False
    assert not m.events or all(e.kind != EVENT_ACK for e in m.events)


def test_buzzer_pattern_mapping_and_no_alarm_in_normal():
    m = warm()
    assert tick(m, 6000).pattern == B.NONE
    assert tick(m, 7000, sensor_fault=True).pattern == B.SENSOR_FAILURE
    m2 = warm()
    assert tick(m2, 6000, saturated=True).pattern == B.INVALID_POSITION
    assert tick(m2, 7000, invalid=True, saturated=False).pattern == B.INVALID_POSITION


def test_events_have_timestamps_and_transitions():
    m = AlertMachine(CFG)
    tick(m, 0); tick(m, 3000)
    tick(m, 4000, reposition=True)
    m.acknowledge(4500)
    ev = [(e.t_ms, e.kind, e.from_state, e.to_state) for e in m.events]
    assert ev == [(3000, EVENT_STATE_CHANGE, S.INITIALIZING, S.NORMAL),
                  (4000, EVENT_STATE_CHANGE, S.NORMAL, S.REPOSITION),
                  (4500, EVENT_ACK, S.REPOSITION, S.REPOSITION)]


def test_event_ring_buffer_keeps_newest_capacity():
    m = warm()
    for i in range(100):                     # each cycle: raise, then clear for > recover_ms
        t = 10000 + i * 10000
        tick(m, t, reposition=True)
        tick(m, t + 1000)
        tick(m, t + 3500)
    assert len(m.events) == EVENT_CAPACITY and m.event_total > EVENT_CAPACITY
    ts = [e.t_ms for e in m.events]; assert ts == sorted(ts)


def test_fault_during_init_is_reported_immediately():
    m = AlertMachine(CFG)
    assert tick(m, 0, sensor_fault=True).state == S.SENSOR_FAULT


def test_low_elapsed_reported_while_timer_runs():
    m = warm(); out = tick(m, 10000, value=5.0); assert out.low_elapsed_ms == 0
    assert tick(m, 25000, value=5.0).low_elapsed_ms == 15000
    assert tick(m, 26000, value=50.0).low_elapsed_ms == 0


def test_uint32_wraparound_in_low_timer():
    m = AlertMachine(CFG); t0 = 0xFFFFFFFF - 30000
    for i in range(0, 62000, 1000):
        out = tick(m, (t0 + i) & 0xFFFFFFFF, value=5.0)
    assert out.state == S.LOW_IRRADIANCE


def test_reset_returns_to_initializing():
    m = warm(); tick(m, 6000, sensor_fault=True)
    m.reset()
    assert tick(m, 0).state == S.INITIALIZING and m.events == []
