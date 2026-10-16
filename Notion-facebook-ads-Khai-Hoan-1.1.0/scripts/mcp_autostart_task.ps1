# ---------------------------------------------------------------------------
# Viec ma Task Scheduler chay. KHONG chay tay file nay.
#
# Nhiem vu: bao dam tunnel-client va web_app.py dang song.
# Moi nhanh deu idempotent: neu thanh phan dang khoe thi chi ghi log va thoat.
# Task Scheduler goi lai moi 5 phut de tu hoi phuc ma khong mo terminal.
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

function Ensure-Tunnel {
    $running = Get-Process -Name 'tunnel-client' -ErrorAction SilentlyContinue
    if ($running) {
        Write-Log "OK  tunnel-client dang chay, PID $($running.Id -join ',')"
        return
    }

    Write-Log 'INFO  tunnel-client khong chay, dang bat lai...'
    $tunnelScript = Join-Path $scriptDir 'start_tunnel.ps1'
    if (-not (Test-Path -LiteralPath $tunnelScript)) {
        Write-Log "LOI  Khong tim thay $tunnelScript"
        return
    }

    & $tunnelScript 2>&1 | ForEach-Object { Write-Log "      $_" }
    Start-Sleep -Seconds 3
    $after = Get-Process -Name 'tunnel-client' -ErrorAction SilentlyContinue
    if ($after) { Write-Log "OK  Da bat lai tunnel-client, PID $($after.Id -join ',')" }
    else { Write-Log 'LOI  Bat tunnel-client khong len. Kiem tra CONTROL_PLANE_API_KEY con han khong.' }
}

function Get-PythonwPath {
    $command = Get-Command 'pythonw.exe' -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($command -and (Test-Path -LiteralPath $command.Source -PathType Leaf)) {
        return $command.Source
    }
    $pythonRoot = Join-Path $env:LOCALAPPDATA 'Python'
    $candidate = Get-ChildItem -LiteralPath $pythonRoot -Directory -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -like 'pythoncore-*' } |
        Sort-Object Name -Descending |
        ForEach-Object { Join-Path $_.FullName 'pythonw.exe' } |
        Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } |
        Select-Object -First 1
    return $candidate
}

function Test-WebHealth {
    try {
        $health = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/health' -TimeoutSec 2
        return $health.ok -eq $true -and $health.service -eq 'Khai Hoan Ads'
    }
    catch {
        return $false
    }
}

function Ensure-WebBackend {
    if (Test-WebHealth) {
        Write-Log 'OK  web backend dang khoe tai cong 8000.'
        return
    }

    $listener = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if ($listener) {
        Write-Log "LOI  Cong 8000 do PID $($listener.OwningProcess) chiem dung nhung khong phai backend Khai Hoan. Khong tu dong dung tien trinh nay."
        return
    }

    $appRoot = (Resolve-Path (Join-Path $scriptDir '..')).Path
    $serverScript = Join-Path $appRoot 'web_app.py'
    $pythonw = Get-PythonwPath
    if (-not $pythonw -or -not (Test-Path -LiteralPath $serverScript -PathType Leaf)) {
        Write-Log 'LOI  Khong tim thay pythonw.exe hoac web_app.py de bat backend.'
        return
    }

    Write-Log 'INFO  web backend khong chay, dang bat an bang pythonw.exe...'
    Start-Process `
        -FilePath $pythonw `
        -ArgumentList @((('"{0}"' -f $serverScript)), '--host', '0.0.0.0', '--port', '8000', '--no-browser') `
        -WorkingDirectory $appRoot `
        -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $logDir 'web.stdout.log') `
        -RedirectStandardError (Join-Path $logDir 'web.stderr.log')

    for ($attempt = 1; $attempt -le 8; $attempt++) {
        Start-Sleep -Milliseconds 500
        if (Test-WebHealth) {
            Write-Log 'OK  Da bat lai web backend tai cong 8000.'
            return
        }
    }
    Write-Log 'LOI  Da khoi dong pythonw.exe nhung web backend chua healthy.'
}

# Giu log gon, khong de phinh vo han.
if ((Test-Path -LiteralPath $logFile) -and ((Get-Item -LiteralPath $logFile).Length -gt 512KB)) {
    $keep = Get-Content -LiteralPath $logFile -Tail 500
    Set-Content -LiteralPath $logFile -Value $keep -Encoding UTF8
}

try {
    Ensure-Tunnel
    Ensure-WebBackend
}
catch {
    Write-Log "LOI  $($_.Exception.Message)"
}

exit 0
