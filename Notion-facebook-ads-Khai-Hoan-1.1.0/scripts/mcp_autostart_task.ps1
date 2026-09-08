# ---------------------------------------------------------------------------
# Viec ma Task Scheduler chay. KHONG chay tay file nay.
#
# Nhiem vu duy nhat: bao dam tunnel-client dang song.
# start_tunnel.ps1 von da idempotent - dang chay thi no thoat som - nen goi
# lai nhieu lan hoan toan an toan. Do la co che tu hoi phuc: cu 5 phut Task
# Scheduler goi lai, tunnel chet luc nao thi tu len lai luc do.
#
# LUON exit 0. Neu de loi thoat ra, Task Scheduler ghi task "that bai" va
# nguoi dung tuong he thong hong, trong khi that ra chi la vong poll chua xong.
# ---------------------------------------------------------------------------

$ErrorActionPreference = 'Continue'

$scriptDir = $PSScriptRoot
$logDir = Join-Path $env:LocalAppData 'KhaiHoanAds\autostart'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$logFile = Join-Path $logDir 'autostart.log'

function Write-Log($text) {
    $line = "{0}  {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $text
    Add-Content -LiteralPath $logFile -Value $line -Encoding UTF8
}

# Giu log gon, khong de phinh vo han.
if ((Test-Path -LiteralPath $logFile) -and ((Get-Item -LiteralPath $logFile).Length -gt 512KB)) {
    $keep = Get-Content -LiteralPath $logFile -Tail 500
    Set-Content -LiteralPath $logFile -Value $keep -Encoding UTF8
}

try {
    $running = Get-Process -Name 'tunnel-client' -ErrorAction SilentlyContinue
    if ($running) {
        Write-Log "OK  tunnel-client dang chay, PID $($running.Id -join ',')"
        exit 0
    }

    Write-Log 'INFO  tunnel-client khong chay, dang bat lai...'
    $tunnelScript = Join-Path $scriptDir 'start_tunnel.ps1'
    if (-not (Test-Path -LiteralPath $tunnelScript)) {
        Write-Log "LOI  Khong tim thay $tunnelScript"
        exit 0
    }

    & $tunnelScript 2>&1 | ForEach-Object { Write-Log "      $_" }

    Start-Sleep -Seconds 3
    $after = Get-Process -Name 'tunnel-client' -ErrorAction SilentlyContinue
    if ($after) { Write-Log "OK  Da bat lai, PID $($after.Id -join ',')" }
    else { Write-Log 'LOI  Bat khong len. Kiem tra CONTROL_PLANE_API_KEY con han khong.' }
}
catch {
    Write-Log "LOI  $($_.Exception.Message)"
}

exit 0
