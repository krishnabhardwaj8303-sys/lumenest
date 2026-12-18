# Windows PowerShell: dashboard with the SIMULATED ESP32 emulator behind the hardware bridge (no board needed).
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
$py = if (Test-Path .\.venv\Scripts\python.exe) { ".\.venv\Scripts\python.exe" } else { "python" }
& $py run_dashboard.py --sensors device --device emulator @args
