$ErrorActionPreference = "Stop"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$tokenScript = Join-Path $scriptDir "generate_dhan_token.ps1"
$powershellExe = Join-Path $env:WINDIR "System32\\WindowsPowerShell\\v1.0\\powershell.exe"
$taskName = "NiftyBot-Generate-Dhan-Token-0755"

$action = New-ScheduledTaskAction -Execute $powershellExe -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$tokenScript`""
$trigger = New-ScheduledTaskTrigger -Daily -At 7:55AM
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable

Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -Description "Generate Dhan access token daily at 7:55 AM before the bot starts" -Force | Out-Null

Write-Output "Registered daily Dhan token generation task."
