# One-command setup and launch for the Disruption Recovery Orchestrator (Windows PowerShell).
#   .\run.ps1          install (first run), build the UI, start on http://127.0.0.1:8000
#   .\run.ps1 -Dev     start API (8000) plus Vite dev server with hot reload (5173)
#   .\run.ps1 -Test    install, then run the pytest suite and the end-to-end demo check
param([switch]$Dev, [switch]$Test, [int]$Port = 8000)
$ErrorActionPreference = "Continue"   # npm writes warnings to stderr; failures are checked via exit codes
$root = $PSScriptRoot
$backend = Join-Path $root "backend"
$frontend = Join-Path $root "frontend"
$venvPy = Join-Path $backend ".venv\Scripts\python.exe"

if (-not (Test-Path $venvPy)) {
  $py = $null
  foreach ($c in @("python", "py")) { if (Get-Command $c -ErrorAction SilentlyContinue) { $py = $c; break } }
  if (-not $py -and (Test-Path (Join-Path $root ".pyrt\tools\python.exe"))) { $py = Join-Path $root ".pyrt\tools\python.exe" }
  if (-not $py) { throw "Python 3.10+ not found. Install it from python.org and re-run." }
  Write-Host "Creating virtual environment..." -ForegroundColor Cyan
  & $py -m venv (Join-Path $backend ".venv")
  & $venvPy -m pip install --quiet --upgrade pip
  & $venvPy -m pip install --quiet -r (Join-Path $backend "requirements.txt")
}

if (-not (Test-Path (Join-Path $frontend "node_modules"))) {
  Write-Host "Installing frontend packages..." -ForegroundColor Cyan
  Push-Location $frontend; npm install --no-audit --no-fund; $ok = $LASTEXITCODE; Pop-Location; if ($ok -ne 0) { throw "npm install failed" }
}

if ($Test) {
  Push-Location $backend
  & $venvPy -m pytest -q
  $server = Start-Process -FilePath $venvPy -ArgumentList "-m", "uvicorn", "app.main:app", "--port", $Port -PassThru -WindowStyle Hidden
  Start-Sleep 5
  & $venvPy e2e_check.py "http://127.0.0.1:$Port"
  $code = $LASTEXITCODE
  Stop-Process -Id $server.Id -Force
  Pop-Location
  exit $code
}

if ($Dev) {
  Write-Host "API on http://127.0.0.1:$Port, UI on http://localhost:5173" -ForegroundColor Green
  $api = Start-Process -FilePath $venvPy -ArgumentList "-m", "uvicorn", "app.main:app", "--port", $Port, "--reload" -WorkingDirectory $backend -PassThru
  try { Push-Location $frontend; npm run dev } finally { Pop-Location; Stop-Process -Id $api.Id -Force -ErrorAction SilentlyContinue }
  exit
}

Write-Host "Building the UI..." -ForegroundColor Cyan
Push-Location $frontend; npm run build; $ok = $LASTEXITCODE; Pop-Location; if ($ok -ne 0) { throw "UI build failed" }
Write-Host "Open http://127.0.0.1:$Port  (Ctrl+C to stop)" -ForegroundColor Green
Push-Location $backend
& $venvPy -m uvicorn app.main:app --host 127.0.0.1 --port $Port
Pop-Location

