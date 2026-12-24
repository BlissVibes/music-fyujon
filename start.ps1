$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

Write-Host ""
Write-Host "=== Music Fyujon Standalone Studio ===" -ForegroundColor Cyan

# 1. Locate Python 3.10 - 3.12
$PyCmd = $null
foreach ($ver in @("-3.10", "-3.11", "-3.12")) {
    try {
        $null = & py $ver --version 2>$null
        if ($LASTEXITCODE -eq 0) {
            $PyCmd = @("py", $ver)
            break
        }
    } catch {}
}
if (-not $PyCmd) {
    $pyExe = Get-Command python -ErrorAction SilentlyContinue
    if ($pyExe) { $PyCmd = @("python") }
}
if (-not $PyCmd) {
    Write-Host "ERROR: Python 3.10-3.12 not found. Install from https://www.python.org/downloads/ and re-run." -ForegroundColor Red
    exit 1
}

# 2. Check FFmpeg (required for audio transcoding & rendering)
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    Write-Host "WARNING: ffmpeg not found on PATH. Audio separation/rendering needs ffmpeg." -ForegroundColor Yellow
    Write-Host "  Install on Windows: winget install Gyan.FFmpeg" -ForegroundColor Yellow
}

# 3. Create .venv and install dependencies on first run
$VenvPy = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPy)) {
    Write-Host "[1/3] Creating virtual environment (.venv)..." -ForegroundColor Green
    if ($PyCmd.Count -eq 2) {
        & $PyCmd[0] $PyCmd[1] -m venv .venv
    } else {
        & $PyCmd[0] -m venv .venv
    }
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    & $VenvPy -m pip install --upgrade pip

    $HasNvidia = $false
    if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
        try {
            $null = & nvidia-smi 2>$null
            if ($LASTEXITCODE -eq 0) { $HasNvidia = $true }
        } catch {}
    }

    if ($HasNvidia) {
        Write-Host "[2/3] NVIDIA GPU detected — installing CUDA PyTorch (cu124)..." -ForegroundColor Green
        & $VenvPy -m pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu124
    } else {
        Write-Host "[2/3] No NVIDIA GPU detected — installing CPU PyTorch..." -ForegroundColor Yellow
        & $VenvPy -m pip install torch torchaudio
    }
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    Write-Host "[3/3] Installing Music Fyujon requirements..." -ForegroundColor Green
    & $VenvPy -m pip install -r (Join-Path $Root "requirements.txt")
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

# 4. Ensure directories exist
foreach ($d in @("projects", "benchmarks", "logs")) {
    New-Item -ItemType Directory -Force -Path (Join-Path $Root $d) | Out-Null
}

# 5. Free port 8000 if a stale local instance is holding it
$stalePids = (Get-NetTCPConnection -LocalPort 8000 -ErrorAction SilentlyContinue).OwningProcess | Select-Object -Unique
if ($stalePids) {
    foreach ($pidItem in $stalePids) {
        if ($pidItem -and $pidItem -ne 0) {
            Stop-Process -Id $pidItem -Force -ErrorAction SilentlyContinue
        }
    }
}

# 6. Launch browser after short delay and start FastAPI studio
Write-Host ""
Write-Host "Starting Music Fyujon Studio at http://127.0.0.1:8000 ..." -ForegroundColor Cyan
Write-Host "Press Ctrl+C to stop." -ForegroundColor DarkGray
Start-Job -ScriptBlock {
    Start-Sleep -Seconds 2
    Start-Process "http://127.0.0.1:8000"
} | Out-Null

& $VenvPy -m uvicorn src.api:app --host 127.0.0.1 --port 8000
