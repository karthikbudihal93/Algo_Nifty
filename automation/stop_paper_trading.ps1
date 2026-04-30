$ErrorActionPreference = "Stop"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = Split-Path -Parent $scriptDir
$logsDir = Join-Path $repoRoot "logs"
$logFile = Join-Path $logsDir "paper_trading_schedule.log"
$uri = "http://127.0.0.1:5000/api/bot/stop"

New-Item -ItemType Directory -Force -Path $logsDir | Out-Null

$timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
"[$timestamp] Stopping scheduled paper trading" | Add-Content -LiteralPath $logFile

$response = Invoke-WebRequest -UseBasicParsing -Method POST -Uri $uri -TimeoutSec 15
$response.Content | Add-Content -LiteralPath $logFile

$timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
"[$timestamp] Finished scheduled paper trading stop" | Add-Content -LiteralPath $logFile
