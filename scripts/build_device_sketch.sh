#!/usr/bin/env bash
# Copies the shared driver headers next to the device sketch (Arduino IDE needs them in the sketch folder).
set -e; cd "$(dirname "$0")/.."
cp firmware/hardware/lumenest_drivers.h firmware/hardware/board_config.h firmware_device/lumenest_stream/
echo "copied. Open firmware_device/lumenest_stream/LumenestDevice.ino in the Arduino IDE (see docs/HARDWARE_CONNECTION.md)."
