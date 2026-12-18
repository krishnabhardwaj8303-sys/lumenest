#!/usr/bin/env bash
# Syntax/type check of the device sketch against HOST STUBS (no Arduino toolchain needed). Proves it compiles, nothing more.
set -e; cd "$(dirname "$0")"; T=$(mktemp -d)
cp lumenest_stream/LumenestDevice.ino "$T/sketch.cpp"; cp lumenest_stream/lumenest_proto.h "$T/"
cp ../firmware/hardware/lumenest_drivers.h ../firmware/hardware/board_config.h "$T/"
printf '#define WIFI_SSID "x"\n#define WIFI_PASSWORD "y"\n' > "$T/wifi_secrets.h"
for FLAGS in "" "-DLUMENEST_WIFI"; do
  g++ -std=c++17 -fsyntax-only -Wall -Wextra -DARDUINO=1 $FLAGS -I"$T" -Ihost_stubs -I../firmware/hardware/host_stubs -I../firmware/lumenest_core/src "$T/sketch.cpp" -include Arduino.h \
    2> "$T/err.txt" || { cat "$T/err.txt"; exit 1; }
  echo "device sketch compile-check (host stubs, syntax/type only) ${FLAGS:-serial-only}: OK"
done
