# Windows PowerShell: dashboard reading a REAL ESP32 over USB serial.  UNTESTED ON HARDWARE.
#   .\scripts\start_hardware.ps1 -Port COM5
param([Parameter(Mandatory = $true)][string]$Port, [int]$Baud = 115200)
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
$py = if (Test-Path .\.venv\Scripts\python.exe) { ".\.venv\Scripts\python.exe" } else { "python" }
& $py run_dashboard.py --sensors device --source real --device "serial:$Port@$Baud"
