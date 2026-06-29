param(
    [string]$RepoRoot = "C:\Users\Admin\Downloads\nifty_options_bot",
    [string]$TaskPrefix = "NiftyBotServer"
)

$ErrorActionPreference = "Stop"

$startScript = Join-Path $RepoRoot "automation\start_server.ps1"
$stopScript = Join-Path $RepoRoot "automation\stop_server.ps1"

if (-not (Test-Path $startScript)) {
    throw "Missing start script: $startScript"
}

if (-not (Test-Path $stopScript)) {
    throw "Missing stop script: $stopScript"
}

$days = @("Monday", "Tuesday", "Wednesday", "Thursday", "Friday")

$startAction = New-ScheduledTaskAction `
    -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$startScript`""

$stopAction = New-ScheduledTaskAction `
    -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$stopScript`""

$startTrigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $days -At 8:00AM
$stopTrigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $days -At 4:00PM

$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -MultipleInstances IgnoreNew

$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive

Register-ScheduledTask `
    -TaskName "$TaskPrefix-Start" `
    -Action $startAction `
    -Trigger $startTrigger `
    -Settings $settings `
    -Principal $principal `
    -Force | Out-Null

Register-ScheduledTask `
    -TaskName "$TaskPrefix-Stop" `
    -Action $stopAction `
    -Trigger $stopTrigger `
    -Settings $settings `
    -Principal $principal `
    -Force | Out-Null

Write-Host "Installed tasks: $TaskPrefix-Start and $TaskPrefix-Stop"
