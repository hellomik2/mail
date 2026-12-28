param(
    [ValidateSet("shadow", "normal")]
    [string]$Mode = "shadow"
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

$LogDir = Join-Path $RepoRoot "data"
if (-not (Test-Path $LogDir)) {
    New-Item -ItemType Directory -Path $LogDir | Out-Null
}
$LogFile = Join-Path $LogDir "scheduler.log"

if ((Test-Path $LogFile) -and ((Get-Item $LogFile).Length -gt 2MB)) {
    $Backup = Join-Path $LogDir "scheduler.prev.log"
    Move-Item -Path $LogFile -Destination $Backup -Force
}

$Timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
$PythonScript = @"
from mailbot.config import load_settings
from mailbot.secrets import SecretStore
from mailbot.storage import connect
from mailbot.collector import run_once
settings = load_settings('config/settings.json')
conn = connect(settings.paths['db'])
try:
    out = run_once(settings, conn, SecretStore(), mode='$Mode')
    parts = ', '.join(f'{k}:{v}' for k, v in sorted(out.account_status.items()))
    print(f'mode={out.mode} processed={len(out.processed)} duplicates={out.duplicates} failures={len(out.failures)} duration_ms={out.duration_ms} accounts=[{parts}]')
finally:
    conn.close()
"@

try {
    $Result = & python -B -c $PythonScript 2>&1 | Out-String
    $ExitCode = $LASTEXITCODE
    $Line = "[$Timestamp] exit=$ExitCode " + ($Result.Trim() -replace "[\r\n]+", " | ")
    Add-Content -Path $LogFile -Value $Line -Encoding UTF8
    exit $ExitCode
} catch {
    $ErrLine = "[$Timestamp] exit=1 error=$($_.Exception.GetType().Name)"
    Add-Content -Path $LogFile -Value $ErrLine -Encoding UTF8
    exit 1
}
