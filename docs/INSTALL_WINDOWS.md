# Installing Lumenest on Windows

1. Install **Python 3.10 or newer** from https://www.python.org/downloads/ (tick *Add python.exe to PATH*). Check: `python --version`.
2. Unzip `LUMENEST_PHASE8_FINAL.zip`. Open PowerShell in the folder (Shift + right-click -> *Open PowerShell window here*).
3. First time only: `powershell -ExecutionPolicy Bypass -File scripts\install.ps1`. It creates `.venv`, installs `pytest` and `pyserial`, and runs the self-check
   (`SELF-CHECK: PASS` is the expected last line; `WARN` is acceptable, `FAIL` is not).
4. Start: `.\scripts\start_dashboard.ps1` (simulator) and open http://127.0.0.1:8765/ . Stop with Ctrl+C. Other port: `.\scripts\start_dashboard.ps1 --port 8766`.
5. Emulated board (no hardware): `.\scripts\start_emulator.ps1`, then open the **Hardware** tab.
6. Real board: see `docs/HARDWARE_CONNECTION.md`, then `.\scripts\start_hardware.ps1 -Port COM5`.
7. Tests: `.\.venv\Scripts\python.exe -m pytest tests -q`. (C++ tests need g++, e.g. MSYS2; browser tests need Node.js + Chrome/Edge: `scripts\run_ui_tests.ps1`.)

If PowerShell refuses to run a script, use the `-ExecutionPolicy Bypass -File ...` form shown above. The firewall prompt does not appear because the
server only listens on 127.0.0.1. The PowerShell scripts were **not run on Windows** by the developer (see README).
