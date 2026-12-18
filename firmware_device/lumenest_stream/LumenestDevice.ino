// Lumenest device firmware: streams raw sensor frames (LUMENEST/1) to the PC. UNTESTED ON HARDWARE.
// ---------------------------------------------------------------------------------------------------------------
// The PC runs the (tested) Python engine on these raw frames. All frames say src="REAL": this firmware reads real
// sensors only; a PC backend started with --source simulated refuses it, and a REAL backend refuses simulated frames.
// Build: Arduino IDE / arduino-cli, board "ESP32 Dev Module", libraries: Adafruit SSD1306 (not used here but required by
//        the shared driver header), Adafruit GFX, and the lumenest core library (firmware/lumenest_core).
//        Copy firmware/hardware/lumenest_drivers.h and board_config.h next to this sketch (scripts/build_device_sketch.sh).
// Optional WiFi: define LUMENEST_WIFI and create wifi_secrets.h from wifi_secrets.h.example. Then the same lines are served
//        over TCP port 8266 and as REST (GET /api/health, GET /api/raw, POST /api/cmd).
// Wiring/pins/addresses: see board_config.h (VERIFY items) and docs/HARDWARE_CONNECTION.md.
// ---------------------------------------------------------------------------------------------------------------
#include <lumenest.h>
#include "lumenest_drivers.h"
#include "lumenest_proto.h"
#ifdef LUMENEST_WIFI
#include <WiFi.h>
#include <WebServer.h>
#include "wifi_secrets.h"
#endif
using namespace lumenest;
using namespace lumenest_stream;

static const char* FW = "lumenest-device/0.6";
static const char* BOARD = "MYOSA-ESP32";
static const char* SRC = "REAL";

Apds9960Driver light; Mpu6050Driver imu; Si7021Driver temp;
bool light_ok = false, imu_ok = false, temp_ok = false;
uint32_t interval_ms = 1000, seq = 0, last_ms = 0;
char out[LS_MAX_LINE]; char last_frame[LS_MAX_LINE]; char rx[LS_MAX_LINE]; size_t rxn = 0;
#ifdef LUMENEST_WIFI
WiFiServer tcp(8266); WiFiClient tcp_client; WebServer http(80);
#endif

static void emit(const char* line) {
  Serial.println(line);
#ifdef LUMENEST_WIFI
  if (tcp_client && tcp_client.connected()) tcp_client.println(line);
#endif
}

static void send_hello() {
  if (build_hello(out, sizeof out, FW, BOARD, SRC, interval_ms, light_ok, imu_ok, temp_ok) > 0) emit(out);
}

static void handle_command(const char* line) {
  Command c = parse_command(line);
  switch (c.kind) {
    case CMD_HELLO: send_hello(); break;
    case CMD_PING: if (build_pong(out, sizeof out, millis()) > 0) emit(out); break;
    case CMD_CONFIG: interval_ms = c.interval_ms; break;
    case CMD_BAD: if (build_error(out, sizeof out, "bad_cmd", "unrecognised or out-of-range command") > 0) emit(out); break;
    default: break;                                   // bad CRC: ignored silently (line noise)
  }
}

#ifdef LUMENEST_WIFI
static void http_cmd() { handle_command(http.arg("plain").c_str()); http.send(200, "text/plain", "ok"); }
static void http_raw() { http.send(200, "text/plain", last_frame); }
static void http_health() { if (build_hello(out, sizeof out, FW, BOARD, SRC, interval_ms, light_ok, imu_ok, temp_ok) > 0) http.send(200, "text/plain", out); }
#endif

void setup() {
  Serial.begin(115200);
  Wire.begin(LUMENEST_I2C_SDA, LUMENEST_I2C_SCL); Wire.setClock(LUMENEST_I2C_CLOCK_HZ);
  light_ok = light.begin() && light.configure(1, 219);     // gain x1, ATIME 219 = 102.9 ms: must match the PC profile
  imu_ok = imu.begin(); temp_ok = temp.begin();
#ifdef LUMENEST_WIFI
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  tcp.begin(); http.on("/api/cmd", HTTP_POST, http_cmd); http.on("/api/raw", HTTP_GET, http_raw); http.on("/api/health", HTTP_GET, http_health); http.begin();
#endif
  last_frame[0] = 0;
  send_hello();
}

void loop() {
  while (Serial.available()) {                              // line-buffered command input
    char ch = (char)Serial.read();
    if (ch == '\n') { rx[rxn] = 0; if (rxn) handle_command(rx); rxn = 0; }
    else if (rxn < sizeof rx - 1) rx[rxn++] = ch;
    else rxn = 0;                                           // over-long garbage line: drop it
  }
#ifdef LUMENEST_WIFI
  if (!tcp_client || !tcp_client.connected()) { WiFiClient c = tcp.available(); if (c) { tcp_client = c; } }
  http.handleClient();
#endif
  uint32_t now = millis();
  if (now - last_ms < interval_ms) return;
  last_ms = now;
  LightReading L; ImuReading I; TempReading T;
  if (light_ok) L = light.read(now); else { L.status = SS_NOT_RESPONDING; L.t_ms = now; }
  if (imu_ok) I = imu.read(now); else { I.status = SS_NOT_RESPONDING; I.t_ms = now; }
  if (temp_ok) T = temp.read(now); else { T.status = SS_NOT_RESPONDING; T.t_ms = now; }
  if (build_data(out, sizeof out, seq++, now, SRC, L, I, T) > 0) { strcpy(last_frame, out); emit(out); }
}
