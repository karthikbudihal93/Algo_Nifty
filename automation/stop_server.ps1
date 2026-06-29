param(
    [string]$RepoRoot = "C:\Users\Admin\Downloads\nifty_options_bot"
)

$ErrorActionPreference = "Stop"

$processes = Get-CimInstance Win32_Process | Where-Object {
    $_.CommandLine -and $_.CommandLine -like "*$RepoRoot*" -and $_.CommandLine -match "python|run_server\.ps1|app\.py|server\.py|main\.py"
}

if (-not $processes) {
    Write-Host "No matching server process found."
    exit 0
}

foreach ($process in $processes) {
    Stop-Process -Id $process.ProcessId -Force
}
