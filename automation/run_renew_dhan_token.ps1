$ErrorActionPreference = "Stop"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = Split-Path -Parent $scriptDir
$pythonExe = Join-Path $repoRoot ".venv\Scripts\python.exe"
$renewScript = Join-Path $scriptDir "renew_dhan_token.py"
$logsDir = Join-Path $repoRoot "logs"
$logFile = Join-Path $logsDir "renew_dhan_token.log"

if (-not (Test-Path $pythonExe)) {
    throw "Python executable not found at $pythonExe"
}

if (-not (Test-Path $renewScript)) {
    throw "Renew token script not found at $renewScript"
}

New-Item -ItemType Directory -Force -Path $logsDir | Out-Null

$timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
"[$timestamp] Starting Dhan token renew" | Add-Content -LiteralPath $logFile

& $pythonExe $renewScript *>> $logFile

$timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
"[$timestamp] Finished Dhan token renew" | Add-Content -LiteralPath $logFile
