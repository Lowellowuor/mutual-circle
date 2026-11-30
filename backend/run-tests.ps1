# === docker auto-start ===
$ErrorActionPreference = "SilentlyContinue"
docker info 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Docker engine down - launching Docker Desktop..."
    Start-Process "C:\Program Files\Docker\Docker\Docker Desktop.exe"
    $deadline = (Get-Date).AddSeconds(180)
    while ((Get-Date) -lt $deadline) {
        docker info 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) { break }
        Start-Sleep -Seconds 3
    }
    if ($LASTEXITCODE -ne 0) { Write-Host "ERROR: Docker did not start in 180s"; exit 1 }
    Write-Host "Docker engine up"
}
docker ps --filter name=mtc-test-db --format "{{.Names}}" 2>$null | Select-String -Quiet "mtc-test-db"
if (-not $?) {
    Write-Host "mtc-test-db not running - starting..."
    docker start mtc-test-db 2>$null | Out-Null
    if ($LASTEXITCODE -ne 0) { Write-Host "ERROR: mtc-test-db missing. Recreate it."; exit 1 }
    Start-Sleep -Seconds 5
    Write-Host "mtc-test-db started"
}
$ErrorActionPreference = "Continue"
# === end docker auto-start ===

# Source this before running pytest locally:
#   . .\run-tests.ps1
$env:PYTHONPATH = "src"
$env:ENVIRONMENT = "development"
$env:DATABASE_URL_MAIN = "postgresql://mtc_ci:mtc_ci_password@localhost:5432/mtc_ci"
$env:MESSAGING_ENCRYPTION_KEY = "ci-dummy-messaging-key-not-for-prod-0000"
$env:JWT_SECRET = "ci-dummy-jwt-secret-not-for-production-0000"
$env:LEDGER_HMAC_KEY = "ci-dummy-ledger-hmac-key-not-for-prod-0000"
$env:TOKEN_HMAC_KEY_CURRENT = "ci-dummy-token-hmac-key-not-for-prod-0000"
$env:PARTNER_HMAC_KEY = "ci-dummy-partner-hmac-key-not-for-prod-000"
$env:STAFF_ENROL_ID = "ENROL-04"
$env:STAFF_ENROL_PIN_HASH = '$2b$12$8HFMUTxWJ/f.HdEB5WY9C.YaGuNWjxAefDWhR.UAmeklNDCoxpWhO'
$env:STAFF_FULF_ID = "FULF-08"
$env:STAFF_FULF_PIN_HASH = '$2b$12$SC7SZ7Le48uTOwfAYWpPxu/YSIhgjodpa5eIxEFz7Q0.vGovVWFZa'
$env:STAFF_AUDIT_ID = "AUDIT-02"
$env:STAFF_AUDIT_PIN_HASH = '$2b$12$WUnfFZS4BgXKEYyacQ.aZ.q82qZUxOu9O9UAYpv7aCY4a/2ZZv.iC'
$env:DB_COMMAND_TIMEOUT = "30"
