$ErrorActionPreference = "Stop"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$renewScript = Join-Path $scriptDir "run_renew_dhan_token.ps1"
$startScript = Join-Path $scriptDir "start_nifty_server.ps1"
$startPaperScript = Join-Path $scriptDir "start_paper_trading.ps1"
$stopPaperScript = Join-Path $scriptDir "stop_paper_trading.ps1"
$stopScript = Join-Path $scriptDir "stop_nifty_server.ps1"
$windowsDir = if ($env:WINDIR) { $env:WINDIR } else { $env:SystemRoot }
if (-not $windowsDir) {
    $windowsDir = "C:\\Windows"
}

$powershellExe = Join-Path $windowsDir "System32\\WindowsPowerShell\\v1.0\\powershell.exe"

$renewAmTaskName = "NiftyBot-RenewToken-Weekdays-0755"
$startTaskName = "NiftyBot-Start-Weekdays-0800"
$startPaperTaskName = "NiftyBot-StartPaper-Weekdays-0935"
$stopPaperTaskName = "NiftyBot-StopPaper-Weekdays-1535"
$renewPmTaskName = "NiftyBot-RenewToken-Weekdays-1555"
$stopTaskName = "NiftyBot-Stop-Weekdays-1600"

$renewAction = New-ScheduledTaskAction -Execute $powershellExe -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$renewScript`""
$startAction = New-ScheduledTaskAction -Execute $powershellExe -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$startScript`""
$startPaperAction = New-ScheduledTaskAction -Execute $powershellExe -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$startPaperScript`""
$stopPaperAction = New-ScheduledTaskAction -Execute $powershellExe -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$stopPaperScript`""
$stopAction = New-ScheduledTaskAction -Execute $powershellExe -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$stopScript`""

$renewAmTrigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At 7:55AM
$startTrigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At 8:00AM
$startPaperTrigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At 9:35AM
$stopPaperTrigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At 3:35PM
$renewPmTrigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At 3:55PM
$stopTrigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At 4:00PM

$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable

Register-ScheduledTask -TaskName $renewAmTaskName -Action $renewAction -Trigger $renewAmTrigger -Settings $settings -Description "Renew Dhan token on weekdays at 7:55 AM" -Force | Out-Null
Register-ScheduledTask -TaskName $startTaskName -Action $startAction -Trigger $startTrigger -Settings $settings -Description "Start Nifty bot server on weekdays at 8:00 AM" -Force | Out-Null
Register-ScheduledTask -TaskName $startPaperTaskName -Action $startPaperAction -Trigger $startPaperTrigger -Settings $settings -Description "Start paper trading on weekdays at 9:35 AM" -Force | Out-Null
Register-ScheduledTask -TaskName $stopPaperTaskName -Action $stopPaperAction -Trigger $stopPaperTrigger -Settings $settings -Description "Stop paper trading on weekdays at 3:35 PM" -Force | Out-Null
Register-ScheduledTask -TaskName $renewPmTaskName -Action $renewAction -Trigger $renewPmTrigger -Settings $settings -Description "Renew Dhan token on weekdays at 3:55 PM" -Force | Out-Null
Register-ScheduledTask -TaskName $stopTaskName -Action $stopAction -Trigger $stopTrigger -Settings $settings -Description "Stop Nifty bot server on weekdays at 4:00 PM" -Force | Out-Null

Write-Output "Registered weekday token renew, server start/stop, and paper trading start/stop tasks."
