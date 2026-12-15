# End-to-end check against a private, throwaway database and backend.
# The steps are in integration_test.py, shared with integration-test.sh.
$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $python)) { $python = "python" }
$env:PYTHONUTF8 = "1"
& $python (Join-Path $PSScriptRoot "integration_test.py")
exit $LASTEXITCODE
