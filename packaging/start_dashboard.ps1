# -*- codepage: 65001 -*-
<#
.SYNOPSIS
    메일 관제 대시보드를 원클릭으로 시작합니다.
.DESCRIPTION
    http://127.0.0.1:8765 포트가 이미 열려 있으면 서버 중복 기동 없이
    기본 브라우저만 엽니다. 닫혀 있으면 pythonw.exe로 콘솔 창 없이 서버를
    백그라운드 기동한 뒤 헬스 체크 후 브라우저를 엽니다.
.NOTES
    실행 정책 제한이 있으면 `powershell -ExecutionPolicy Bypass -File start_dashboard.ps1`로 실행하세요.
#>
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$ErrorActionPreference = "Stop"

$workDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$projectRoot = $workDir

if (-not (Test-Path (Join-Path $projectRoot "web"))) {
    $projectRoot = (Get-Item $workDir).Parent.FullName
}

$configPath = Join-Path $projectRoot "config/settings.json"
$port = 8765
$host = "127.0.0.1"
$url = "http://$host:$port"
$pythonArgs = "-B", "web/server.py", "--config", $configPath, "--port", $port.ToString()

function Get-PortListening {
    param([int]$Port, [string]$Host)
    try {
        $tcp = New-Object System.Net.Sockets.TcpClient
        $tcp.Connect($Host, $Port)
        $tcp.Close()
        return $true
    } catch {
        return $false
    }
}

function Wait-Port {
    param([int]$Port, [string]$Host, [int]$TimeoutSec = 30)
    $start = Get-Date
    while ((Get-Date) -lt $start.AddSeconds($TimeoutSec)) {
        if (Get-PortListening -Port $Port -Host $Host) {
            return $true
        }
        Start-Sleep -Milliseconds 500
    }
    return $false
}

function OpenBrowser {
    param([string]$Url)
    Write-Host "대시보드 열기: $Url"
    Start-Process $Url
}

$pythonExe = "pythonw.exe"
if (-not (Get-Command $pythonExe -ErrorAction SilentlyContinue)) {
    $pythonExe = "python.exe"
    Write-Host "pythonw.exe를 찾지 못해 $pythonExe로 콘솔 창 최소화 모드에서 실행해요."
}

if (Get-PortListening -Port $port -Host $host) {
    Write-Host "서버가 이미 실행 중이에요 (127.0.0.1:$port)."
    OpenBrowser -Url $url
    exit 0
}

Write-Host "서버를 시작합니다: $pythonExe $pythonArgs"
$proc = Start-Process -FilePath $pythonExe `
    -ArgumentList $pythonArgs `
    -WorkingDirectory $projectRoot `
    -WindowStyle Hidden `
    -PassThru

if ($proc.HasExited) {
    Write-Host "서버 기동에 실패했어요. 콘솔 창을 확인해 주세요." -ForegroundColor Red
    exit 1
}

Write-Host "서버 기동 중... 헬스 체크 대기"
if (-not (Wait-Port -Port $port -Host $host -TimeoutSec 45)) {
    Write-Host "서버가 시작되지 않았어요. 콘솔 출력을 확인해 주세요." -ForegroundColor Red
    exit 1
}

Write-Host "서버 준비 완료: $url"
OpenBrowser -Url $url
exit 0
