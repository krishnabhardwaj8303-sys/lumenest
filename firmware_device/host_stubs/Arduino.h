// Host stand-in for Arduino.h, extended for the device sketch. ONLY for compile-checking on a PC: proves syntax/types, NOT behaviour.
#pragma once
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#define HIGH 1
#define LOW 0
#define OUTPUT 1
inline unsigned long millis() { return 0; }
inline void delay(unsigned long) {}
inline void pinMode(int, int) {}
inline void digitalWrite(int, int) {}
struct SerialStub { void begin(long) {} int available() { return 0; } int read() { return -1; }
  template <class T> void print(T) {} template <class T> void println(T) {} void println() {} void printf(const char*, ...) {} } static Serial;
