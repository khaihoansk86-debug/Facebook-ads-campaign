$ErrorActionPreference = 'Stop'

$appRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$serverScript = Join-Path $appRoot 'web_app.py'
$pythonCandidates = @(
    'C:\Users\Admin\AppData\Local\Python\pythoncore-3.14-64\python.exe',
    (Get-Command python.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -First 1)
) | Where-Object { $_ -and (Test-Path -LiteralPath $_) }

if (-not $pythonCandidates) {
    throw 'Khong tim thay Python. Hay cai Python hoac cap nhat duong dan trong scripts\start_lan_server.ps1.'
}

$python = $pythonCandidates[0]

function Test-KhaiHoanHost {
    param([string]$HostName)
    $tcp = [System.Net.Sockets.TcpClient]::new()
    try {
        $connect = $tcp.ConnectAsync($HostName, 443)
        if (-not $connect.Wait([TimeSpan]::FromSeconds(8)) -or -not $tcp.Connected) {
            return "Khong ket noi duoc $HostName qua HTTPS/443."
        }
        return ''
    }
    catch {
        return $_.Exception.Message
    }
    finally {
        $tcp.Dispose()
    }
}

# graph.facebook.com la bat buoc: moi tinh nang Meta deu di qua day.
$metaError = Test-KhaiHoanHost -HostName 'graph.facebook.com'
if ($metaError -eq '') {
    Write-Host '[OK] Ket noi Meta Graph API HTTPS/443 thanh cong.' -ForegroundColor Green
}
else {
    Write-Host '========================================================' -ForegroundColor Red
    Write-Host '[LOI NANG] KHONG KET NOI DUOC graph.facebook.com' -ForegroundColor Red
    Write-Host "Chi tiet: $metaError"
    Write-Host 'MOI tinh nang Meta se KHONG hoat dong: lay bai tu Page,' -ForegroundColor Red
    Write-Host 'doc tep doi tuong, kiem tra hop dong, dang quang cao.' -ForegroundColor Red
    Write-Host ''
    Write-Host 'Cach xu ly: cho phep file Python duoi day ra Internet qua TCP 443'
    Write-Host 'trong Windows Firewall va phan mem diet virus:'
    Write-Host "  $python" -ForegroundColor Yellow
    Write-Host '========================================================' -ForegroundColor Red
}

# Gemini chi phuc vu tinh nang AI phu; thieu no khong chan Planner.
$geminiError = Test-KhaiHoanHost -HostName 'generativelanguage.googleapis.com'
if ($geminiError -eq '') {
    Write-Host '[OK] Ket noi Gemini HTTPS/443 thanh cong.' -ForegroundColor Green
}
else {
    Write-Host '[CANH BAO] Khong ket noi duoc Gemini; chi cac tinh nang AI phu bi anh huong.' -ForegroundColor Yellow
    Write-Host "Chi tiet: $geminiError"
}

$listeners = @(Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue)
if ($listeners.Count -gt 0) {
    $listenerPids = @($listeners.OwningProcess | Sort-Object -Unique)
    $isKhaiHoanServer = $false
    try {
        $health = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/health' -TimeoutSec 3
        $isKhaiHoanServer = $health.ok -eq $true -and $health.service -eq 'Khai Hoan Ads'
    }
    catch {
        $isKhaiHoanServer = $false
    }
    $unsafePids = @()
    foreach ($listenerPid in $listenerPids) {
        $process = Get-Process -Id $listenerPid -ErrorAction SilentlyContinue
        $processInfo = Get-CimInstance Win32_Process -Filter "ProcessId=$listenerPid" -ErrorAction SilentlyContinue
        if (-not $process -or $process.Name -notmatch '^python' -or $processInfo.CommandLine -notlike '*web_app.py*') {
            $unsafePids += $listenerPid
        }
    }
    if (-not $isKhaiHoanServer -or $unsafePids.Count -gt 0) {
        $blocked = if ($unsafePids.Count -gt 0) { $unsafePids -join ', ' } else { $listenerPids -join ', ' }
        throw "Cong 8000 dang duoc tien trinh khac su dung (PID $blocked). Khong tu dong dung tien trinh nay."
    }
    foreach ($listenerPid in $listenerPids) {
        Write-Host "Dang dung backend cu PID $listenerPid..."
        Stop-Process -Id $listenerPid -Force
    }
    Start-Sleep -Milliseconds 900
    if (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue) {
        throw 'Khong the lam sach cong 8000. Hay dong cac cua so backend cu roi thu lai.'
    }
}

Write-Host '[OK] Dang khoi dong Khai Hoan Ads cho mang LAN...' -ForegroundColor Cyan
Write-Host 'May chu: http://127.0.0.1:8000'
Write-Host 'Nhan Ctrl+C de dung server.'
Set-Location -LiteralPath $appRoot
& $python $serverScript --host 0.0.0.0 --port 8000 --no-browser
