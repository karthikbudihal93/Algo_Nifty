param(
    [string]$RepoRoot = "C:\Users\Admin\Downloads\nifty_options_bot",
    [string]$PythonExe = ""
)

$ErrorActionPreference = "Stop"

Set-Location $RepoRoot

$logDir = Join-Path $RepoRoot "logs"
if (-not (Test-Path $logDir)) {
    New-Item -ItemType Directory -Path $logDir | Out-Null
}

$stdoutLog = Join-Path $RepoRoot "server_stdout.log"
$stderrLog = Join-Path $RepoRoot "server_stderr.log"

function Get-PythonExe {
    param([string]$Root, [string]$ExplicitPath)

    if ($ExplicitPath -and (Test-Path $ExplicitPath)) {
        return $ExplicitPath
    }

    $venvCandidates = @(
        (Join-Path $Root ".venv\Scripts\python.exe"),
        (Join-Path $Root ".venv-1\Scripts\python.exe")
    )

    foreach ($candidate in $venvCandidates) {
        if (Test-Path $candidate) {
            return $candidate
        }
    }

    return "python"
}

function Get-StartCommand {
    param([string]$Root, [string]$ResolvedPython)

    $candidates = @(
        @{
            Path = Join-Path $Root "automation\run_server.ps1"
            FilePath = "powershell.exe"
            ArgumentList = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $Root "automation\run_server.ps1"))
        },
        @{
            Path = Join-Path $Root "automation\server.py"
            FilePath = $ResolvedPython
            ArgumentList = @((Join-Path $Root "automation\server.py"))
        },
        @{
            Path = Join-Path $Root "main.py"
            FilePath = $ResolvedPython
            ArgumentList = @((Join-Path $Root "main.py"))
        },
        @{
            Path = Join-Path $Root "nifty_bot\app.py"
            FilePath = $ResolvedPython
            ArgumentList = @("app.py")
            WorkingDirectory = Join-Path $Root "nifty_bot"
        },
        @{
            Path = Join-Path $Root "app.py"
            FilePath = $ResolvedPython
            ArgumentList = @((Join-Path $Root "app.py"))
            WorkingDirectory = $Root
        },
        @{
            Path = Join-Path $Root "nifty_bot\server.py"
            FilePath = $ResolvedPython
            ArgumentList = @("-m", "nifty_bot.server")
            WorkingDirectory = $Root
        },
        @{
            Path = Join-Path $Root "nifty_bot\main.py"
            FilePath = $ResolvedPython
            ArgumentList = @("-m", "nifty_bot.main")
            WorkingDirectory = $Root
        }
    )

    foreach ($candidate in $candidates) {
        if (Test-Path $candidate.Path) {
            return $candidate
        }
    }

    throw "Unable to determine the server start command. Add automation\run_server.ps1 or update automation\start_server.ps1."
}

$existing = Get-CimInstance Win32_Process | Where-Object {
    $_.CommandLine -and $_.CommandLine -like "*$RepoRoot*" -and $_.CommandLine -match "python|run_server\.ps1|app\.py|server\.py|main\.py"
}

if ($existing) {
    Write-Host "Server already appears to be running."
    exit 0
}

$resolvedPython = Get-PythonExe -Root $RepoRoot -ExplicitPath $PythonExe
$startCommand = Get-StartCommand -Root $RepoRoot -ResolvedPython $resolvedPython
$workingDirectory = $startCommand.WorkingDirectory
if (-not $workingDirectory) {
    $workingDirectory = $RepoRoot
}

Start-Process -FilePath $startCommand.FilePath `
    -ArgumentList $startCommand.ArgumentList `
    -WorkingDirectory $workingDirectory `
    -RedirectStandardOutput $stdoutLog `
    -RedirectStandardError $stderrLog `
    -WindowStyle Hidden
