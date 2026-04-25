$ErrorActionPreference = "Stop"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = Split-Path -Parent $scriptDir
$appDir = Join-Path $repoRoot "nifty_bot"
$pidFile = Join-Path $appDir "logs\\server.pid"

if (-not (Test-Path $pidFile)) {
    Write-Output "No PID file found. Server may already be stopped."
    exit 0
}

$pidText = (Get-Content $pidFile | Select-Object -First 1).Trim()
if ($pidText -notmatch '^\d+$') {
    Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue
    throw "Invalid PID file contents: $pidText"
}

$process = Get-Process -Id ([int]$pidText) -ErrorAction SilentlyContinue
if ($process) {
    Stop-Process -Id $process.Id -Force
    Write-Output "Stopped Nifty server PID $($process.Id)"
} else {
    Write-Output "PID $pidText is not running."
}

Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue
