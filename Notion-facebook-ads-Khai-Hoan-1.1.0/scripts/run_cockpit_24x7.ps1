param(
    [string]$BindHost = "0.0.0.0",
    [int]$Port = 8897,
    [int]$WatchdogSeconds = 600
)

$ErrorActionPreference = "Stop"

$appRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$serverScript = Join-Path $appRoot "web_app.py"
$pythonCandidates = @(
    "C:\Users\Admin\AppData\Local\Python\pythoncore-3.14-64\python.exe",
    (Get-Command python.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -First 1),
    (Get-Command python -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -First 1)
) | Where-Object { $_ -and (Test-Path -LiteralPath $_) }

if (-not $pythonCandidates) {
    throw "Khong tim thay Python tren may chu. Hay cai Python 3.12+ truoc khi chay Cockpit 24/24."
}
$python = $pythonCandidates[0]

# Ensure 24/24 auto-reply & DOM fallback defaults are active unless explicitly overridden in .env
if (-not $env:KH_WATCHDOG_INTERVAL_SECONDS) { $env:KH_WATCHDOG_INTERVAL_SECONDS = "$WatchdogSeconds" }
if (-not $env:KH_AUTO_POLL_REPLY) { $env:KH_AUTO_POLL_REPLY = "1" }
if (-not $env:KH_AUTO_SILENT_FOLLOWUP) { $env:KH_AUTO_SILENT_FOLLOWUP = "1" }
if (-not $env:KH_DOM_REPLY_FALLBACK) { $env:KH_DOM_REPLY_FALLBACK = "1" }
if (-not $env:KH_DOM_HEADLESS) { $env:KH_DOM_HEADLESS = "1" }

# Self-heal LAN port 80 -> 8897 forwarding & Firewall (Profile Any) if running elevated
try {
    $isAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    if ($isAdmin) {
        $iphlp = Get-Service -Name "iphlpsvc" -ErrorAction SilentlyContinue
        if ($iphlp -and $iphlp.StartType -ne "Automatic") {
            Set-Service -Name "iphlpsvc" -StartupType Automatic -ErrorAction SilentlyContinue
        }
        if ($iphlp -and $iphlp.Status -ne "Running") {
            Start-Service -Name "iphlpsvc" -ErrorAction SilentlyContinue
        }
        $pp = (& netsh interface portproxy show v4tov4 2>$null | Out-String)
        if ($pp -notmatch "0\.0\.0\.0\s+80\s+127\.0\.0\.1\s+$Port") {
            & netsh interface portproxy add v4tov4 listenaddress=0.0.0.0 listenport=80 connectaddress=127.0.0.1 connectport=$Port | Out-Null
            Write-Host "[OK] Da tu khoi phuc portproxy 0.0.0.0:80 -> 127.0.0.1:$Port" -ForegroundColor Green
        }
        if (-not (Get-NetFirewallRule -DisplayName "KhaiHoanAdsCockpit_LAN_80" -ErrorAction SilentlyContinue)) {
            New-NetFirewallRule -DisplayName "KhaiHoanAdsCockpit_LAN_80" -Direction Inbound -Protocol TCP -LocalPort 80 -Profile Any -Action Allow | Out-Null
        }
        if (-not (Get-NetFirewallRule -DisplayName "KhaiHoanAdsCockpit_LAN_$Port" -ErrorAction SilentlyContinue)) {
            New-NetFirewallRule -DisplayName "KhaiHoanAdsCockpit_LAN_$Port" -Direction Inbound -Protocol TCP -LocalPort $Port -Profile Any -Action Allow | Out-Null
        }
    }
} catch {
    Write-Host "[WARN] Bo qua tu sua portproxy/firewall: $($_.Exception.Message)" -ForegroundColor Yellow
}

# Cleanly replace an existing Khai Hoan Ads listener on the target port
$listeners = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
if ($listeners.Count -gt 0) {
    $listenerPids = @($listeners.OwningProcess | Sort-Object -Unique)
    $isKhaiHoanServer = $false
    try {
        $health = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/health" -TimeoutSec 3
        $isKhaiHoanServer = $health.ok -eq $true -and $health.service -eq "Khai Hoan Ads"
    } catch {
        $isKhaiHoanServer = $false
    }
    if (-not $isKhaiHoanServer) {
        throw "Cong $Port dang bi tien trinh khac su dung (PID $($listenerPids -join ', '))."
    }
    foreach ($pidItem in $listenerPids) {
        Write-Host "Dang dung Cockpit cu PID $pidItem..."
        Stop-Process -Id $pidItem -Force -ErrorAction SilentlyContinue
    }
    Start-Sleep -Milliseconds 800
}

Set-Location -LiteralPath $appRoot
Write-Host "[OK] Khoi dong Khai Hoan Cockpit 24/24 tai http://$BindHost`:$Port (Watchdog $($env:KH_WATCHDOG_INTERVAL_SECONDS)s | DOM Fallback=$($env:KH_DOM_REPLY_FALLBACK))" -ForegroundColor Cyan
& $python -u $serverScript --host $BindHost --port $Port --no-browser
