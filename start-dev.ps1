param([switch]$Tunnel, [switch]$ResetLimits)
$repo = "C:\Users\Administrator\Documents\mutual-circle"

function Open-Window($cmd) {
  $enc = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($cmd))
  Start-Process powershell -ArgumentList '-NoExit','-EncodedCommand',$enc
}

# 1. Docker
if (-not (docker info 2>$null | Select-String "Server Version")) {
  Start-Process "C:\Program Files\Docker\Docker\Docker Desktop.exe"
  while (-not (docker info 2>$null | Select-String "Server Version")) { "waiting for docker..."; Start-Sleep 10 }
}

# 2. Postgres, wait until healthy
docker start mutual-circle-postgres-1 | Out-Null
do { Start-Sleep 3; $h = docker inspect --format '{{.State.Health.Status}}' mutual-circle-postgres-1 } until ($h -eq "healthy")
"postgres healthy"

if ($ResetLimits) {
  Set-Location $repo
  docker compose exec postgres psql -U mtc -d mtc_main -c "DELETE FROM phone_code_limits;" -c "DELETE FROM rate_counters;"
}

# 3. Free port 8000
Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }

# 4. Backend
Open-Window "cd '$repo\backend'; .\.venv\Scripts\Activate.ps1; Remove-Item Env:DATABASE_URL_MAIN -ErrorAction SilentlyContinue; `$env:PYTHONPATH = 'src'; uvicorn mtc.main:app --host 127.0.0.1 --port 8000"
Start-Sleep 8

# 5. Console and mobile web app
Open-Window "cd '$repo\console'; npm run dev"
Open-Window "cd C:\dev\mobile; flutter run -d chrome --web-port 5000 --dart-define=USE_MOCK=false --dart-define=API_BASE_URL=http://localhost:8000"

# 6. Optional tunnel (for Africa's Talking callbacks)
if ($Tunnel) { Open-Window "cloudflared tunnel --protocol http2 --url http://127.0.0.1:8000" }

"started. Check http://localhost:8000/health"
