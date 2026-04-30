$ErrorActionPreference = "Stop"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$startScript = Join-Path $scriptDir "start_nifty_server.ps1"
$stopScript = Join-Path $scriptDir "stop_nifty_server.ps1"
$powershellExe = Join-Path $env:WINDIR "System32\WindowsPowerShell\v1.0\powershell.exe"

$startTaskName = "NiftyBot-Start-Weekdays-0800"
$stopTaskName = "NiftyBot-Stop-Weekdays-1600"

if (-not (Test-Path $powershellExe)) {
    throw "PowerShell executable not found at $powershellExe"
}

if (-not (Test-Path $startScript)) {
    throw "Start script not found at $startScript"
}

if (-not (Test-Path $stopScript)) {
    throw "Stop script not found at $stopScript"
}

$startAction = New-ScheduledTaskAction -Execute $powershellExe -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$startScript`""
$stopAction = New-ScheduledTaskAction -Execute $powershellExe -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$stopScript`""

$startTrigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At 8:00AM
$stopTrigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At 4:00PM

$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable

Register-ScheduledTask `
    -TaskName $startTaskName `
    -Action $startAction `
    -Trigger $startTrigger `
    -Settings $settings `
    -Description "Start Nifty bot server on weekdays at 8:00 AM" `
    -Force | Out-Null

Register-ScheduledTask `
    -TaskName $stopTaskName `
    -Action $stopAction `
    -Trigger $stopTrigger `
    -Settings $settings `
    -Description "Stop Nifty bot server on weekdays at 4:00 PM" `
    -Force | Out-Null

Write-Output "Registered weekday server start/stop tasks for 8:00 AM and 4:00 PM."
