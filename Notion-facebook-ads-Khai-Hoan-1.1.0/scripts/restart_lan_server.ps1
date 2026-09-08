$ErrorActionPreference = 'Stop'
$appRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$launcher = Join-Path $appRoot 'scripts\start_lan_server.ps1'
$existing = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
if ($existing) {
    try {
        $health = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/health' -TimeoutSec 3
        if ($health.ok -eq $true -and $health.service -eq 'Khai Hoan Ads') {
            Stop-Process -Id $existing.OwningProcess -Force
            Start-Sleep -Milliseconds 700
        } else {
            throw "Cong 8000 dang duoc tien trinh khac su dung (PID $($existing.OwningProcess))."
        }
    } catch {
        throw "Khong the xac nhan backend cu tren cong 8000: $($_.Exception.Message)"
    }
}
Start-Process -FilePath 'powershell.exe' -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File',$launcher) -WorkingDirectory $appRoot -WindowStyle Hidden
Write-Host 'Da khoi dong lai backend Khai Hoan Ads o tien trinh nen.'
