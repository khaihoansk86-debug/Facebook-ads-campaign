[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$serviceName = 'KhaiHoanAdsMcpTunnel'
$taskName = 'KhaiHoanAds-MCP-Tunnel'
$principal = [Security.Principal.WindowsPrincipal]::new(
    [Security.Principal.WindowsIdentity]::GetCurrent()
)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Hãy chạy script gỡ bằng PowerShell Administrator.'
}

$service = Get-Service -Name $serviceName -ErrorAction SilentlyContinue
if ($service) {
    if ($service.Status -ne 'Stopped') {
        Stop-Service -Name $serviceName -Force
        $service.WaitForStatus('Stopped', [TimeSpan]::FromSeconds(30))
    }
    & sc.exe delete $serviceName | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Không xóa được đăng ký Windows Service.' }
}

$task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($task) {
    Enable-ScheduledTask -TaskName $taskName | Out-Null
    Start-ScheduledTask -TaskName $taskName
}
else {
    $fallback = Join-Path $PSScriptRoot 'start_tunnel.ps1'
    if (Test-Path -LiteralPath $fallback) { & $fallback }
}

Write-Host '[OK] Đã gỡ đăng ký service và khôi phục đường tunnel theo tài khoản người dùng.'
Write-Host 'Cấu hình trong ProgramData được giữ lại để có thể phục hồi; không xóa dữ liệu runtime.'
