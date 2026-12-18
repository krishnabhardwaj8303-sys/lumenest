// Mock sensors for C++ unit tests (PC only). Not part of the device build.
#pragma once
#include "lumenest.h"
namespace lumenest {
struct MockLight : LightSensorIf {
  real_t clear = 1000, red = 300, green = 400, blue = 500;
  uint32_t fail_from = 0xFFFFFFFFu, fail_until = 0xFFFFFFFFu; int reads = 0; bool accept = true;
  bool configure(uint8_t, uint8_t) override { return accept; }
  LightReading read(uint32_t now) override {
    reads++; LightReading r; r.t_ms = now; r.clear = clear; r.red = red; r.green = green; r.blue = blue;
    if (now >= fail_from && now < fail_until) r.status = SS_NOT_RESPONDING;
    return r; }
};
struct MockImu : ImuSensorIf { int reads = 0;
  ImuReading read(uint32_t now) override { reads++; ImuReading r; r.t_ms = now; return r; } };
struct MockTemp : TempSensorIf { int reads = 0;
  TempReading read(uint32_t now) override { reads++; TempReading r; r.t_ms = now; return r; } };
}
