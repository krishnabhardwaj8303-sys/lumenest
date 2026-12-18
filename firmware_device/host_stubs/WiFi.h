#pragma once
#include "Arduino.h"
struct WiFiClient { bool connected() { return false; } operator bool() const { return false; } void println(const char*) {} };
struct WiFiServer { WiFiServer(int) {} void begin() {} WiFiClient available() { return WiFiClient(); } };
struct WiFiStub { void begin(const char*, const char*) {} } static WiFi;
