# Windows PowerShell: real-browser UI tests (optional). Needs Node.js and Google Chrome or Microsoft Edge.
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..\ui_tests")
if (-not $env:CHROME_PATH) {
  foreach ($p in @("C:\Program Files\Google\Chrome\Application\chrome.exe", "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")) {
    if (Test-Path $p) { $env:CHROME_PATH = $p; break }
  }
}
if (-not $env:CHROME_PATH) { throw "Set CHROME_PATH to chrome.exe or msedge.exe" }
npm install --omit=optional
node run_ui_tests.mjs
