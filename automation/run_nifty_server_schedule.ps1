$ErrorActionPreference = "Stop"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = Split-Path -Parent $scriptDir
$appDir = Join-Path $repoRoot "nifty_bot"
$logsDir = Join-Path $appDir "logs"
$schedulerPidFile = Join-Path $logsDir "scheduler.pid"
$schedulerLog = Join-Path $logsDir "scheduler.log"
$startScript = Join-Path $scriptDir "start_nifty_server.ps1"
$stopScript = Join-Path $scriptDir "stop_nifty_server.ps1"

New-Item -ItemType Directory -Force -Path $logsDir | Out-Null
Set-Content -LiteralPath $schedulerPidFile -Value $PID

function Write-SchedulerLog {
    param([string]$Message)

    $timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    Add-Content -LiteralPath $schedulerLog -Value "[$timestamp] $Message"
}

function Should-ServerBeRunning {
    $now = Get-Date
    $isWeekday = $now.DayOfWeek -in @("Monday", "Tuesday", "Wednesday", "Thursday", "Friday")
    if (-not $isWeekday) {
        return $false
    }

    $minutes = ($now.Hour * 60) + $now.Minute
    return $minutes -ge 480 -and $minutes -lt 960
}

Write-SchedulerLog "Scheduler started with PID $PID"

try {
    while ($true) {
        if (Should-ServerBeRunning) {
            $result = & $startScript 2>&1 | Out-String
            if ($result.Trim()) {
                Write-SchedulerLog $result.Trim()
            }
        } else {
            $result = & $stopScript 2>&1 | Out-String
            if ($result.Trim()) {
                Write-SchedulerLog $result.Trim()
            }
        }

        Start-Sleep -Seconds 60
    }
} finally {
    Remove-Item -LiteralPath $schedulerPidFile -Force -ErrorAction SilentlyContinue
    Write-SchedulerLog "Scheduler stopped"
}
