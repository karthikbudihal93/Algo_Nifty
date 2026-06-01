$ErrorActionPreference = "Stop"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$startScript = Join-Path $scriptDir "start_nifty_server.cmd"
$stopScript = Join-Path $scriptDir "stop_nifty_server.cmd"

$startTaskName = "NiftyBot-Start-Weekdays-0800"
$stopTaskName = "NiftyBot-Stop-Weekdays-1600"

if (-not (Test-Path $startScript)) {
    throw "Start script not found at $startScript"
}

if (-not (Test-Path $stopScript)) {
    throw "Stop script not found at $stopScript"
}

function Register-WeeklyTask {
    param(
        [string]$TaskName,
        [string]$TaskScript,
        [string]$StartTime,
        [string]$Description
    )

    $service = New-Object -ComObject "Schedule.Service"
    $service.Connect()
    $rootFolder = $service.GetFolder("\")
    $taskDefinition = $service.NewTask(0)

    $taskDefinition.RegistrationInfo.Description = $Description
    $taskDefinition.Settings.Enabled = $true
    $taskDefinition.Settings.StartWhenAvailable = $true
    $taskDefinition.Settings.AllowDemandStart = $true

    # TASK_LOGON_INTERACTIVE_TOKEN keeps this as a per-user task without storing a password.
    $taskDefinition.Principal.LogonType = 3

    $timeOfDay = [datetime]::ParseExact($StartTime, "HH:mm", $null)
    $startBoundary = Get-Date -Hour $timeOfDay.Hour -Minute $timeOfDay.Minute -Second 0

    $trigger = $taskDefinition.Triggers.Create(3)
    $trigger.StartBoundary = $startBoundary.ToString("yyyy-MM-dd'T'HH:mm:ss")
    $trigger.DaysOfWeek = 62
    $trigger.WeeksInterval = 1
    $trigger.Enabled = $true

    $action = $taskDefinition.Actions.Create(0)
    $action.Path = $TaskScript
    $action.WorkingDirectory = $scriptDir

    # TASK_CREATE_OR_UPDATE = 6
    $rootFolder.RegisterTaskDefinition($TaskName, $taskDefinition, 6, $null, $null, 3, $null) | Out-Null
}

Register-WeeklyTask `
    -TaskName $startTaskName `
    -TaskScript $startScript `
    -StartTime "08:00" `
    -Description "Start Nifty bot server on weekdays at 8:00 AM"

Register-WeeklyTask `
    -TaskName $stopTaskName `
    -TaskScript $stopScript `
    -StartTime "16:00" `
    -Description "Stop Nifty bot server on weekdays at 4:00 PM"

Write-Output "Registered weekday server start/stop tasks for 8:00 AM and 4:00 PM."
