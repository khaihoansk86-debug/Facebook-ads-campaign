param(
    [string]$TaskName = "KhaiHoanAdsCockpit24x7"
)

$ErrorActionPreference = "Stop"

if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "[OK] Da go Scheduled Task '$TaskName'." -ForegroundColor Yellow
} else {
    Write-Host "Task '$TaskName' khong ton tai."
}
