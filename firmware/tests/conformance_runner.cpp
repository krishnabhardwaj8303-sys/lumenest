// Reads the golden vectors produced by conformance/generate_golden.py (Python reference core)
// and checks that the C++ core produces the same outputs.
// Build:  g++ -std=c++17 -O1 -Wall -Wextra -I../lumenest_core/src conformance_runner.cpp -o conformance_runner
// Run:    ./conformance_runner ../../conformance/vectors
#include <cstdio>
#include <cstdlib>
#include <cmath>
#include <cstring>
#include <fstream>
#include <string>
#include <vector>
#include <map>
#include "lumenest.h"

using namespace lumenest;
typedef std::vector<std::string> Row;

static std::string g_dir;
static int g_total_fail = 0;

static Row split(const std::string& s, char d = ',') {
  Row r; std::string cur;
  for (char c : s) { if (c == d) { r.push_back(cur); cur.clear(); } else cur += c; }
  r.push_back(cur); return r;
}
static std::vector<std::string> read_lines(const std::string& name) {
  std::ifstream f(g_dir + "/" + name);
  if (!f) { std::printf("FATAL: cannot open %s/%s\n", g_dir.c_str(), name.c_str()); std::exit(2); }
  std::vector<std::string> v; std::string l;
  while (std::getline(f, l)) { if (!l.empty() && l.back() == '\r') l.pop_back(); v.push_back(l); }
  return v;
}
static std::vector<Row> read_rows(const std::string& name, std::vector<std::string>* directives = nullptr) {
  std::vector<Row> rows;
  for (auto& l : read_lines(name)) {
    if (l.empty() || l[0] == '#') continue;
    if (l[0] == '@') { if (directives) directives->push_back(l.substr(1)); continue; }
    rows.push_back(split(l));
  }
  return rows;
}
static std::string read_text(const std::string& name) {
  std::string s; for (auto& l : read_lines(name)) s += l + "\n"; return s;
}
static double D(const Row& r, size_t i) { return std::strtod(r.at(i).c_str(), nullptr); }
static long I(const Row& r, size_t i) { return std::strtol(r.at(i).c_str(), nullptr, 10); }

struct Checker {
  const char* name; int rows = 0, checks = 0, fails = 0;
  explicit Checker(const char* n) : name(n) {}
  void fail(const char* what, int row, double got, double want) {
    fails++; if (fails <= 5) std::printf("  MISMATCH %s row %d %s: C++=%.17g golden=%.17g\n", name, row, what, got, want);
  }
  void eq(const char* what, int row, long got, long want) { checks++; if (got != want) fail(what, row, (double)got, (double)want); }
  void near(const char* what, int row, double got, double want) {
    checks++;
    if (std::isnan(want) || std::isnan(got)) { if (std::isnan(want) != std::isnan(got)) fail(what, row, got, want); return; }
    if (std::isinf(want) || std::isinf(got)) { if (got != want) fail(what, row, got, want); return; }
    double tol = 1e-9 * (std::fabs(want) > 1.0 ? std::fabs(want) : 1.0);
    if (std::fabs(got - want) > tol) fail(what, row, got, want);
  }
  void str(const char* what, int row, const std::string& got, const std::string& want) {
    checks++; if (got != want) { fails++; if (fails <= 5) std::printf("  MISMATCH %s row %d %s:\n    C++   =[%s]\n    golden=[%s]\n", name, row, what, got.c_str(), want.c_str()); }
  }
  void done() { std::printf("%-26s rows=%-5d checks=%-7d %s\n", name, rows, checks, fails ? "FAIL" : "PASS"); g_total_fail += fails; }
};

static std::string join_lines(const DisplayLines L) {
  std::string s; for (int i = 0; i < DISPLAY_ROWS; i++) { if (i) s += "|"; s += L[i]; } return s;
}

static void t_validation() {
  Checker c("validation");
  int n = 0;
  for (auto& r : read_rows("validation.csv")) {
    n++; LightReading x; x.status = I(r, 0); x.clear = D(r, 1); x.red = D(r, 2); x.green = D(r, 3); x.blue = D(r, 4);
    x.gain_x = I(r, 5); x.atime = I(r, 6); x.ambient_clear = D(r, 7);
    ValidationConfig cfg; cfg.gain_x = I(r, 8); cfg.atime = I(r, 9); cfg.sat_fraction = D(r, 10);
    cfg.min_clear_ratio = D(r, 11); cfg.ambient_fraction_max = D(r, 12); cfg.bg_enabled = I(r, 13) != 0;
    cfg.bg_min = D(r, 14); cfg.bg_max = D(r, 15); cfg.bg_min_green_counts = D(r, 16);
    ValidationResult v = validate_light_sample(x, cfg);
    c.eq("validity", n, v.validity, I(r, 17)); c.eq("reasons", n, v.reasons, I(r, 18));
  }
  c.rows = n; c.done();
}

static void t_tilt() {
  Checker c("tilt"); int n = 0; long cur = -1; TiltValidator v;
  for (auto& r : read_rows("tilt.csv")) {
    n++; if (I(r, 0) != cur) { cur = I(r, 0); v = TiltValidator(); }
    v.cfg.max_tilt_deg = D(r, 5); v.cfg.hysteresis_deg = D(r, 6); v.cfg.mag_min_g = D(r, 7);
    v.cfg.mag_max_g = D(r, 8); v.cfg.up_sign = (int8_t)I(r, 9);
    TiltResult t = v.update(I(r, 1), D(r, 2), D(r, 3), D(r, 4));
    c.eq("state", n, t.state, I(r, 10)); c.near("tilt", n, t.tilt_deg, D(r, 11));
    c.near("pitch", n, t.pitch_deg, D(r, 12)); c.near("roll", n, t.roll_deg, D(r, 13)); c.near("mag", n, t.mag_g, D(r, 14));
  }
  c.rows = n; c.done();
}

static std::map<std::string, CalibrationProfile> load_profiles(bool& ok) {
  std::map<std::string, CalibrationProfile> m; ok = true;
  for (const char* k : {"relative", "physical", "comp", "unvalidated"}) {
    CalibrationProfile p;
    if (!parse_compact(read_text(std::string("profile_") + k + ".txt").c_str(), p)) { std::printf("  cannot parse profile %s\n", k); ok = false; }
    m[k] = p;
  }
  return m;
}

static void t_calibration() {
  Checker c("calibration"); int n = 0; bool ok; auto P = load_profiles(ok);
  if (!ok) c.fails++;
  for (auto& r : read_rows("calibration.csv")) {
    n++; const CalibrationProfile& p = P[r[0]];
    real_t rel = relative_response(D(r, 1), I(r, 2), I(r, 3));
    uint8_t unit; real_t v = apply_calibration(p, rel, unit);
    c.near("rel", n, rel, D(r, 5)); c.near("value", n, v, D(r, 6)); c.eq("unit", n, unit, I(r, 7));
    c.eq("physical", n, p.physical_allowed(), I(r, 8)); c.eq("channel", n, p.channel, I(r, 4));
  }
  c.rows = n; c.done();
}

static void t_compensation() {
  Checker c("compensation"); int n = 0; bool ok; auto P = load_profiles(ok);
  for (auto& r : read_rows("compensation.csv")) {
    n++; CompensationSwitches sw; sw.tilt_enabled = I(r, 1); sw.temp_enabled = I(r, 2);
    CompensationResult o = apply_compensation(D(r, 3), P[r[0]], sw, I(r, 4), D(r, 5), I(r, 6) != 0, D(r, 7));
    c.near("value", n, o.value, D(r, 8)); c.eq("tilt_status", n, o.tilt_status, I(r, 9));
    c.eq("temp_status", n, o.temp_status, I(r, 10)); c.near("tilt_f", n, o.tilt_factor, D(r, 11)); c.near("temp_f", n, o.temp_factor, D(r, 12));
  }
  c.rows = n; c.done();
}

static void t_dose() {
  Checker c("dose"); int n = 0; long cur = -1; DoseIntegrator d;
  for (auto& r : read_rows("dose.csv")) {
    n++; if (I(r, 0) != cur) { cur = I(r, 0); d = DoseIntegrator(); }
    d.cfg.max_gap_ms = (uint32_t)I(r, 6);
    char cmd = r[1][0]; long res = -1; uint32_t t = (uint32_t)std::strtoul(r[2].c_str(), nullptr, 10);
    if (cmd == 'S') d.start(t); else if (cmd == 'P') d.stop(); else if (cmd == 'R') d.reset();
    else res = d.add_sample(t, D(r, 3), I(r, 4) != 0, (uint8_t)I(r, 5));
    c.eq("result", n, res, I(r, 7)); c.near("dose", n, d.dose, D(r, 8)); c.near("valid_s", n, d.valid_s, D(r, 9));
    c.near("paused_s", n, d.paused_invalid_s, D(r, 10)); c.near("gap_s", n, d.gap_s, D(r, 11)); c.near("total_s", n, d.total_s, D(r, 12));
    c.eq("state", n, d.state, I(r, 13)); c.eq("unit", n, d.unit, I(r, 14)); c.eq("session", n, d.session_id, I(r, 15));
    c.eq("rej_nm", n, d.rejected_nonmonotonic, I(r, 16)); c.eq("rej_unit", n, d.rejected_unit, I(r, 17));
    c.eq("ignored", n, d.ignored, I(r, 18)); c.eq("samples", n, d.sample_count, I(r, 19));
  }
  c.rows = n; c.done();
}

static void t_alerts() {
  Checker c("alerts"); int n = 0; long cur = -1; AlertMachine m;
  auto ev = read_rows("alerts_events.csv");
  auto check_events = [&](long seq) {
    int i = 0, expect = 0;
    for (auto& e : ev) if (I(e, 0) == seq) expect++;
    c.eq("event_count", (int)seq, m.event_count(), expect);
    for (auto& e : ev) if (I(e, 0) == seq && i < m.event_count()) {
      const AlertEvent& a = m.event_at((int)I(e, 1));
      c.eq("ev_t", (int)seq, a.t_ms, I(e, 2)); c.eq("ev_kind", (int)seq, a.kind, I(e, 3));
      c.eq("ev_from", (int)seq, a.from_state, I(e, 4)); c.eq("ev_to", (int)seq, a.to_state, I(e, 5)); i++;
    }
  };
  for (auto& r : read_rows("alerts.csv")) {
    n++;
    if (I(r, 0) != cur) { if (cur >= 0) check_events(cur); cur = I(r, 0); m = AlertMachine(); }
    m.cfg.low_threshold = D(r, 9); m.cfg.low_duration_ms = (uint32_t)I(r, 10); m.cfg.low_hyst_frac = D(r, 11);
    m.cfg.recover_ms = (uint32_t)I(r, 12); m.cfg.init_ms = (uint32_t)I(r, 13);
    uint32_t t = (uint32_t)std::strtoul(r[2].c_str(), nullptr, 10); AlertOutput o; long ack = -1;
    if (r[1][0] == 'K') { ack = m.acknowledge(t); o = m.output(t); }
    else {
      AlertInput in; in.now_ms = t; in.sensor_fault = I(r, 3); in.saturated = I(r, 4); in.invalid = I(r, 5);
      in.reposition = I(r, 6); in.value_valid = I(r, 7); in.value = D(r, 8); o = m.update(in);
    }
    c.eq("state", n, o.state, I(r, 14)); c.eq("alarm", n, o.alarm_active, I(r, 15)); c.eq("pattern", n, o.pattern, I(r, 16));
    c.eq("ack", n, o.acknowledged, I(r, 17)); c.eq("low_el", n, o.low_elapsed_ms, I(r, 18)); c.eq("ack_result", n, ack, I(r, 19));
  }
  if (cur >= 0) check_events(cur);
  c.rows = n; c.done();
}

static void t_display() {
  Checker c("display"); int n = 0;
  for (auto& r : read_rows("display.csv")) {
    n++; DisplayModel m; m.alert_state = I(r, 0); m.value_valid = I(r, 1) != 0; m.value = D(r, 2); m.unit = I(r, 3);
    m.dose = D(r, 4); m.dose_unit = I(r, 5); m.tilt_state = I(r, 6); m.tilt_deg = D(r, 7); m.light_validity = I(r, 8);
    m.temp_valid = I(r, 9) != 0; m.temp_c = D(r, 10); m.low_elapsed_ms = I(r, 11); m.low_duration_ms = I(r, 12);
    m.alarm_active = I(r, 13) != 0; m.acknowledged = I(r, 14) != 0; m.session = I(r, 15); m.source = I(r, 16);
    std::strncpy(m.profile_id, r[17].c_str(), sizeof m.profile_id - 1);
    DisplayLines L; format_display(m, L);
    std::string want; for (size_t i = 18; i < r.size(); i++) { if (i > 18) want += ","; want += r[i]; }
    c.str("lines", n, join_lines(L), want);
  }
  c.rows = n; c.done();
}

static void t_buzzer() {
  Checker c("buzzer"); int n = 0;
  for (auto& r : read_rows("buzzer.csv")) {
    n++; c.eq("on", n, buzzer_is_on(I(r, 0), (uint32_t)std::strtoul(r[1].c_str(), nullptr, 10)), I(r, 2));
  }
  c.rows = n; c.done();
}

static void t_monitor() {
  Checker c("monitor"); int n = 0; long cur = -1; ChannelMonitor m;
  for (auto& r : read_rows("monitor.csv")) {
    n++;
    if (I(r, 0) != cur) { cur = I(r, 0); MonitorConfig mc; mc.interval_ms = I(r, 1); mc.fault_after_failures = I(r, 2); mc.stale_factor = I(r, 3); m = ChannelMonitor(mc); }
    uint32_t t = (uint32_t)std::strtoul(r[5].c_str(), nullptr, 10);
    if (r[4][0] == 'U') m.update(t, I(r, 6) != 0); else if (r[4][0] == 'D') m.mark_polled(t);
    c.eq("state", n, m.state(t), I(r, 7)); c.eq("due", n, m.due(t), I(r, 8)); c.eq("failures", n, m.failures, I(r, 9));
  }
  c.rows = n; c.done();
}

static void t_defaults() {
  Checker c("defaults"); int n = 0;
  ValidationConfig v; TiltConfig t; AlertConfig a; DoseConfig d; MonitorConfig m; Engine e;
  std::map<std::string, double> mine = {
    {"validation.gain_x", v.gain_x}, {"validation.atime", v.atime}, {"validation.sat_fraction", v.sat_fraction},
    {"validation.min_clear_ratio", v.min_clear_ratio}, {"validation.ambient_fraction_max", v.ambient_fraction_max},
    {"validation.bg_enabled", v.bg_enabled}, {"validation.bg_min", v.bg_min}, {"validation.bg_max", v.bg_max},
    {"validation.bg_min_green_counts", v.bg_min_green_counts},
    {"tilt.max_tilt_deg", t.max_tilt_deg}, {"tilt.hysteresis_deg", t.hysteresis_deg}, {"tilt.mag_min_g", t.mag_min_g},
    {"tilt.mag_max_g", t.mag_max_g}, {"tilt.up_sign", t.up_sign},
    {"alert.low_threshold", a.low_threshold}, {"alert.low_duration_ms", (double)a.low_duration_ms},
    {"alert.low_hyst_frac", a.low_hyst_frac}, {"alert.recover_ms", (double)a.recover_ms}, {"alert.init_ms", (double)a.init_ms},
    {"dose.max_gap_ms", (double)d.max_gap_ms}, {"monitor.interval_ms", (double)m.interval_ms},
    {"monitor.fault_after_failures", m.fault_after_failures}, {"monitor.stale_factor", m.stale_factor},
    {"engine.imu_required", e.cfg.imu_required}, {"event_capacity", EVENT_CAPACITY},
    {"physical_claim_max_error_pct", PHYSICAL_CLAIM_MAX_ERROR_PCT}, {"atime_step_ms", ATIME_STEP_MS}};
  for (auto& r : read_rows("defaults.csv")) {
    n++; auto it = mine.find(r[0]);
    if (it == mine.end()) { c.fails++; std::printf("  default %s missing in C++\n", r[0].c_str()); continue; }
    double want = r[1] == "True" ? 1 : r[1] == "False" ? 0 : std::strtod(r[1].c_str(), nullptr);
    c.near(r[0].c_str(), n, it->second, want);
  }
  c.eq("all_defaults_covered", 0, (long)mine.size(), (long)n);
  c.rows = n; c.done();
}

static void t_engine(const char* scen) {
  std::string nm = std::string("engine_") + scen; Checker c(strdup(nm.c_str())); int n = 0;
  std::vector<std::string> dir; auto rows = read_rows(nm + ".csv", &dir);
  bool ok; auto P = load_profiles(ok);
  Engine e; double thr = 1.0; std::string prof; int swt = 0, swp = 0, imu_req = 1;
  for (auto& d : dir) {
    auto kv = split(d, '=');
    if (kv[0] == "profile") prof = kv[1]; else if (kv[0] == "threshold") thr = std::strtod(kv[1].c_str(), nullptr);
    else if (kv[0] == "sw_tilt") swt = atoi(kv[1].c_str()); else if (kv[0] == "sw_temp") swp = atoi(kv[1].c_str());
    else if (kv[0] == "imu_required") imu_req = atoi(kv[1].c_str());
  }
  e.profile = P[prof]; e.cfg.alert.low_threshold = thr; e.cfg.imu_required = imu_req != 0;
  e.switches.tilt_enabled = swt; e.switches.temp_enabled = swp;
  if (e.begin() != ENGINE_OK) { c.fails++; std::printf("  engine begin() failed\n"); }
  for (auto& r : rows) {
    n++; long cmd = I(r, 0); uint32_t t = (uint32_t)std::strtoul(r[1].c_str(), nullptr, 10);
    if (cmd == 1) e.start_session(t); else if (cmd == 2) e.stop_session(); else if (cmd == 3) e.reset_session(); else if (cmd == 4) e.acknowledge(t);
    LightReading L; L.t_ms = t; L.status = I(r, 2); L.clear = D(r, 3); L.red = D(r, 4); L.green = D(r, 5); L.blue = D(r, 6);
    L.gain_x = I(r, 7); L.atime = I(r, 8); L.ambient_clear = D(r, 9);
    ImuReading Im; Im.t_ms = t; Im.status = I(r, 10); Im.ax = D(r, 11); Im.ay = D(r, 12); Im.az = D(r, 13);
    TempReading T; T.t_ms = t; T.status = I(r, 14); T.temp_c = D(r, 15);
    EngineOutput o; int8_t st = e.process(t, L, Im, T, o);
    c.eq("status", n, st, 0); if (st != 0) continue;
    c.eq("validity", n, o.validity, I(r, 16)); c.eq("reasons", n, o.reasons, I(r, 17)); c.eq("tilt_state", n, o.tilt_state, I(r, 18));
    c.near("tilt_deg", n, o.tilt_deg, D(r, 19)); c.eq("temp_valid", n, o.temp_valid, I(r, 20));
    c.near("rel", n, o.relative_response, D(r, 21)); c.near("value", n, o.value, D(r, 22)); c.eq("value_valid", n, o.value_valid, I(r, 23));
    c.eq("unit", n, o.unit, I(r, 24)); c.eq("tilt_comp", n, o.tilt_comp, I(r, 25)); c.eq("temp_comp", n, o.temp_comp, I(r, 26));
    c.near("dose", n, o.dose, D(r, 27)); c.eq("dose_unit", n, o.dose_unit, I(r, 28)); c.near("valid_s", n, o.dose_valid_s, D(r, 29));
    c.near("paused_s", n, o.dose_paused_s, D(r, 30)); c.near("gap_s", n, o.dose_gap_s, D(r, 31)); c.eq("session", n, o.session, I(r, 32));
    c.eq("alert", n, o.alert_state, I(r, 33)); c.eq("alarm", n, o.alarm_active, I(r, 34)); c.eq("pattern", n, o.pattern, I(r, 35));
    c.eq("ack", n, o.acknowledged, I(r, 36)); c.eq("low_el", n, o.low_elapsed_ms, I(r, 37));
    DisplayLines Ln; e.display_lines(o, Ln);
    std::string want; for (size_t i = 38; i < r.size(); i++) { if (i > 38) want += ","; want += r[i]; }
    c.str("display", n, join_lines(Ln), want);
  }
  c.rows = n; c.done();
}

int main(int argc, char** argv) {
  g_dir = argc > 1 ? argv[1] : "../../conformance/vectors";
  std::printf("Lumenest C++ core vs Python golden vectors (real_t = %s)\n", sizeof(real_t) == 8 ? "double" : "float");
  t_validation(); t_tilt(); t_calibration(); t_compensation(); t_dose(); t_alerts(); t_display(); t_buzzer(); t_monitor(); t_defaults();
  for (const char* s : {"basic", "comp", "comp_noimu", "physical", "unvalidated"}) t_engine(s);
  std::printf("%s (%d mismatches)\n", g_total_fail ? "CONFORMANCE FAILED" : "CONFORMANCE PASSED", g_total_fail);
  return g_total_fail ? 1 : 0;
}
