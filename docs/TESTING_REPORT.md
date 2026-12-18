# Testing report - Phase 3 (A1-A8 + engine)

All results below come from commands actually run on the build machine (Linux, Python 3.12, g++ 13). Raw outputs are in `docs/test_evidence/`.
Nothing was run on MYOSA/ESP32 hardware. All test inputs are synthetic test inputs, not measurements.

## 1. Python suite - `python -m pytest tests -v`  ->  **201 passed, 0 failed, 0 skipped**
| Module | File | Tests |
|---|---|---|
| A1 sensor abstraction | unit/test_a1_sensors.py | 17 |
| A2 validation | unit/test_a2_validation.py | 22 |
| A3 tilt | unit/test_a3_tilt.py | 21 |
| A4 calibration | unit/test_a4_calibration.py | 22 |
| A5 compensation | unit/test_a5_compensation.py | 14 |
| A6 dose | unit/test_a6_dose.py | 17 |
| A7 alerts | unit/test_a7_alerts.py | 41 |
| A8 display/buzzer | unit/test_a8_display_buzzer.py | 13 |
| datasets (SIMULATED/REAL) | unit/test_datasets.py | 5 |
| shipped profile | unit/test_config_profiles.py | 3 |
| engine (A1-A8 chain) | integration/test_engine.py | 17 |
| conformance + static checks | conformance/test_golden.py | 9 |

Expected values in the unit tests are computed by hand (datasheet formulas, trapezoid areas, geometry). They cover normal, boundary (exactly on a limit and one step beyond), invalid-input (NaN, negative, out of range) and fault (disconnect, bus error, timeout) cases, including uint32 timestamp wrap-around.

## 2. Python <-> C++ conformance (golden vectors)
`conformance/generate_golden.py` runs the Python reference on deterministic synthetic inputs and writes the expected outputs;
`firmware/tests/conformance_runner.cpp` feeds the same inputs to the C++ core and compares (ints exactly, reals within 1e-9 relative, display text exactly).
```
validation                 rows=620   checks=1240    PASS
tilt                       rows=534   checks=2670    PASS
calibration                rows=240   checks=1200    PASS
compensation               rows=480   checks=2400    PASS
dose                       rows=643   checks=8359    PASS
alerts                     rows=584   checks=3679    PASS
display                    rows=400   checks=400     PASS
buzzer                     rows=336   checks=336     PASS
monitor                    rows=750   checks=2250    PASS
defaults                   rows=27    checks=28      PASS
engine_basic               rows=190   checks=4560    PASS
engine_comp                rows=150   checks=3600    PASS
engine_comp_noimu          rows=150   checks=3600    PASS
engine_physical            rows=130   checks=3120    PASS
engine_unvalidated         rows=60    checks=1440    PASS
CONFORMANCE PASSED (0 mismatches)
```
Honest scope: the vectors are produced by the Python code, so they prove the two implementations *agree*, not that either is *right*; correctness is what the hand-computed unit tests check.
Coverage is asserted in `test_golden.py`: all 7 alert states, all 5 validity codes and all 7 reason bits, all 4 tilt states, all dose result codes, both units, all buzzer patterns appear in the vectors. Build used `-Wall -Wextra -Werror`.

## 3. C++ unit tests (`firmware/tests/test_core.cpp`)
```
PASSED: 24088 checks, 0 failed
```
Covers what golden vectors cannot: the full physical-units permission matrix, compact-profile parser error paths, the 4-slot profile store, exhaustive 16-combination alert priority, buzzer timing by hand, display never overflowing 21 characters (3000 random models), sensor hub with mocks, engine error paths (profile mismatch, REAL/SIMULATED mixing), buzzer controller, static RAM sizes.

## 4. Are the tests able to fail? Mutation check (`scripts/mutation_check.sh`)
25 deliberate bugs were injected one at a time into a copy of the C++ core (changed defaults, swapped alert priority, `<=` vs `<` boundaries, flipped sign, dropped validation flag, ...). Result: **detected=25 missed=0**.
This check found two real gaps during development, both fixed: C++ config defaults were not cross-checked against Python (now `defaults.csv`), and the default saturation/ambient/tilt thresholds were not exercised by engine scenarios (now boundary-band samples). It also exposed a buffer overflow in a test (a 24-byte profile-id field), which led to the safe `DisplayModel::set_profile_id()` setter.
A Python-side mutation run was not performed.

## 5. Static rule check
`test_cpp_core_uses_no_heap_exceptions_or_stl` scans `firmware/lumenest_core/src` for `new`, `malloc`, `throw`, `std::`, STL headers, Arduino `String`: none present.

## 6. Hardware code
`firmware/hardware/lumenest_drivers.h` and `examples/Bringup/Bringup.ino` compile (syntax/type check, `-Wall -Wextra`) against minimal host stubs: **driver+sketch compile-check (host stubs, syntax only): OK**.
This does not test I2C behaviour. **UNTESTED ON HARDWARE** items: all four sensor drivers, OLED driver, GPIO buzzer, pin/address defaults (`board_config.h`), the MYOSA actuator board (not implemented: `begin()` returns false), real timing, flash size and CPU load on the ESP32.

## 7. Known limitations / not done
* The Arduino toolchain was not available, so the sketch was not compiled for the ESP32 target; only against host stubs.
* Float build (`LUMENEST_USE_FLOAT`) is not verified; default is double.
* Default thresholds (tilt 10 deg, saturation 98 %, ambient 20 %, ...) are provisional placeholders, not tuned values.
* No dashboard, no E1/E2/E3 analysis, no full simulator, no fixture controller yet (Phases 4-7).
* Windows-specific behaviour was not tested here (tests were run on Linux); the Python code is platform independent and the PowerShell script is untested.
* `LICENSE` is an MIT placeholder; choose the licence your team wants.
