$ErrorActionPreference = "Stop"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = Split-Path -Parent $scriptDir
$pythonExe = Join-Path $repoRoot ".venv\\Scripts\\python.exe"
$scriptPath = Join-Path $scriptDir "generate_dhan_token.py"

if (-not (Test-Path $pythonExe)) {
    throw "Python executable not found at $pythonExe"
}

& $pythonExe $scriptPath
