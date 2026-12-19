# CyberFin V2 Cross-Platform PowerShell Launcher (Backend + SOC Command Center)
param(
    [switch]$DashboardOnly,
    [switch]$BackendOnly
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "Bootstrapping CyberFin V2..." -ForegroundColor Cyan
python scripts/bootstrap.py
if ($LASTEXITCODE -ne 0) {
    throw "Bootstrap failed with exit code $LASTEXITCODE"
}

if ($BackendOnly) {
    python -m uvicorn backend:app --host 0.0.0.0 --port 8000
    exit $LASTEXITCODE
}

if ($DashboardOnly) {
    streamlit run dashboard_enhanced.py --server.port 8501
    exit $LASTEXITCODE
}

Write-Host "Launching FastAPI backend (http://localhost:8000) in a new window..." -ForegroundColor Green
$backendProc = Start-Process -FilePath "python" -ArgumentList "-m", "uvicorn", "backend:app", "--host", "0.0.0.0", "--port", "8000" -PassThru

Start-Sleep -Seconds 3
try {
    Write-Host "Launching Dark SOC Command Center (http://localhost:8501)..." -ForegroundColor Green
    streamlit run dashboard_enhanced.py --server.port 8501
}
finally {
    if ($backendProc -and -not $backendProc.HasExited) {
        Stop-Process -Id $backendProc.Id -Force -ErrorAction SilentlyContinue
    }
}
