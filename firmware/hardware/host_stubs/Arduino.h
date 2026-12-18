// Minimal host stand-in for Arduino.h. ONLY for compile-checking hardware drivers on a PC.
// It does NOT emulate hardware, so a successful compile here proves syntax/type correctness only.
#pragma once
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#define HIGH 1
#define LOW 0
#define OUTPUT 1
inline unsigned long millis() { return 0; }
inline void delay(unsigned long) {}
inline void pinMode(int, int) {}
inline void digitalWrite(int, int) {}
struct SerialStub { void begin(long) {} template <class T> void print(T) {} template <class T> void println(T) {} void println() {}
  void printf(const char*, ...) {} } static Serial;
