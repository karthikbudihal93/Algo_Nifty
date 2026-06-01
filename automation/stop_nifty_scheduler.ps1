$ErrorActionPreference = "Stop"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = Split-Path -Parent $scriptDir
$appDir = Join-Path $repoRoot "nifty_bot"
$logsDir = Join-Path $appDir "logs"
$schedulerPidFile = Join-Path $logsDir "scheduler.pid"

if (-not (Test-Path $schedulerPidFile)) {
    Write-Output "No scheduler PID file found. Scheduler may already be stopped."
    exit 0
}

$pidText = (Get-Content $schedulerPidFile | Select-Object -First 1).Trim()
if ($pidText -notmatch '^\d+$') {
    Remove-Item -LiteralPath $schedulerPidFile -Force -ErrorAction SilentlyContinue
    throw "Invalid scheduler PID file contents: $pidText"
}

$process = Get-Process -Id ([int]$pidText) -ErrorAction SilentlyContinue
if ($process) {
    Stop-Process -Id $process.Id -Force
    Write-Output "Stopped Nifty scheduler PID $($process.Id)"
} else {
    Write-Output "Scheduler PID $pidText is not running."
}

Remove-Item -LiteralPath $schedulerPidFile -Force -ErrorAction SilentlyContinue
