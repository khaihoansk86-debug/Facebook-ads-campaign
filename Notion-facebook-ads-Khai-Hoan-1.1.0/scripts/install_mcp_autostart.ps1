$ErrorActionPreference = 'Stop'

# ---------------------------------------------------------------------------
# Cai dat tu khoi dong MCP/tunnel cho ChatGPT va web backend cho nhan vien.
#
# Chay o quyen NGUOI DUNG, khong can Administrator, vi CONTROL_PLANE_API_KEY
# duoc luu o cap User. Chay nhu Service (LocalSystem) se KHONG doc duoc khoa do.
#
# Hai trigger:
#   - Khi dang nhap Windows  -> bat ngay
#   - Lap moi 5 phut         -> tu hoi phuc neu tunnel chet giua chung
# ---------------------------------------------------------------------------

$taskName = 'KhaiHoanAds-MCP-Tunnel'
$scriptPath = Join-Path $PSScriptRoot 'mcp_autostart_task.ps1'
$launcherPath = Join-Path $PSScriptRoot 'mcp_autostart_hidden.vbs'

if (-not (Test-Path -LiteralPath $scriptPath)) {
    Write-Host "[LOI] Khong tim thay: $scriptPath" -ForegroundColor Red
    exit 1
}
if (-not (Test-Path -LiteralPath $launcherPath)) {
    Write-Host "[LOI] Khong tim thay: $launcherPath" -ForegroundColor Red
    exit 1
}

# Kiem tra khoa truoc, khong thi task cai xong van vo dung.
$key = $env:CONTROL_PLANE_API_KEY
if ([string]::IsNullOrWhiteSpace($key)) {
    $key = [Environment]::GetEnvironmentVariable('CONTROL_PLANE_API_KEY', [EnvironmentVariableTarget]::User)
}
if ([string]::IsNullOrWhiteSpace($key)) {
    Write-Host '[LOI] Chua co CONTROL_PLANE_API_KEY.' -ForegroundColor Red
    Write-Host 'Chay scripts\configure_tunnel_key.bat truoc roi cai lai.'
    exit 1
}

$action = New-ScheduledTaskAction `
    -Execute 'wscript.exe' `
    -Argument ('//B //Nologo "{0}"' -f $launcherPath)

$triggerLogon = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$triggerLoop = New-ScheduledTaskTrigger `
    -Once -At ((Get-Date).AddMinutes(2)) `
    -RepetitionInterval (New-TimeSpan -Minutes 5)

$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 10)

$principal = New-ScheduledTaskPrincipal `
    -UserId "$env:USERDOMAIN\$env:USERNAME" `
    -LogonType Interactive `
    -RunLevel Limited

if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) {
    Write-Host 'Da co task cu, dang thay bang ban moi...'
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
}

Register-ScheduledTask `
    -TaskName $taskName `
    -Action $action `
    -Trigger @($triggerLogon, $triggerLoop) `
    -Settings $settings `
    -Principal $principal `
    -Description 'Giu MCP tunnel va web backend Khai Hoan Ads luon song, khong mo terminal.' | Out-Null

Write-Host ''
Write-Host '[OK] Da cai tu khoi dong.' -ForegroundColor Green
Write-Host "     Ten task : $taskName"
Write-Host '     Bat khi  : dang nhap Windows, va kiem lai MCP + web moi 5 phut'
Write-Host ''

Write-Host 'Dang chay thu ngay bay gio...'
Start-ScheduledTask -TaskName $taskName
Start-Sleep -Seconds 8

$proc = Get-Process -Name 'tunnel-client' -ErrorAction SilentlyContinue
if ($proc) {
    Write-Host "[OK] tunnel-client dang chay, PID $($proc.Id -join ',')" -ForegroundColor Green
}
else {
    Write-Host '[CANH BAO] Chua thay tunnel-client. Xem log:' -ForegroundColor Yellow
    Write-Host ('  {0}' -f (Join-Path $env:LocalAppData 'KhaiHoanAds\autostart\autostart.log'))
}

try {
    $webHealth = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/health' -TimeoutSec 3
    if ($webHealth.ok -eq $true -and $webHealth.service -eq 'Khai Hoan Ads') {
        Write-Host '[OK] web backend dang chay tai cong 8000.' -ForegroundColor Green
    }
    else {
        Write-Host '[CANH BAO] Cong 8000 co phan hoi nhung khong dung backend Khai Hoan.' -ForegroundColor Yellow
    }
}
catch {
    Write-Host '[CANH BAO] web backend chua healthy. Xem autostart.log va web.stderr.log.' -ForegroundColor Yellow
}

Write-Host ''
Write-Host 'Tu gio MCP va web tu hoi phuc, khong can mo terminal. Muon go bo:'
Write-Host '  scripts\uninstall_mcp_autostart.ps1'
Write-Host ''
Write-Host 'Xem nhat ky :' (Join-Path $env:LocalAppData 'KhaiHoanAds\autostart\autostart.log')
Write-Host 'Trang quan tri tunnel: http://127.0.0.1:8080/ui'
