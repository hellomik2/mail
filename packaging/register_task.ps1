param(
    [string]$TaskName = "Mailbot-Collect-10m",
    [int]$IntervalMinutes = 10,
    [ValidateSet("shadow", "normal")]
    [string]$Mode = "shadow",
    [switch]$Unregister
)

$ErrorActionPreference = "Stop"

if ($Unregister) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Output "REMOVED $TaskName"
    exit 0
}

$Runner = Join-Path $PSScriptRoot "run_scheduled_collect.ps1"
if (-not (Test-Path $Runner)) {
    throw "Runner script not found: $Runner"
}

$ArgString = "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$Runner`" -Mode $Mode"
$Action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $ArgString -WorkingDirectory (Split-Path -Parent $PSScriptRoot)

$StartTime = (Get-Date).AddMinutes(1)
$Trigger = New-ScheduledTaskTrigger -Once -At $StartTime -RepetitionInterval (New-TimeSpan -Minutes $IntervalMinutes) -RepetitionDuration (New-TimeSpan -Days 3650)

$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 5)

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Description "메일 분류·답변 준비 10분 주기 읽기 전용 자동 수집(자동 발송 없음)" `
    -Force | Out-Null

$Task = Get-ScheduledTask -TaskName $TaskName
Write-Output "REGISTERED $($Task.TaskName) State=$($Task.State) Interval=${IntervalMinutes}m Mode=$Mode"
