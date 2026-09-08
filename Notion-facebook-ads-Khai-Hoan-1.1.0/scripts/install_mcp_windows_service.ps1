[CmdletBinding()]
param(
    [string]$PythonPath = '',
    [string]$TunnelClientPath = '',
    [string]$TunnelProfilePath = '',
    [string]$AppRoot = ''
)

$ErrorActionPreference = 'Stop'
$serviceName = 'KhaiHoanAdsMcpTunnel'
$taskName = 'KhaiHoanAds-MCP-Tunnel'

function Assert-Administrator {
    $principal = [Security.Principal.WindowsPrincipal]::new(
        [Security.Principal.WindowsIdentity]::GetCurrent()
    )
    if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw 'Hãy mở PowerShell bằng Run as administrator rồi chạy lại bộ cài service.'
    }
}

function Resolve-Python {
    param([string]$Requested)
    if ($Requested) { return (Resolve-Path -LiteralPath $Requested -ErrorAction Stop).Path }
    $root = Join-Path $env:LOCALAPPDATA 'Python'
    $candidate = Get-ChildItem -LiteralPath $root -Directory -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -like 'pythoncore-*' } |
        Sort-Object Name -Descending |
        ForEach-Object { Join-Path $_.FullName 'python.exe' } |
        Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } |
        Select-Object -First 1
    if (-not $candidate) { throw 'Không tìm thấy Python.' }
    return (Resolve-Path -LiteralPath $candidate).Path
}

function Resolve-TunnelClient {
    param([string]$Requested)
    if ($Requested) { return (Resolve-Path -LiteralPath $Requested -ErrorAction Stop).Path }
    $root = Join-Path $env:LOCALAPPDATA 'KhaiHoanAds\tunnel-client'
    $candidate = Get-ChildItem -LiteralPath $root -Directory -ErrorAction SilentlyContinue |
        Sort-Object Name -Descending |
        ForEach-Object { Join-Path $_.FullName 'tunnel-client.exe' } |
        Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } |
        Select-Object -First 1
    if (-not $candidate) { throw 'Không tìm thấy tunnel-client.exe.' }
    return (Resolve-Path -LiteralPath $candidate).Path
}

Assert-Administrator
if (-not $AppRoot) { $AppRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path }
$PythonPath = Resolve-Python -Requested $PythonPath
$TunnelClientPath = Resolve-TunnelClient -Requested $TunnelClientPath
if (-not $TunnelProfilePath) {
    $TunnelProfilePath = Join-Path $env:APPDATA 'tunnel-client\khai-hoan-ads.yaml'
}
$TunnelProfilePath = (Resolve-Path -LiteralPath $TunnelProfilePath -ErrorAction Stop).Path

$preflight = Join-Path $PSScriptRoot 'server_preflight.ps1'
& $preflight -AppRoot $AppRoot -PythonPath $PythonPath -TunnelClientPath $TunnelClientPath -SkipNetwork | Out-Host
if ($LASTEXITCODE -notin @(0, 2)) { throw 'Preflight không chạy được.' }

$runtimeKey = [Environment]::GetEnvironmentVariable('CONTROL_PLANE_API_KEY', 'Process')
if ([string]::IsNullOrWhiteSpace($runtimeKey)) {
    $runtimeKey = [Environment]::GetEnvironmentVariable('CONTROL_PLANE_API_KEY', 'User')
}
if ([string]::IsNullOrWhiteSpace($runtimeKey)) {
    throw 'Chưa có CONTROL_PLANE_API_KEY ở Process hoặc User scope.'
}

$serviceRoot = Join-Path $env:ProgramData 'KhaiHoanAds\mcp-tunnel-service'
$logRoot = Join-Path $serviceRoot 'logs'
New-Item -ItemType Directory -Force -Path $serviceRoot, $logRoot | Out-Null

# Dùng SID để không phụ thuộc ngôn ngữ Windows. Operator được đọc log/config,
# nhưng key file phía dưới có ACL riêng chỉ SYSTEM và Administrators.
$operatorSid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
& icacls.exe $serviceRoot '/inheritance:r' '/grant:r' '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' ("*{0}:(OI)(CI)RX" -f $operatorSid) | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Không đặt được ACL cho thư mục service.' }
& icacls.exe $logRoot '/inheritance:e' '/grant:r' ("*{0}:(OI)(CI)RX" -f $operatorSid) '/T' '/Q' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Không đặt được quyền đọc log cho người vận hành.' }

$keyPath = Join-Path $serviceRoot 'control-plane.key'
[IO.File]::WriteAllText($keyPath, $runtimeKey, [Text.UTF8Encoding]::new($false))
$runtimeKey = $null
& icacls.exe $keyPath '/inheritance:r' '/grant:r' '*S-1-5-18:F' '*S-1-5-32-544:F' ("*{0}:R" -f $operatorSid) | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Không đặt được ACL cho key file.' }

$profileCopy = Join-Path $serviceRoot 'khai-hoan-ads.yaml'
Copy-Item -LiteralPath $TunnelProfilePath -Destination $profileCopy -Force
$serviceConfig = [ordered]@{
    tunnel_client = $TunnelClientPath
    profile_file = $profileCopy
    key_file = $keyPath
    app_root = $AppRoot
    pid_file = (Join-Path $serviceRoot 'tunnel-client.pid')
    log_file = (Join-Path $logRoot 'tunnel-client.log')
    status_file = (Join-Path $AppRoot '.web_state\mcp_tunnel_service_status.json')
    health_port = 8080
    restart_delay_seconds = 5
}
$configPath = Join-Path $serviceRoot 'service-config.json'
[IO.File]::WriteAllText(
    $configPath,
    ($serviceConfig | ConvertTo-Json -Depth 4),
    [Text.UTF8Encoding]::new($true)
)

$wrapper = Join-Path $PSScriptRoot 'mcp_tunnel_windows_service.py'
& $PythonPath -c 'import win32serviceutil, win32service, win32event'
if ($LASTEXITCODE -ne 0) { throw 'Python hiện tại chưa có pywin32.' }

$existingService = Get-Service -Name $serviceName -ErrorAction SilentlyContinue
if ($existingService) {
    if ($existingService.Status -ne 'Stopped') {
        Stop-Service -Name $serviceName -Force
        (Get-Service -Name $serviceName).WaitForStatus('Stopped', [TimeSpan]::FromSeconds(30))
    }
    & $PythonPath $wrapper --startup auto update
}
else {
    & $PythonPath $wrapper --startup auto install
}
if ($LASTEXITCODE -ne 0) { throw 'Không đăng ký được Windows Service.' }

& sc.exe config $serviceName start= delayed-auto | Out-Null
& sc.exe failure $serviceName reset= 86400 actions= restart/5000/restart/15000/restart/60000 | Out-Null
& sc.exe failureflag $serviceName 1 | Out-Null

$listener = Get-NetTCPConnection -LocalPort 8080 -State Listen -ErrorAction SilentlyContinue |
    Select-Object -First 1
if ($listener) {
    $listenerProcess = Get-Process -Id $listener.OwningProcess -ErrorAction Stop
    if ($listenerProcess.ProcessName -ne 'tunnel-client') {
        throw "Cổng 8080 đang do $($listenerProcess.ProcessName) sử dụng; không dừng tiến trình lạ."
    }
    Stop-Process -Id $listenerProcess.Id -Force
    Start-Sleep -Seconds 2
}

try {
    Start-Service -Name $serviceName
    (Get-Service -Name $serviceName).WaitForStatus('Running', [TimeSpan]::FromSeconds(30))

    $healthy = $false
    for ($attempt = 1; $attempt -le 10; $attempt++) {
        Start-Sleep -Seconds 3
        & $TunnelClientPath health --port 8080 --require-control-plane-poll --json 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) { $healthy = $true; break }
    }
    if (-not $healthy) { throw 'Service đã chạy nhưng tunnel chưa healthy/ready/polling.' }
}
catch {
    Stop-Service -Name $serviceName -Force -ErrorAction SilentlyContinue
    $fallback = Join-Path $PSScriptRoot 'start_tunnel.ps1'
    if (Test-Path -LiteralPath $fallback) { & $fallback | Out-Null }
    throw
}

Write-Host '[OK] Windows Service KhaiHoanAdsMcpTunnel đang chạy.' -ForegroundColor Green
Write-Host '[OK] Tunnel healthy, ready và control-plane poll thành công.' -ForegroundColor Green
Write-Host "[GIỮ NGUYÊN] Scheduled Task $taskName vẫn là fallback cho tới khi test ChatGPT đạt."
Write-Host 'Không có token nào được in ra.'
