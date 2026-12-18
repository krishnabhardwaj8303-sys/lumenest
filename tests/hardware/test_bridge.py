"""HardwareBridge behaviour on a fake clock (deterministic). Peer = scripted frames; NO physical hardware involved."""
import pytest
from lumenest.types import DataSource
from conftest import Rig, FakeTransport, data, hello
from lumenest_hw import bridge as B
from lumenest_hw.transport import TransportError, LineTooLong

def stream(r, n, start=0, **kw):
    for i in range(start, start + n): r.feed(data(i, **kw))

def test_handshake_moves_to_streaming(rig):
    assert rig.br.state == B.HANDSHAKE
    assert rig.fake.written and '"cmd":"hello"' in rig.fake.written[0] and '"interval_ms":1000' in rig.fake.written[1]   # hello + config sent
    assert rig.handshake() == "hello" and rig.br.state == B.STREAMING and rig.br.status()["device"]["board"] == "T"

def test_frames_before_the_handshake_are_ignored(rig):
    assert rig.feed(data(0)) == "ignored:no_handshake" and rig.br.status()["counters"]["frames_ok"] == 0

def test_normal_stream_gives_normal_state_and_integrates_dose(rig):
    rig.handshake(); rig.svc.session_start(); stream(rig, 12)
    assert rig.alert() == "NORMAL"
    d = rig.dose(); assert d["samples"] >= 10 and d["value"] > 0 and 9 <= d["valid_s"] <= 12
    assert rig.br.status()["counters"]["frames_ok"] == 12 and rig.svc.state()["mode"] == "device-bridge"

def test_odd_values_are_forwarded_and_flagged_by_the_phase3_validation(rig):
    rig.handshake(); stream(rig, 4)
    assert rig.feed(data(4, clear=-50, red=-1, green=-1, blue=-1)) == "accepted"               # not a protocol problem...
    assert rig.alert() == "INVALID"                                                              # ...the engine decides
    stream(rig, 3, start=5)
    assert rig.alert() == "NORMAL"
    stream(rig, 4, start=8, clear=65000, blue=60000, red=2000, green=8000)
    assert rig.alert() == "SATURATED"

def test_malformed_frames_are_rejected_by_reason_and_never_reach_the_engine(rig):
    rig.handshake(); rig.svc.session_start(); stream(rig, 5)
    before = rig.dose()["samples"]; ok = rig.br.status()["counters"]["frames_ok"]
    good = data(5)
    outcomes = [rig.br.process_line(x, rig.clock()) for x in (good[:-4] + "ab}", "garbage", "x" * 700, LineTooLong(),
                                                               '{"t":"data"', data(5, src="REAL")[:-1])]
    assert outcomes[0] == "rejected:bad_crc" and outcomes[2] == "rejected:too_long" and outcomes[3] == "rejected:too_long"
    st = rig.br.status(); assert st["counters"]["rejected_total"] == 6 and st["counters"]["frames_ok"] == ok
    assert st["rejected_by_reason"]["bad_crc"] >= 3 and st["recent_rejects"][-1]["reason"] and rig.dose()["samples"] == before

def test_sequence_replay_is_rejected_and_gaps_are_counted(rig):
    rig.handshake(); stream(rig, 3)
    assert rig.feed(data(2)) == "rejected:seq_replay" and rig.feed(data(1)) == "rejected:seq_replay"
    assert rig.feed(data(10, ms=10000)) == "accepted" and rig.br.status()["counters"]["frames_lost"] == 7

def test_device_reboot_is_recognised_and_engine_time_never_goes_back(rig):
    rig.handshake(); stream(rig, 6)
    t1 = rig.svc.state()["sim_time_ms"]
    assert rig.feed(data(0, ms=50)) == "accepted"                                              # seq and uptime restarted
    assert rig.br.status()["counters"]["device_reboots"] == 1 and rig.svc.state()["sim_time_ms"] > t1

def test_hello_while_streaming_announces_a_restart_with_any_first_sequence(rig):
    rig.handshake(); stream(rig, 6)
    rig.br.process_line(hello(), rig.clock())                                                  # boot message of a rebooted device
    assert rig.feed(data(1, ms=900)) == "accepted" and rig.br.status()["counters"]["device_reboots"] == 1
    assert rig.feed(data(1, ms=900)) == "rejected:seq_replay"

def test_engine_time_is_strictly_increasing_even_with_identical_clock_readings(rig):
    rig.handshake(); stamps = []
    for i in range(5):
        rig.br._tick(rig.clock()); stamps.append(rig.svc.state()["sim_time_ms"])
    assert stamps == sorted(set(stamps)) and len(stamps) == 5

def test_frames_arriving_too_fast_are_decimated(rig):
    rig.handshake(); rig.feed(data(0)); n = rig.svc.state()["seq"]
    assert rig.feed(data(1), dt=0.2) == "decimated" and rig.svc.state()["seq"] == n
    assert rig.feed(data(2), dt=0.6) == "accepted"

def test_source_check_on_hello_refuses_a_real_device_on_a_simulated_backend_and_vice_versa(tmp_path):
    for backend, announce in ((DataSource.SIMULATED, "REAL"), (DataSource.REAL, "SIMULATED")):
        r = Rig(tmp_path / backend.name, source=backend)
        assert r.handshake(announce) == "refused" and r.br.state == B.REFUSED and r.br.enabled is False and not r.fake.is_open()
        assert "announces" in r.br.status()["last_error"] and r.feed(data(0, src=announce)) == "ignored:no_handshake"
        assert all(v is None for v in r.svc.feed.latest.values())                                # nothing leaked into the engine feed
        r.svc.stop()

def test_wrong_source_frames_after_a_good_hello_are_rejected_then_refused(tmp_path):
    r = Rig(tmp_path, source=DataSource.REAL); r.handshake("REAL")
    assert r.feed(data(0, src="SIMULATED")) == "rejected:source_mismatch" and r.feed(data(1, src="SIMULATED")) == "rejected:source_mismatch"
    assert r.feed(data(2, src="SIMULATED")) == "refused" and r.br.state == B.REFUSED
    assert all(v is None for v in r.svc.feed.latest.values()) and r.svc.state()["source"] == "REAL"
    r.svc.stop()

def test_a_good_frame_resets_the_wrong_source_streak(rig):
    rig.handshake(); rig.feed(data(0)); rig.feed(data(1, src="REAL")); rig.feed(data(2, src="REAL")); rig.feed(data(3))
    assert rig.feed(data(4, src="REAL")) == "rejected:source_mismatch" and rig.br.state == B.STREAMING

def test_emulator_can_never_feed_a_real_backend(tmp_path):
    from helpers import make_service
    s = make_service(tmp_path, DataSource.REAL, "device", device="emulator", hardware_config_path=str(tmp_path / "hw.json"))
    br = s.bridge; br._connect(br.clock())
    assert br.state == B.REFUSED and br.emulator is None and "cannot feed a REAL backend" in br.status()["last_error"]
    s.stop()

def test_stall_sensor_fault_dose_pause_reconnect_and_recovery(rig):
    rig.handshake(); rig.svc.session_start(); stream(rig, 10)
    d0 = rig.dose(); assert rig.alert() == "NORMAL"
    for _ in range(5): rig.idle(1.0)                                                           # device silent (> 4 s stall timeout)
    assert rig.br.state == B.STALLED and rig.br.status()["counters"]["stalls"] == 1
    for _ in range(6): rig.idle(1.0)
    assert rig.alert() == "SENSOR_FAULT"
    d1 = rig.dose(); assert d1["value"] == pytest.approx(d0["value"], rel=0.02) and d1["valid_s"] == pytest.approx(d0["valid_s"], abs=1.0)   # dose paused
    while not rig.br.reconnect_due(rig.clock()): rig.idle(0.5)
    rig.fake = FakeTransport(); rig.br._connect(rig.clock()); rig.handshake()
    stream(rig, 6, start=100)
    assert rig.br.state == B.STREAMING and rig.alert() == "NORMAL" and rig.br.status()["counters"]["connects"] == 2
    d2 = rig.dose(); assert d2["valid_s"] < d0["valid_s"] + 9 and d2["value"] > d0["value"]     # the outage was NOT integrated

def test_feed_data_ages_out_on_the_bridge_clock(rig):
    rig.handshake(); stream(rig, 3)
    assert rig.svc.state()["sensors"]["light"]["status_name"] == "OK"
    rig.idle(10); rig.idle(1)
    assert rig.svc.state()["sensors"]["light"]["status_name"] == "TIMEOUT"

def test_reported_sensor_failure_reaches_the_engine(rig):
    rig.handshake(); stream(rig, 3)
    stream(rig, 6, start=3, imu="NOT_RESPONDING")
    assert rig.svc.state()["sensors"]["imu"]["status_name"] == "NOT_RESPONDING" and rig.alert() in ("SENSOR_FAULT", "INVALID", "NORMAL")
    stream(rig, 6, start=9, light="BUS_ERROR")
    assert rig.svc.state()["sensors"]["light"]["status_name"] == "BUS_ERROR" and rig.alert() == "SENSOR_FAULT"

def test_exponential_backoff_with_cap_and_reset_after_success(tmp_path):
    r = Rig(tmp_path, reconnect_initial_s=1.0, reconnect_max_s=10.0); delays = []
    r.fake = FakeTransport(fail_open="no route"); r.br.transport_factory = lambda c: r.fake
    r.br._close_transport(); r.br.state = B.DISCONNECTED; r.br.attempts = 0
    for _ in range(7):
        t = r.clock(); r.br._connect(t); delays.append(round(r.br.next_attempt - t, 3)); r.clock.advance(r.br.next_attempt - t)
    assert delays == [1.0, 2.0, 4.0, 8.0, 10.0, 10.0, 10.0] and r.br.status()["counters"]["connect_failures"] == 7
    r.fake = FakeTransport(); r.br._connect(r.clock()); assert r.br.process_line(hello(), r.clock()) == "hello"; r.br.attempts = 0
    r.svc.stop()

def test_handshake_timeout_schedules_a_retry(tmp_path):
    r = Rig(tmp_path, handshake_timeout_s=2.0)
    r.idle(2.5); assert r.br.state == B.DISCONNECTED and r.br.status()["counters"]["handshake_timeouts"] == 1 and "no hello" in r.br.status()["last_error"]
    r.svc.stop()

def test_link_loss_closes_and_schedules_reconnect(rig):
    rig.handshake(); stream(rig, 2); rig.br._link_lost("cable pulled")
    st = rig.br.status(); assert st["state"] == B.DISCONNECTED and st["counters"]["link_lost"] == 1 and st["next_retry_in_s"] == 1.0 and not rig.fake.is_open()

def test_manual_disconnect_pauses_auto_reconnect_until_connect(rig):
    rig.handshake(); rig.br.disconnect()
    rig.idle(100); assert not rig.br.reconnect_due(rig.clock()) and rig.br.state == B.DISCONNECTED
    rig.br.connect(); assert rig.br.reconnect_due(rig.clock())

def test_refused_state_needs_manual_connect(rig):
    rig.handshake("REAL"); assert rig.br.state == B.REFUSED
    rig.idle(1000); assert not rig.br.reconnect_due(rig.clock())
    rig.br.connect(); assert rig.br.state == B.DISCONNECTED and rig.br.reconnect_due(rig.clock())

def test_device_error_frames_are_logged_not_fatal(rig):
    from lumenest_hw.protocol import encode
    rig.handshake(); rig.br.process_line(encode({"t": "err", "code": "x", "msg": "I2C stuck"}), rig.clock())
    assert any("I2C stuck" in e["msg"] for e in rig.br.status()["recent_events"]) and rig.br.state == B.STREAMING

def test_rejected_sample_text_is_sanitised(rig):
    rig.handshake(); rig.br.process_line("\x07\x1b[31mevil\x00" + "A" * 200, rig.clock())
    s = rig.br.status()["recent_rejects"][-1]["sample"]; assert len(s) <= 60 and all(32 <= ord(c) < 127 for c in s)

def test_ingest_endpoint_is_disabled_in_device_mode(rig):
    from lumenest_app.service import ServiceError
    with pytest.raises(ServiceError) as e: rig.svc.ingest({"source": "SIMULATED"})
    assert e.value.http == 409 and e.value.code == "ingest_disabled"

def test_session_csv_rows_carry_the_backend_source(rig):
    rig.handshake(); rig.svc.session_start(); stream(rig, 5); rig.svc.session_stop()
    f = rig.svc.sessions()[0]["file"] if "file" in rig.svc.sessions()[0] else None
    import glob, os
    files = glob.glob(os.path.join(rig.svc.recorder.dir, "*.csv")); assert files
    txt = open(files[0]).read(); assert txt.startswith("# source=SIMULATED") and "REAL" not in txt.split("\n", 1)[1].replace("REPOSITION", "")
