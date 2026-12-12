# One-time setup (Windows PowerShell). Run from the project root:  .\setup.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Test-Path .venv)) { python -m venv .venv }
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
# Microsoft Edge is used if present; bundled Chromium is the fallback
.\.venv\Scripts\python.exe -m playwright install chromium
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
Push-Location frontend; npm install; npm run build; Pop-Location
Write-Host "`nSetup complete. Optional local LLM:  ollama pull qwen3-vl:4b-instruct" -ForegroundColor Green
Write-Host "Start the app with: .\start.ps1" -ForegroundColor Green
