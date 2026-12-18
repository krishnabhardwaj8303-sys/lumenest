// LUMENEST/1 wire protocol, device side. Pure C++ (no Arduino dependency): builds/parses lines exactly as
// core_python/lumenest_hw/protocol.py does. The PC test-suite compiles this file and checks every line it produces with
// the Python parser (tests/hardware/test_firmware_protocol.py), so the WIRE FORMAT is verified; the Arduino code that
// calls it (LumenestDevice.ino) is UNTESTED ON HARDWARE.
// No heap, no exceptions, fixed buffers.
#pragma once
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <math.h>
#include "lumenest.h"

namespace lumenest_stream {
using namespace lumenest;

static const size_t LS_MAX_LINE = 512;

inline uint32_t crc32(const char* s, size_t n) {            // CRC-32/zlib (poly 0xEDB88320), bitwise: tiny, no table
  uint32_t c = 0xFFFFFFFFu;
  for (size_t i = 0; i < n; i++) {
    c ^= (uint8_t)s[i];
    for (int k = 0; k < 8; k++) c = (c >> 1) ^ (0xEDB88320u & (0u - (c & 1u)));
  }
  return ~c;
}

// buf holds the JSON body WITHOUT its closing '}' (length body_len). Appends ,"crc":"xxxxxxxx"} . Returns total length or -1.
inline int seal(char* buf, size_t cap, size_t body_len) {
  if (body_len + 20 > cap) return -1;
  uint32_t c = crc32(buf, body_len);
  int n = snprintf(buf + body_len, cap - body_len, ",\"crc\":\"%08lx\"}", (unsigned long)c);
  return (n < 0 || (size_t)n >= cap - body_len) ? -1 : (int)(body_len + (size_t)n);
}

inline const char* status_name(uint8_t st) {
  switch (st) { case SS_OK: return "OK"; case SS_NOT_RESPONDING: return "NOT_RESPONDING"; case SS_BUS_ERROR: return "BUS_ERROR"; default: return "TIMEOUT"; }
}
inline bool finite3(double a, double b, double c) { return isfinite(a) && isfinite(b) && isfinite(c); }

inline int build_hello(char* buf, size_t cap, const char* fw, const char* board, const char* src, uint32_t interval_ms, bool l, bool i, bool t) {
  int n = snprintf(buf, cap, "{\"t\":\"hello\",\"proto\":1,\"fw\":\"%s\",\"board\":\"%s\",\"src\":\"%s\",\"interval_ms\":%lu,\"sensors\":{\"light\":%d,\"imu\":%d,\"temp\":%d}",
                   fw, board, src, (unsigned long)interval_ms, l ? 1 : 0, i ? 1 : 0, t ? 1 : 0);
  return (n < 0 || (size_t)n >= cap) ? -1 : seal(buf, cap, (size_t)n);
}

inline int build_pong(char* buf, size_t cap, uint32_t ms) {
  int n = snprintf(buf, cap, "{\"t\":\"pong\",\"ms\":%lu", (unsigned long)ms);
  return (n < 0 || (size_t)n >= cap) ? -1 : seal(buf, cap, (size_t)n);
}

inline int build_error(char* buf, size_t cap, const char* code, const char* msg) {
  int n = snprintf(buf, cap, "{\"t\":\"err\",\"code\":\"%s\",\"msg\":\"%s\"", code, msg);
  return (n < 0 || (size_t)n >= cap) ? -1 : seal(buf, cap, (size_t)n);
}

// A sensor reading with an OK status but a non-finite value is reported as BUS_ERROR (never put NaN on the wire).
inline int build_data(char* buf, size_t cap, uint32_t seq, uint32_t ms, const char* src,
                      const LightReading& L, const ImuReading& I, const TempReading& T) {
  size_t pos = 0; int n;
  n = snprintf(buf, cap, "{\"t\":\"data\",\"seq\":%lu,\"ms\":%lu,\"src\":\"%s\"", (unsigned long)seq, (unsigned long)ms, src);
  if (n < 0 || (size_t)n >= cap) return -1;
  pos = (size_t)n;
  uint8_t ls = L.status;
  if (ls == SS_OK && !(finite3(L.clear, L.red, L.green) && isfinite(L.blue) && isfinite(L.ambient_clear))) ls = SS_BUS_ERROR;
  if (ls == SS_OK)
    n = snprintf(buf + pos, cap - pos, ",\"light\":{\"status\":\"OK\",\"clear\":%.0f,\"red\":%.0f,\"green\":%.0f,\"blue\":%.0f,\"gain\":%u,\"atime\":%u,\"amb\":%.1f}",
                 (double)L.clear, (double)L.red, (double)L.green, (double)L.blue, (unsigned)L.gain_x, (unsigned)L.atime, (double)L.ambient_clear);
  else
    n = snprintf(buf + pos, cap - pos, ",\"light\":{\"status\":\"%s\"}", status_name(ls));
  if (n < 0 || pos + (size_t)n >= cap) return -1;
  pos += (size_t)n;
  uint8_t is = I.status;
  if (is == SS_OK && !finite3(I.ax, I.ay, I.az)) is = SS_BUS_ERROR;
  if (is == SS_OK) n = snprintf(buf + pos, cap - pos, ",\"imu\":{\"status\":\"OK\",\"ax\":%.5f,\"ay\":%.5f,\"az\":%.5f}", (double)I.ax, (double)I.ay, (double)I.az);
  else n = snprintf(buf + pos, cap - pos, ",\"imu\":{\"status\":\"%s\"}", status_name(is));
  if (n < 0 || pos + (size_t)n >= cap) return -1;
  pos += (size_t)n;
  uint8_t ts = T.status;
  if (ts == SS_OK && !isfinite(T.temp_c)) ts = SS_BUS_ERROR;
  if (ts == SS_OK) n = snprintf(buf + pos, cap - pos, ",\"temp\":{\"status\":\"OK\",\"c\":%.3f}", (double)T.temp_c);
  else n = snprintf(buf + pos, cap - pos, ",\"temp\":{\"status\":\"%s\"}", status_name(ts));
  if (n < 0 || pos + (size_t)n >= cap) return -1;
  pos += (size_t)n;
  return seal(buf, cap, pos);
}

// ---------------------------------------------------------------- commands (PC -> device)
enum CmdKind { CMD_NONE = 0, CMD_HELLO = 1, CMD_PING = 2, CMD_CONFIG = 3, CMD_BAD_CRC = 4, CMD_BAD = 5 };
struct Command { CmdKind kind = CMD_NONE; uint32_t interval_ms = 0; };

// Verifies the CRC suffix, then looks for "t":"cmd" and the command name. Returns the kind (CMD_BAD_CRC / CMD_BAD on failure).
inline Command parse_command(const char* line) {
  Command c; size_t n = strlen(line);
  while (n && (line[n - 1] == '\n' || line[n - 1] == '\r')) n--;
  static const char marker[] = ",\"crc\":\"";
  const size_t mlen = sizeof(marker) - 1;
  if (n < mlen + 10 || n > LS_MAX_LINE) { c.kind = CMD_BAD; return c; }
  size_t i = n - (mlen + 10);
  if (memcmp(line + i, marker, mlen) != 0 || line[n - 2] != '"' || line[n - 1] != '}') { c.kind = CMD_BAD_CRC; return c; }
  char hex[9]; memcpy(hex, line + i + mlen, 8); hex[8] = 0;
  char* end = nullptr; unsigned long got = strtoul(hex, &end, 16);
  if (*end != 0 || (uint32_t)got != crc32(line, i)) { c.kind = CMD_BAD_CRC; return c; }
  char body[LS_MAX_LINE + 1]; memcpy(body, line, i); body[i] = 0;
  if (!strstr(body, "\"t\":\"cmd\"")) { c.kind = CMD_BAD; return c; }
  if (strstr(body, "\"cmd\":\"hello\"")) c.kind = CMD_HELLO;
  else if (strstr(body, "\"cmd\":\"ping\"")) c.kind = CMD_PING;
  else if (strstr(body, "\"cmd\":\"config\"")) {
    const char* p = strstr(body, "\"interval_ms\":");
    if (!p) { c.kind = CMD_BAD; return c; }
    char* e2 = nullptr; long v = strtol(p + 14, &e2, 10);
    if (e2 == p + 14 || v < 250 || v > 10000) { c.kind = CMD_BAD; return c; }
    c.kind = CMD_CONFIG; c.interval_ms = (uint32_t)v;
  } else c.kind = CMD_BAD;
  return c;
}
}  // namespace lumenest_stream
