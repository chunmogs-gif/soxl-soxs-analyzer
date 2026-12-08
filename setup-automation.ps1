#requires -Version 5.1
param(
    [switch]$RegisterTask,
    [string]$DailyTime = '09:00'
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RunBat = Join-Path $RootDir 'run.bat'
$AnalyzePs1 = Join-Path $RootDir 'analyze.ps1'

# 1. Create Desktop shortcut
$desktopDir = [Environment]::GetFolderPath('Desktop')
$shortcutPath = Join-Path $desktopDir 'SOXL-SOXS 분석기.lnk'
$wsh = New-Object -ComObject WScript.Shell
$sc = $wsh.CreateShortcut($shortcutPath)
$sc.TargetPath = $RunBat
$sc.WorkingDirectory = $RootDir
$sc.Description = 'SOXL vs SOXS 오늘의 뉴스·SOX 30종목 종합 분석기'
$sc.Save()
Write-Output "SHORTCUT_CREATED: $shortcutPath"

# 2. Optional Windows Scheduled Task
if ($RegisterTask) {
    $taskName = 'SOXL_SOXS_Daily_Analyzer'
    $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$AnalyzePs1`""
    $trigger = New-ScheduledTaskTrigger -Daily -At $DailyTime
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
    Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
    Write-Output "SCHEDULED_TASK_REGISTERED: $taskName ($DailyTime)"

    $preTaskName = 'SOXL_SOXS_PreMarket_Analyzer'
    $preTrigger = New-ScheduledTaskTrigger -Daily -At '22:15'
    Register-ScheduledTask -TaskName $preTaskName -Action $action -Trigger $preTrigger -Settings $settings -Force | Out-Null
    Write-Output "SCHEDULED_TASK_REGISTERED: $preTaskName (22:15)"
}
