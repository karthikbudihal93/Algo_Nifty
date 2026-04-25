$ErrorActionPreference = "Stop"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = Split-Path -Parent $scriptDir
$appDir = Join-Path $repoRoot "nifty_bot"
$pythonExe = Join-Path $repoRoot ".venv\\Scripts\\python.exe"
$pidFile = Join-Path $appDir "logs\\server.pid"
$stdoutLog = Join-Path $appDir "logs\\server.out.log"
$stderrLog = Join-Path $appDir "logs\\server.err.log"

if (-not (Test-Path $pythonExe)) {
    throw "Python executable not found at $pythonExe"
}

New-Item -ItemType Directory -Force -Path (Join-Path $appDir "logs") | Out-Null

try {
    $probe = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:5000" -TimeoutSec 3
    if ($probe.StatusCode -ge 200) {
        Write-Output "Server already responding on http://127.0.0.1:5000"
        exit 0
    }
} catch {
}

if (Test-Path $pidFile) {
    $existingPid = (Get-Content $pidFile | Select-Object -First 1).Trim()
    if ($existingPid -match '^\d+$') {
        $existingProcess = Get-Process -Id ([int]$existingPid) -ErrorAction SilentlyContinue
        if ($existingProcess) {
            Write-Output "Server already running with PID $existingPid"
            exit 0
        }
    }

    Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue
}

# Some Windows shells expose both PATH and Path, which breaks Start-Process.
if ((Test-Path Env:PATH) -and (Test-Path Env:Path)) {
    Remove-Item Env:PATH -ErrorAction SilentlyContinue
}

$process = Start-Process `
    -FilePath $pythonExe `
    -ArgumentList "app.py" `
    -WorkingDirectory $appDir `
    -RedirectStandardOutput $stdoutLog `
    -RedirectStandardError $stderrLog `
    -WindowStyle Hidden `
    -PassThru

Set-Content -LiteralPath $pidFile -Value $process.Id
Write-Output "Started Nifty server with PID $($process.Id)"
