# Start ANS Sentinel. Default: single process serving the built dashboard + API on http://127.0.0.1:8000
#   .\start.ps1          production-style (uses frontend\dist)
#   .\start.ps1 -Dev     API on :8000 + Vite dev server on :5173 (hot reload)
param([switch]$Dev)
Set-Location $PSScriptRoot
if ($Dev) {
    Start-Process -WindowStyle Minimized -FilePath ".\.venv\Scripts\python.exe" -ArgumentList "-m","uvicorn","app.main:app","--host","127.0.0.1","--port","8000" -WorkingDirectory "$PSScriptRoot\backend"
    Push-Location frontend; npm run dev -- --host 127.0.0.1; Pop-Location
} else {
    if (-not (Test-Path frontend\dist\index.html)) { Push-Location frontend; npm run build; Pop-Location }
    Write-Host "ANS Sentinel running at http://127.0.0.1:8000" -ForegroundColor Green
    Push-Location backend
    ..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
    Pop-Location
}
