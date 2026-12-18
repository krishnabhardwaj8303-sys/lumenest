#pragma once
#include <stdint.h>
#define SSD1306_SWITCHCAPVCC 2
#define SSD1306_WHITE 1
class TwoWire;
class Adafruit_SSD1306 { public:
  Adafruit_SSD1306(int, int, TwoWire*, int = -1) {} bool begin(uint8_t, uint8_t) { return true; }
  void clearDisplay() {} void setTextSize(int) {} void setTextColor(int) {} void setCursor(int, int) {} void print(const char*) {} void display() {} };
