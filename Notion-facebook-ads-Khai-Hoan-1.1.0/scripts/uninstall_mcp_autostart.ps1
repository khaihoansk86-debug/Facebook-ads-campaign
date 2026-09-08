$ErrorActionPreference = 'Stop'
$taskName = 'KhaiHoanAds-MCP-Tunnel'

if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
    Write-Host "[OK] Da go task $taskName." -ForegroundColor Green
}
else {
    Write-Host "[OK] Khong co task $taskName de go."
}

$proc = Get-Process -Name 'tunnel-client' -ErrorAction SilentlyContinue
if ($proc) {
    Write-Host 'tunnel-client van dang chay. Dung han bang:'
    Write-Host '  Stop-Process -Name tunnel-client'
}
