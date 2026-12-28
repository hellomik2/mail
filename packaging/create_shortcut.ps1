# -*- codepage: 65001 -*-
<#
.SYNOPSIS
    바탕화면에 "메일 관제 대시보드.lnk" 바로가기를 만듭니다.
.DESCRIPTION
    Windows PowerShell 5.1에서 동작합니다.
    서버 실행은 start_dashboard.ps1을 사용하세요.
.NOTES
    실행 권한 제한이 있으면 관리자 PowerShell에서 실행하거나
    `powershell -ExecutionPolicy Bypass -File create_shortcut.ps1`로 실행하세요.
#>
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$ErrorActionPreference = "Stop"

$workDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$projectRoot = $workDir

if (-not (Test-Path (Join-Path $projectRoot "web"))) {
    $projectRoot = (Get-Item $workDir).Parent.FullName
}

$scriptPath = Join-Path $projectRoot "packaging/start_dashboard.ps1"
$lnkName = "메일 관제 대시보드.lnk"
$desktopPath = [Environment]::GetFolderPath("Desktop")
$lnkPath = Join-Path $desktopPath $lnkName

$WScriptShell = New-Object -ComObject WScript.Shell
$shortcut = $WScriptShell.CreateShortcut($lnkPath)

$shortcut.TargetPath = "powershell.exe"
$shortcut.Arguments = "-NoProfile -ExecutionPolicy Bypass -File ""$scriptPath"""
$shortcut.WorkingDirectory = $projectRoot
$shortcut.Description = "메일 관제 대시보드를 시작합니다 (로컬 전용 · 자동 발송 없음)"
$shortcut.IconLocation = "shell32.dll,131"
$shortcut.Save()

Write-Host "바로가기 생성 완료: $lnkPath" -ForegroundColor Green
