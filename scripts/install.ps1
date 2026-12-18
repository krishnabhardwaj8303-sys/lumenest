# Windows PowerShell: one-time setup (virtual environment + dependencies + self-check).
#   powershell -ExecutionPolicy Bypass -File scripts\install.ps1
# Requires Python 3.10 or newer (https://www.python.org/downloads/, tick "Add python.exe to PATH").
# UNTESTED on Windows: written to the same commands that were tested on Linux (scripts/install.sh).
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
$v = & python -c "import sys; print('%d.%d' % sys.version_info[:2])"
if ([version]$v -lt [version]"3.10") { throw "Python 3.10+ is required, found $v" }
if (-not (Test-Path .venv)) { python -m venv .venv }
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
& .\.venv\Scripts\python.exe run_dashboard.py --selfcheck --port 0 --data-dir "$env:TEMP\lumenest-selfcheck"
Write-Host "`nInstalled. Start with:  .\scripts\start_dashboard.ps1   (simulator, no hardware)"
