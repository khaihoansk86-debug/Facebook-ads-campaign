param(
    [int]$Port = 8897,
    [int]$WatchdogSeconds = 600,
    [string]$TaskName = "KhaiHoanAdsCockpit24x7"
)

$ErrorActionPreference = "Stop"

$appRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$runner = Join-Path $appRoot "scripts\run_cockpit_24x7.ps1"
if (-not (Test-Path -LiteralPath $runner)) {
    throw "Thieu $runner"
}

$logDir = Join-Path $appRoot ".web_state\logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$stdoutLog = Join-Path $logDir "cockpit_24x7.log"

$cmdArg = "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -Command `"& '$runner' -BindHost '0.0.0.0' -Port $Port -WatchdogSeconds $WatchdogSeconds *>> '$stdoutLog'`""
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $cmdArg -WorkingDirectory $appRoot
$triggerLogon = New-ScheduledTaskTrigger -AtLogOn
$triggerStartup = New-ScheduledTaskTrigger -AtStartup
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -MultipleInstances IgnoreNew

$userAccount = if ($env:USERDOMAIN) { "$env:USERDOMAIN\$env:USERNAME" } else { $env:USERNAME }
$principal = New-ScheduledTaskPrincipal -UserId $userAccount -LogonType S4U -RunLevel Highest

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $action `
    -Trigger @($triggerLogon, $triggerStartup) `
    -Principal $principal `
    -Settings $settings `
    -Description "Khai Hoan Ads Cockpit 24/24 (Watchdog + Webhook + API/DOM Auto-Reply)" `
    -Force | Out-Null

Write-Host "[OK] Da dang ky Scheduled Task '$TaskName' (S4U Highest) tu khoi dong 24/24 tren Windows/Xeon." -ForegroundColor Green
Write-Host "Log server: $stdoutLog"
Write-Host "De chay ngay khong can reboot: Start-ScheduledTask -TaskName '$TaskName'"
