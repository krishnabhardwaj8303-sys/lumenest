"""Requirement 10 and settings validation (Phase-3 limits)."""
import json, os
from dataclasses import asdict
import pytest
from conftest import make_service
from lumenest_app.settings import SettingsStore, Settings, validate, SettingsError
from lumenest_app.service import ServiceError


def test_req10_settings_persist_after_restart(tmp_path):
    a = make_service(tmp_path)
    a.apply_settings({"low_threshold": 42.5, "low_duration_s": 25, "tilt_limit_deg": 15, "tilt_hysteresis_deg": 3,
                      "sampling_interval_ms": 500, "temp_comp": True, "tilt_comp": True, "imu_required": False,
                      "profile_id": "sim_compensation_demo"})
    a.sim_set({"noise_pct": 3.5, "room_temp_c": 30.0, "time_scale": 5.0, "disconnect_light": True}); a.stop()
    b = make_service(tmp_path)                                                # "restart"
    s = b.get_settings()
    assert s == {"sampling_interval_ms": 500, "low_threshold": 42.5, "low_duration_s": 25, "tilt_limit_deg": 15.0,
                 "tilt_hysteresis_deg": 3.0, "profile_id": "sim_compensation_demo", "temp_comp": True, "tilt_comp": True, "imu_required": False}
    assert b.store.active().profile_id == "sim_compensation_demo"
    c = b.engine.cfg
    assert (c.alert.low_threshold, c.alert.low_duration_ms, c.tilt.max_tilt_deg, c.tilt.hysteresis_deg, c.imu_required) == (42.5, 25000, 15.0, 3.0, False)
    assert b.engine.switches.tilt_enabled and b.engine.switches.temp_enabled
    assert b.rig.c.noise_pct == 3.5 and b.rig.c.room_temp_c == 30.0 and b.rig.c.time_scale == 5.0
    assert b.rig.c.disconnect_light is False                                  # fault injections are deliberately NOT persisted
    assert b.interval_ms == 500


def test_req10_settings_actually_change_engine_behaviour(svc):
    svc.step(4); svc.sim_set({"tilt_deg": 12}); svc.step(4)
    assert svc.state()["alert"]["state_name"] == "REPOSITION"                  # default limit 10 deg
    svc.apply_settings({"tilt_limit_deg": 20}); svc.step(5)
    assert svc.state()["alert"]["state_name"] == "NORMAL"
    svc.apply_settings({"low_threshold": 1000.0, "low_duration_s": 5}); svc.step(12)
    assert svc.state()["alert"]["state_name"] == "LOW_IRRADIANCE"
    svc.apply_settings({"low_threshold": 30.0}); svc.step(8)
    assert svc.state()["alert"]["state_name"] == "NORMAL"


def test_sampling_interval_changes_the_simulated_time_step_and_monitors(svc):
    svc.step(3); svc.apply_settings({"sampling_interval_ms": 2000}); svc.step(3)
    ts = [p["t_ms"] for p in svc.history_since(0)["points"]]
    assert ts[-1] - ts[-2] == 2000 and svc.engine.cfg.dose.max_gap_ms == 10000
    assert svc.hub.mon["light"].cfg.interval_ms == 2000 and svc.hub.mon["temp"].cfg.interval_ms == 4000


def test_compensation_switches_reach_the_engine_and_the_state(svc):
    svc.apply_settings({"profile_id": "sim_compensation_demo", "temp_comp": True}); svc.sim_set({"room_temp_c": 35.0}); svc.step(4)
    c = svc.state()["compensation"]
    assert c["temp"] == {"status": 1, "name": "APPLIED", "enabled": True} and c["tilt"]["name"] == "OFF"
    svc.apply_settings({"temp_comp": False}); svc.step(2); assert svc.state()["compensation"]["temp"]["name"] == "OFF"
    svc.apply_settings({"profile_id": "uncalibrated_relative", "temp_comp": True}); svc.step(2)
    assert svc.state()["compensation"]["temp"]["name"] == "NO_MODEL"           # Phase-3 rule: no model -> never applied


@pytest.mark.parametrize("bad,fragment", [({"low_threshold": -1}, "low_threshold"), ({"low_duration_s": 0}, "low_duration_s"),
    ({"low_duration_s": 2.5}, "whole number"), ({"tilt_limit_deg": 90}, "tilt_limit_deg"), ({"sampling_interval_ms": 10}, "sampling_interval_ms"),
    ({"temp_comp": "yes"}, "true or false"), ({"profile_id": ""}, "profile_id"), ({"nonsense": 1}, "unknown setting"),
    ({"low_threshold": "abc"}, "number"), ({"tilt_hysteresis_deg": 15}, "smaller than tilt_limit_deg"), ({"tilt_limit_deg": float("nan")}, "number")])
def test_invalid_settings_are_rejected_with_a_specific_message_and_change_nothing(svc, bad, fragment):
    before = svc.get_settings()
    with pytest.raises(SettingsError) as e: svc.apply_settings(bad)
    assert any(fragment in p for p in e.value.problems)
    assert svc.get_settings() == before


def test_unknown_profile_is_rejected(svc):
    with pytest.raises(SettingsError) as e: svc.apply_settings({"profile_id": "does_not_exist"})
    assert "unknown calibration profile" in str(e.value)


def test_all_problems_are_reported_together():
    with pytest.raises(SettingsError) as e: validate({"low_threshold": -5, "tilt_limit_deg": 500, "bogus": 1})
    assert len(e.value.problems) == 3


def test_partial_updates_keep_other_values(svc):
    svc.apply_settings({"low_threshold": 12.0}); svc.apply_settings({"low_duration_s": 7})
    s = svc.get_settings(); assert s["low_threshold"] == 12.0 and s["low_duration_s"] == 7


def test_corrupt_or_foreign_settings_file_falls_back_to_defaults_with_a_warning(tmp_path):
    for content in ("{not json", "[1,2]", json.dumps({"settings": {"low_threshold": -9}})):
        d = tmp_path / "x"; d.mkdir(exist_ok=True); (d / "settings.json").write_text(content)
        s = make_service(tmp_path, name="x")
        assert s.get_settings() == asdict(Settings())
        assert any("settings file" in w for w in s.warnings)


def test_saved_profile_that_no_longer_exists_falls_back_with_a_warning(tmp_path):
    d = tmp_path / "y"; d.mkdir()
    (d / "settings.json").write_text(json.dumps({"settings": {"profile_id": "gone"}, "sim": {}}))
    s = make_service(tmp_path, name="y")
    assert s.settings.profile_id in s.store.ids() and any("gone" in w for w in s.warnings)


def test_settings_file_is_written_atomically_and_is_valid_json(svc):
    svc.apply_settings({"low_threshold": 9.0})
    data = json.load(open(svc.settings_store.path))
    assert data["settings"]["low_threshold"] == 9.0 and "sim" in data
    assert not [f for f in os.listdir(os.path.dirname(svc.settings_store.path)) if f.endswith(".tmp")]


def test_changing_profile_updates_state_and_profiles_list(svc):
    svc.step(2); svc.apply_settings({"profile_id": "sim_compensation_demo"}); svc.step(2)
    assert svc.state()["profile"]["id"] == "sim_compensation_demo"
    ps = {p["id"]: p for p in svc.profiles()}
    assert ps["sim_compensation_demo"]["active"] and not ps["uncalibrated_relative"]["active"]
    assert all(p["unit"] == "relative" and not p["physical_allowed"] for p in ps.values())      # nothing here is reference-calibrated
    assert ps["sim_compensation_demo"]["tilt_model"]["validated"] and ps["sim_compensation_demo"]["data_source"] == "SIMULATED"


def test_profile_change_while_session_is_running_keeps_dose_when_unit_is_unchanged(svc):
    svc.session_start(); svc.step(5); d = svc.state()["dose"]["value"]
    svc.apply_settings({"profile_id": "sim_compensation_demo"}); svc.step(2)
    assert svc.state()["session"]["state_name"] == "RUNNING" and svc.state()["dose"]["value"] > d


def test_invalid_profile_files_are_skipped_with_a_warning(tmp_path):
    import shutil
    pdir = tmp_path / "profiles"; shutil.copytree(os.path.join(os.path.dirname(__file__), "..", "..", "config", "profiles"), pdir)
    (pdir / "broken.json").write_text("{}")
    tampered = json.loads((pdir / "uncalibrated_relative.json").read_text()); tampered["profile_id"] = "tampered"; tampered["poly"] = [0, 99]
    (pdir / "tampered.json").write_text(json.dumps(tampered))
    from lumenest_app.service import LumenestService
    from conftest import ROOT
    s = LumenestService(ROOT, data_root=str(tmp_path / "d"), settings_path=str(tmp_path / "s.json"), profiles_dir=str(pdir))
    assert "tampered" not in s.store.ids() and "broken" not in " ".join(s.store.ids())
    assert sum("skipped" in w for w in s.warnings) == 2
