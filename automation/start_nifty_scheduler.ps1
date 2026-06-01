$ErrorActionPreference = "Stop"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = Split-Path -Parent $scriptDir
$appDir = Join-Path $repoRoot "nifty_bot"
$logsDir = Join-Path $appDir "logs"
$schedulerScript = Join-Path $scriptDir "run_nifty_server_schedule.ps1"
$schedulerPidFile = Join-Path $logsDir "scheduler.pid"

New-Item -ItemType Directory -Force -Path $logsDir | Out-Null

if (Test-Path $schedulerPidFile) {
    $existingPid = (Get-Content $schedulerPidFile | Select-Object -First 1).Trim()
    if ($existingPid -match '^\d+$') {
        $existingProcess = Get-Process -Id ([int]$existingPid) -ErrorAction SilentlyContinue
        if ($existingProcess) {
            Write-Output "Scheduler already running with PID $existingPid"
            exit 0
        }
    }

    Remove-Item -LiteralPath $schedulerPidFile -Force -ErrorAction SilentlyContinue
}

Start-Process `
    -FilePath "powershell.exe" `
    -ArgumentList @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $schedulerScript) `
    -WorkingDirectory $scriptDir `
    -WindowStyle Hidden | Out-Null

for ($attempt = 0; $attempt -lt 20; $attempt++) {
    Start-Sleep -Milliseconds 500

    if (Test-Path $schedulerPidFile) {
        $pidText = (Get-Content $schedulerPidFile | Select-Object -First 1).Trim()
        if ($pidText -match '^\d+$') {
            $process = Get-Process -Id ([int]$pidText) -ErrorAction SilentlyContinue
            if ($process) {
                Write-Output "Started Nifty scheduler with PID $pidText"
                exit 0
            }
        }
    }
}

throw "Scheduler did not stay running after launch."
