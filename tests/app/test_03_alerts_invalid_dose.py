"""Requirements 4-7: graph data, alerts, invalid readings, dose rules. The alert/dose logic under test is the Phase-3 engine."""
import json, math, pytest
from conftest import run_until
from lumenest.types import AlertState as A, Validity
from lumenest_app.service import ServiceError


def settle(svc, ticks=6): svc.step(ticks)
def name(svc): return svc.state()["alert"]["state_name"]


# ----------------------------------------------------------------- 4. graph data
def test_req4_history_is_incremental_ordered_and_consistent_with_state(svc):
    svc.step(10)
    h = svc.history_since(0)
    assert [p["seq"] for p in h["points"]] == list(range(1, 11)) and h["latest_seq"] == 10 and not h["truncated"]
    ts = [p["t_ms"] for p in h["points"]]; assert ts == sorted(ts) and ts[1] - ts[0] == 1000
    svc.step(3)
    inc = svc.history_since(10)
    assert [p["seq"] for p in inc["points"]] == [11, 12, 13]
    assert svc.history_since(13)["points"] == []
    last = svc.history_since(0)["points"][-1]; st = svc.state()
    assert last["value"] == st["reading"]["value"] and last["alert_state"] == st["alert"]["state"] and last["dose"] == st["dose"]["value"]


def test_req4_invalid_samples_have_no_value_so_the_graph_can_mark_them(svc):
    svc.step(5); svc.rig.set_controls({"ambient_counts": 12000}); svc.step(3)
    pts = svc.history_since(0)["points"]
    assert pts[2]["value"] is not None and pts[-1]["value"] is None and pts[-1]["value_valid"] is False
    assert pts[-1]["threshold"] == svc.settings.low_threshold


def test_req4_history_is_capped_and_reports_truncation(svc):
    import lumenest_app.service as m
    svc.history = type(svc.history)(maxlen=50); svc.step(120)
    h = svc.history_since(10)
    assert len(svc.history) == 50 and h["truncated"] and h["oldest_seq"] == 71


# ---------------------------------------------------------------------- 5. alerts
CASES = [("LOW_IRRADIANCE", {"led_percent": 8}), ("INVALID", {"ambient_counts": 12000}), ("REPOSITION", {"tilt_deg": 30}),
         ("SATURATED", {"led_percent": 100, "nd_window": False}), ("SENSOR_FAULT", {"disconnect_light": True})]


@pytest.mark.parametrize("expected,controls", CASES)
def test_req5_each_alert_state_appears_for_its_cause_and_clears_afterwards(svc, expected, controls):
    svc.apply_settings({"low_duration_s": 10}); settle(svc)
    assert name(svc) == "NORMAL"
    svc.sim_set(controls)
    assert run_until(svc, lambda s: s["alert"]["state_name"] == expected, 40), expected
    st = svc.state(); assert st["alert"]["needs_ack"] and st["alert"]["alarm_active"] and st["display"]["buzzer_on"] in (True, False)
    svc.sim_action("reset_defaults")
    assert run_until(svc, lambda s: s["alert"]["state_name"] == "NORMAL", 40)
    assert not svc.state()["alert"]["needs_ack"]


def test_req5_low_irradiance_needs_the_configured_duration(svc):
    svc.apply_settings({"low_duration_s": 20}); settle(svc); svc.sim_set({"led_percent": 8})
    svc.step(19); assert name(svc) == "NORMAL" and svc.state()["alert"]["low_elapsed_ms"] >= 17000
    svc.step(3); assert name(svc) == "LOW_IRRADIANCE"


def test_req5_priority_matches_phase3_when_several_conditions_overlap(svc):
    settle(svc); svc.sim_set({"tilt_deg": 30, "ambient_counts": 12000}); svc.step(3)
    assert name(svc) == "INVALID"                                          # INVALID > REPOSITION
    svc.sim_set({"led_percent": 100, "nd_window": False}); svc.step(3)
    assert name(svc) == "SATURATED"                                        # SATURATED > INVALID
    svc.sim_set({"disconnect_light": True}); svc.step(2)
    assert name(svc) == "SENSOR_FAULT"                                     # SENSOR_FAULT > everything


def test_req5_imu_fault_is_sensor_fault_unless_not_required(svc):
    settle(svc); svc.sim_set({"disconnect_imu": True}); svc.step(2); assert name(svc) == "SENSOR_FAULT"
    svc.apply_settings({"imu_required": False}); svc.step(4); assert name(svc) == "NORMAL"


def test_req5_acknowledge_silences_buzzer_and_is_logged_with_timestamps(svc):
    settle(svc); svc.sim_set({"tilt_deg": 30}); svc.step(3)
    assert svc.state()["alert"]["alarm_active"]
    svc.acknowledge(); svc.step(1)
    a = svc.state()["alert"]; assert a["acknowledged"] and not a["alarm_active"] and a["pattern_name"] == "NONE"
    ev = svc.alerts()["events"]                                            # newest first
    assert [e["kind"] for e in ev][:2] == ["ack", "state"] and ev[0]["to_state"] == "REPOSITION"
    assert ev[1]["from_state"] == "NORMAL" and ev[1]["to_state"] == "REPOSITION"
    assert all(isinstance(e["t_ms"], int) and e["wall_utc"].endswith("Z") for e in ev)
    with pytest.raises(ServiceError) as e: svc.acknowledge()
    assert e.value.http == 409
    svc.sim_set({"disconnect_light": True}); svc.step(2)                    # escalation re-arms the alarm
    assert svc.state()["alert"]["alarm_active"]


def test_req5_acknowledge_with_nothing_to_acknowledge_is_a_409(svc):
    settle(svc)
    with pytest.raises(ServiceError) as e: svc.acknowledge()
    assert e.value.http == 409 and e.value.code == "nothing_to_ack"


def test_req5_alert_log_matches_the_phase3_engine_event_ring_exactly(svc):
    settle(svc)
    for c in ({"tilt_deg": 30}, {"tilt_deg": 0}, {"disconnect_light": True}, {"disconnect_light": False}):
        svc.sim_set(c); svc.step(6)
    ring = [(e.t_ms, e.kind, e.from_state, e.to_state) for e in svc.engine.alerts.events]
    log = [(e["t_ms"], e["from_state"], e["to_state"]) for e in svc.alert_log]      # oldest first, like the engine ring
    assert len(log) == len(ring) and [(r[0], A(r[2]).name, A(r[3]).name) for r in ring] == log


# ------------------------------------------------------------ 6. invalid readings
@pytest.mark.parametrize("mode,expected", [("negative", "INVALID"), ("nan", "INVALID"), ("inconsistent", "INVALID"),
                                           ("wrong_config", "INVALID"), ("bus_error", "SENSOR_FAULT")])
def test_req6_every_invalid_sample_type_is_rejected_and_never_reaches_the_value(svc, mode, expected):
    settle(svc); svc.sim_set({"invalid_mode": mode, "invalid_rate_pct": 100}); svc.step(4)
    st = svc.state()
    assert st["alert"]["state_name"] == expected and st["reading"]["value_valid"] is False
    assert json.dumps(st, allow_nan=False)                                 # no NaN/inf can leak into the JSON
    last = svc.history_since(0)["points"][-1]; assert last["value"] is None


def test_req6_partial_invalid_rate_pauses_only_the_invalid_samples(svc):
    svc.session_start(); svc.sim_set({"invalid_mode": "inconsistent", "invalid_rate_pct": 40}); svc.step(300)
    d = svc.state()["dose"]
    pts = svc.history_since(0)["points"]; n_bad = sum(not p["value_valid"] for p in pts)
    assert 0.25 < n_bad / len(pts) < 0.65 and d["paused_s"] > 0 and d["valid_s"] > 0
    assert d["valid_s"] + d["paused_s"] + d["gap_s"] == pytest.approx((d["samples"] - 1) * 1.0, abs=0.01)


def test_req6_reason_names_explain_why_a_sample_was_rejected(svc):
    settle(svc); svc.sim_set({"ambient_counts": 12000}); svc.step(2)
    r = svc.state()["reading"]; assert r["validity_name"] == "AMBIENT_CONTAMINATED" and "ambient light share too high" in r["reason_names"]
    svc.sim_set({"ambient_counts": 0, "led_percent": 100, "nd_window": False}); svc.step(2)
    assert "saturated" in svc.state()["reading"]["reason_names"]


# ---------------------------------------------------------------------- 7. dose
def test_req7_dose_equals_independent_trapezoid_of_the_history(svc):
    settle(svc, 3); svc.session_start()
    svc.sim_set({"led_percent": 40}); svc.step(10); svc.sim_set({"led_percent": 80}); svc.step(10)
    pts = [p for p in svc.history_since(0)["points"] if p["session"] == 1]
    expected = 0.0
    for a, b in zip(pts, pts[1:]):
        if a["value_valid"] and b["value_valid"]:
            expected += 0.5 * (a["value"] + b["value"]) * (b["t_ms"] - a["t_ms"]) / 1000.0
    assert svc.state()["dose"]["value"] == pytest.approx(expected, rel=1e-9)


def test_req7_dose_pauses_during_invalid_and_reposition_periods(svc):
    settle(svc, 3); svc.session_start(); svc.step(5); d0 = svc.state()["dose"]["value"]
    svc.sim_set({"tilt_deg": 30}); svc.step(10)
    d = svc.state()["dose"]
    assert d["value"] == pytest.approx(d0)                                 # valid->invalid interval is NOT integrated (Phase-3 rule)
    assert d["paused_s"] == pytest.approx(10.0)
    paused_before = d["paused_s"]; v_before = d["value"]; svc.step(5)
    assert svc.state()["dose"]["value"] == v_before and svc.state()["dose"]["paused_s"] == pytest.approx(paused_before + 5)


def test_req7_dose_is_not_accumulated_without_a_session_and_resumes_after_stop(svc):
    svc.step(8); assert svc.state()["dose"]["value"] == 0.0 and svc.state()["session"]["state_name"] == "IDLE"
    svc.session_start(); svc.step(5); d1 = svc.state()["dose"]["value"]; assert d1 > 0
    svc.session_stop(); svc.step(20); assert svc.state()["dose"]["value"] == d1          # stopped time is never integrated
    svc.session_start(); svc.step(5); d2 = svc.state()["dose"]["value"]
    assert d2 > d1 and d2 - d1 < d1 * 1.2 and svc.state()["dose"]["gap_s"] == 0


def test_req7_dose_uses_relative_units_for_a_relative_profile(svc):
    svc.session_start(); svc.step(5); d = svc.state()["dose"]
    assert d["unit_label"] == "a.u.*s" and d["label"] == "Relative dose index"
    assert svc.state()["reading"]["unit_name"] == "RELATIVE" and "uW" not in svc.state()["reading"]["unit_label"]


def test_req7_dose_matches_a_standalone_phase3_integrator_fed_the_same_samples(svc):
    from lumenest.dose import DoseIntegrator, DoseConfig
    svc.session_start(); svc.sim_set({"invalid_mode": "inconsistent", "invalid_rate_pct": 30}); svc.step(60)
    ref = DoseIntegrator(DoseConfig(5000)); ref.start(0)
    for p in svc.history_since(0)["points"]:
        ref.add_sample(p["t_ms"], p["value"] or 0.0, p["value_valid"], p["unit"])
    assert svc.state()["dose"]["value"] == pytest.approx(ref.dose, rel=1e-9)
    assert svc.state()["dose"]["paused_s"] == pytest.approx(ref.paused_invalid_s)
