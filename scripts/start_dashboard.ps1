# Windows PowerShell: start the Lumenest dashboard with the built-in simulator (no hardware needed).
#   powershell -ExecutionPolicy Bypass -File scripts\start_dashboard.ps1
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
python run_dashboard.py @args      # opens http://127.0.0.1:8765/ ; Ctrl+C stops it
