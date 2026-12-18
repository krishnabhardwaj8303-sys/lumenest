// Hand-written C++ unit tests for behaviour that the Python golden vectors cannot cover
// (compile-time limits, C++-only classes, error paths). Expected values are computed by hand.
// Build: g++ -std=c++17 -Wall -Wextra -I../lumenest_core/src test_core.cpp -o test_core
#include <cstdio>
#include <cstring>
#include <cstdlib>
#include <initializer_list>
#include "mock_sensors.h"
using namespace lumenest;

static int g_checks = 0, g_fail = 0;
#define CHECK(cond) do { g_checks++; if (!(cond)) { g_fail++; std::printf("  FAILED %s:%d  %s\n", __FILE__, __LINE__, #cond); } } while (0)
#define NEAR(a, b) CHECK(std::fabs((double)(a) - (double)(b)) < 1e-9)

static CalibrationProfile good_physical() {
  CalibrationProfile p; p.data_source = 1; p.ref_calibrated = true; p.ref_complete = true;
  p.n_train = 7; p.n_heldout = 3; p.heldout_err = 4.0; p.npoly = 2; p.poly[0] = 1.0; p.poly[1] = 2.0; return p;
}

static void test_physical_allowed_matrix() {
  CHECK(good_physical().physical_allowed());
  { auto p = good_physical(); p.data_source = 0; CHECK(!p.physical_allowed()); }      // not REAL data
  { auto p = good_physical(); p.ref_calibrated = false; CHECK(!p.physical_allowed()); }
  { auto p = good_physical(); p.ref_complete = false; CHECK(!p.physical_allowed()); }
  { auto p = good_physical(); p.n_train = 2; CHECK(!p.physical_allowed()); }
  { auto p = good_physical(); p.n_heldout = 0; CHECK(!p.physical_allowed()); }
  { auto p = good_physical(); p.heldout_err = -1.0; CHECK(!p.physical_allowed()); }  // unknown error
  { auto p = good_physical(); p.heldout_err = 15.0; CHECK(p.physical_allowed()); }   // boundary allowed
  { auto p = good_physical(); p.heldout_err = 15.01; CHECK(!p.physical_allowed()); }
  { auto p = good_physical(); p.npoly = 1; CHECK(!p.physical_allowed()); }
  CalibrationProfile d; CHECK(!d.physical_allowed() && d.unit() == UNIT_RELATIVE);   // default = relative, no factor
  uint8_t u; NEAR(apply_calibration(d, 3.7, u), 3.7); CHECK(u == UNIT_RELATIVE);
  auto p = good_physical(); NEAR(apply_calibration(p, 4.0, u), 9.0); CHECK(u == UNIT_PHYSICAL);
  p.poly[0] = -50.0; NEAR(apply_calibration(p, 1.0, u), 0.0);                        // clamped at zero
}

static void test_parse_compact() {
  const char* ok = "id=a\nversion=1.2.3\nrevision=2\nhash=abc\ndata_source=0\nchannel=3\ngain=1\natime=219\n"
                   "ref_calibrated=0\nref_complete=0\nn_train=0\nn_heldout=0\nheldout_err=-1.0\nnpoly=2\nc0=0.0\nc1=1.0\n";
  CalibrationProfile p; CHECK(parse_compact(ok, p)); CHECK(!strcmp(p.id, "a") && !strcmp(p.version, "1.2.3") && p.revision == 2);
  NEAR(p.poly[1], 1.0); CHECK(!p.physical_allowed());
  CHECK(!parse_compact("version=1.0.0\nnpoly=2\n", p));                               // missing id
  CHECK(!parse_compact("id=a\nversion=1.0.0\n", p));                                  // missing npoly
  CHECK(!parse_compact("id=a\nnpoly=2\nunknown_key=1\n", p));                         // unknown key refused
  CHECK(!parse_compact("id=a\nnpoly=5\n", p)); CHECK(!parse_compact("id=a\nnpoly=1\n", p));
  CHECK(!parse_compact("id=a\nnpoly=2\ngain=3\n", p)); CHECK(!parse_compact("id=a\nnpoly=2\nchannel=4\n", p));
  CHECK(!parse_compact("id=a\nnpoly=2\nverylongkeyname_exceeds=1\n", p));
}

static void test_store() {
  CalibrationStore s; CalibrationProfile a; strcpy(a.id, "A"); strcpy(a.version, "1.0.0"); a.revision = 1;
  CHECK(s.active() == nullptr); CHECK(s.add(a)); CHECK(s.active() != nullptr && !strcmp(s.active()->id, "A"));
  CHECK(!s.add(a));                                                                   // same version: refused
  auto b = a; strcpy(b.version, "1.1.0"); CHECK(s.add(b)); CHECK(s.count() == 1);
  auto c = a; strcpy(c.version, "1.1.0"); c.revision = 2; CHECK(s.add(c));            // newer revision
  auto old = a; strcpy(old.version, "1.0.0"); old.revision = 9; CHECK(!s.add(old));   // older version, high revision
  for (const char* id : {"B", "C", "D"}) { CalibrationProfile x; strcpy(x.id, id); strcpy(x.version, "1.0.0"); CHECK(s.add(x)); }
  CalibrationProfile e; strcpy(e.id, "E"); strcpy(e.version, "1.0.0"); CHECK(!s.add(e)); CHECK(s.count() == 4);  // capacity
  CHECK(s.set_active("C") && !strcmp(s.active()->id, "C")); CHECK(!s.set_active("nope"));
}

static void test_alert_priority_exhaustive() {
  for (int mask = 0; mask < 16; mask++) {
    AlertMachine m; AlertInput in; in.value_valid = true; in.value = 20.0;
    for (uint32_t t = 0; t <= 5000; t += 1000) { in.now_ms = t; m.update(in); }
    in.now_ms = 6000; in.sensor_fault = mask & 1; in.saturated = mask & 2; in.invalid = mask & 4; in.reposition = mask & 8;
    uint8_t want = (mask & 1) ? ALERT_SENSOR_FAULT : (mask & 2) ? ALERT_SATURATED : (mask & 4) ? ALERT_INVALID :
                   (mask & 8) ? ALERT_REPOSITION : ALERT_NORMAL;
    CHECK(m.update(in).state == want);
  }
}

static void test_sound_patterns_by_hand() {
  CHECK(buzzer_period_ms(BUZ_LOW) == 2000 && buzzer_period_ms(BUZ_INVALID_POSITION) == 1000 && buzzer_period_ms(BUZ_SENSOR_FAILURE) == 1000);
  CHECK(buzzer_is_on(BUZ_LOW, 199) && !buzzer_is_on(BUZ_LOW, 200) && buzzer_is_on(BUZ_LOW, 2000));
  CHECK(buzzer_is_on(BUZ_INVALID_POSITION, 0) && !buzzer_is_on(BUZ_INVALID_POSITION, 100) && buzzer_is_on(BUZ_INVALID_POSITION, 200) && !buzzer_is_on(BUZ_INVALID_POSITION, 300));
  CHECK(!buzzer_is_on(BUZ_NONE, 0));
}

static void test_display_fits_and_is_safe() {
  srand(1);
  for (int i = 0; i < 3000; i++) {
    DisplayModel m; m.alert_state = rand() % 7; m.value_valid = rand() & 1; m.value = (rand() % 2 ? -1 : 1) * pow(10, (rand() % 120) / 10.0 - 3);
    m.unit = 1 + rand() % 2; m.dose = pow(10, (rand() % 120) / 10.0 - 3); m.dose_unit = 1 + rand() % 2; m.tilt_state = rand() % 4;
    m.tilt_deg = rand() % 36000 / 100.0; m.light_validity = rand() % 5; m.temp_valid = rand() & 1; m.temp_c = -40 + rand() % 170;
    m.low_elapsed_ms = rand() % 70000; m.session = rand() % 3; m.set_profile_id("a_really_long_profile_identifier_that_must_be_truncated");
    DisplayLines L; format_display(m, L);
    for (int r = 0; r < DISPLAY_ROWS; r++) CHECK(strlen(L[r]) <= (size_t)DISPLAY_COLS);
  }
}

static void test_hub_with_mocks() {
  MockLight l; MockImu i; MockTemp t; l.fail_from = 3000; l.fail_until = 7000;
  MonitorConfig mc; mc.interval_ms = 1000; mc.fault_after_failures = 3; MonitorConfig tc; tc.interval_ms = 2000;
  SensorHub h(&l, &i, &t, mc, mc, tc); HubSnapshot s;
  for (uint32_t now = 0; now < 10000; now += 500) {
    s = h.poll(now);
    if (now == 2500) CHECK(s.light_state == CH_OK && s.light_status == SS_OK);
    if (now == 3000) CHECK(s.light_state == CH_DEGRADED);
    if (now == 5000) CHECK(s.light_state == CH_DISCONNECTED && s.light_status == SS_NOT_RESPONDING);
    if (now == 7000) CHECK(s.light_state == CH_OK);
  }
  CHECK(l.reads == 10 && i.reads == 10 && t.reads == 5);                              // own intervals
  SensorHub none(nullptr, nullptr, nullptr); s = none.poll(0);
  CHECK(s.light_status == SS_TIMEOUT && s.imu_status == SS_TIMEOUT && s.temp_status == SS_TIMEOUT);   // never crashes
}

static void test_engine_error_paths_and_session() {
  Engine e; CalibrationProfile p; e.profile = p; CHECK(e.begin() == ENGINE_OK);
  e.profile.gain = 4; CHECK(e.begin() == ENGINE_PROFILE_MISMATCH);                    // profile vs sensor config
  e.profile.gain = 1; CHECK(e.begin() == ENGINE_OK);
  LightReading L; L.clear = 1000; L.red = 300; L.green = 400; L.blue = 500; ImuReading I; TempReading T; EngineOutput o;
  CHECK(e.process(0, L, I, T, o) == ENGINE_OK && o.source == SRC_SIMULATED);
  L.source = SRC_REAL; CHECK(e.process(1000, L, I, T, o) == ENGINE_SOURCE_MIX);       // REAL vs SIMULATED refused
  L.source = SRC_SIMULATED; I.source = SRC_REAL; CHECK(e.process(1000, L, I, T, o) == ENGINE_SOURCE_MIX);
  Engine f; f.profile = p; f.begin(); I = ImuReading(); L = LightReading(); L.clear = 1000; L.red = 300; L.green = 400; L.blue = 500;
  f.start_session(0);
  for (uint32_t t = 0; t <= 10000; t += 1000) { L.t_ms = t; I.t_ms = t; T.t_ms = t; f.process(t, L, I, T, o); }
  NEAR(o.dose, o.relative_response * 10.0); CHECK(o.session == SESSION_RUNNING && o.unit == UNIT_RELATIVE);
  f.reset_session(); f.process(11000, L, I, T, o); NEAR(o.dose, 0.0); CHECK(o.session == SESSION_IDLE);
}

struct RecBuzzer : BuzzerIf { bool on = false; void set(bool v) override { on = v; } };
static void test_buzzer_controller() {
  RecBuzzer b; BuzzerController c(&b);
  CHECK(c.update(1000, BUZ_LOW, true) && b.on);                      // pattern starts at beat 0
  CHECK(!c.update(1300, BUZ_LOW, true) && !b.on);
  CHECK(!c.update(1300, BUZ_LOW, false) && !b.on);                   // acknowledged -> silent
  CHECK(c.update(5000, BUZ_SENSOR_FAILURE, true) && b.on);           // new pattern restarts
  c.update(5800, BUZ_NONE, false); CHECK(!b.on);
  BuzzerController nullc(nullptr); CHECK(nullc.update(0, BUZ_LOW, true));   // tolerant of a missing buzzer
}

static void test_resource_limits() {
  std::printf("  sizeof (bytes): Engine=%zu AlertMachine=%zu DoseIntegrator=%zu CalibrationProfile=%zu CalibrationStore=%zu "
              "SensorHub=%zu DisplayLines=%zu EngineOutput=%zu\n", sizeof(Engine), sizeof(AlertMachine), sizeof(DoseIntegrator),
              sizeof(CalibrationProfile), sizeof(CalibrationStore), sizeof(SensorHub), sizeof(DisplayLines), sizeof(EngineOutput));
  CHECK(sizeof(Engine) < 1024); CHECK(sizeof(CalibrationStore) < 1024); CHECK(sizeof(AlertMachine) < 512);
}

int main() {
  std::printf("Lumenest C++ core unit tests\n");
  test_physical_allowed_matrix(); test_parse_compact(); test_store(); test_alert_priority_exhaustive();
  test_sound_patterns_by_hand(); test_display_fits_and_is_safe(); test_hub_with_mocks();
  test_engine_error_paths_and_session(); test_buzzer_controller(); test_resource_limits();
  std::printf("%s: %d checks, %d failed\n", g_fail ? "FAILED" : "PASSED", g_checks, g_fail);
  return g_fail ? 1 : 0;
}
