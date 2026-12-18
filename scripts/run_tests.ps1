# Windows PowerShell: run all Python tests (C++ tests only if g++ is installed, e.g. via MSYS2).
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
python conformance/generate_golden.py
python -m pytest tests -q
if (Get-Command g++ -ErrorAction SilentlyContinue) {
  Push-Location firmware/tests
  g++ -std=c++17 -O1 -Wall -Wextra -Werror -I../lumenest_core/src conformance_runner.cpp -o conf.exe
  .\conf.exe ../../conformance/vectors
  g++ -std=c++17 -O1 -Wall -Wextra -Werror -I../lumenest_core/src test_core.cpp -o unit.exe
  .\unit.exe
  Pop-Location
} else {
  Write-Host "g++ not found: C++ tests skipped. The Python suite above is the primary test suite."
}
