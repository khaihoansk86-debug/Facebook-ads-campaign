$ErrorActionPreference = 'Stop'

# ---------------------------------------------------------------------------
# Khoi dong duong ChatGPT web -> MCP.
#
# DA SUA 2026-09-03 sau khi doc log tunnel that:
#   tunnel-client KHONG noi vao MCP HTTP cong 8766.
#   No tu chay MCP bang STDIO:
#     tunnel-client -> run_mcp.bat -> run_mcp_server.bat -> python mcp_server.py
#   (xem mcp_target_kind="stdio" trong stdout.log cua tunnel)
#
# Ban truoc cua script nay mo them MCP HTTP no-auth tren 8766 -> vua THUA,
# vua mo mot cong KHONG XAC THUC ma khong ai dung. Da bo han.
#
# Chi con HAI viec that su can:
#   1. Kiem tra MCP chay duoc qua stdio (dung duong tunnel se goi).
#   2. Bat tunnel-client.
# ---------------------------------------------------------------------------

$appRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location -LiteralPath $appRoot

function Write-Step($text) { Write-Host "`n=== $text ===" -ForegroundColor Cyan }
function Write-Ok($text)   { Write-Host "[OK] $text"    -ForegroundColor Green }
function Write-Bad($text)  { Write-Host "[LOI] $text"   -ForegroundColor Red }
function Write-Warn($text) { Write-Host "[CANH BAO] $text" -ForegroundColor Yellow }

# --- 1. Khoa tunnel ---------------------------------------------------------
Write-Step '1/3 Kiem tra CONTROL_PLANE_API_KEY'
$runtimeKey = $env:CONTROL_PLANE_API_KEY
if ([string]::IsNullOrWhiteSpace($runtimeKey)) {
    $runtimeKey = [Environment]::GetEnvironmentVariable('CONTROL_PLANE_API_KEY', [EnvironmentVariableTarget]::User)
}
if ([string]::IsNullOrWhiteSpace($runtimeKey)) {
    Write-Bad 'Chua co CONTROL_PLANE_API_KEY.'
    Write-Host 'Mo trang tunnel cua OpenAI, bam Copy key, roi chay:'
    Write-Host '  scripts\configure_tunnel_key.bat'
    exit 1
}
Write-Ok 'Da co khoa tunnel.'

# --- 2. MCP qua stdio -------------------------------------------------------
# --self-test lam initialize + tools/list y het cach tunnel goi.
# Kiem o day thi MCP hong la biet NGAY, thay vi doi ChatGPT bao
# "Connection failed" roi doan mo.
Write-Step '2/3 Kiem tra MCP qua stdio'
$python = $null
$candidates = @()
$pyRoot = Join-Path $env:LocalAppData 'Python'
if (Test-Path -LiteralPath $pyRoot) {
    $candidates += (Get-ChildItem -Path $pyRoot -Filter 'pythoncore-*' -Directory -ErrorAction SilentlyContinue |
        ForEach-Object { Join-Path $_.FullName 'python.exe' })
}
$candidates += (Join-Path $env:LocalAppData 'Python\bin\python.exe')
$candidates += 'python.exe'
foreach ($candidate in $candidates) {
    if ($candidate -and (Get-Command $candidate -ErrorAction SilentlyContinue)) { $python = $candidate; break }
}
if (-not $python) {
    Write-Bad 'Khong tim thay Python tren may.'
    exit 1
}

try {
    $selfTest = & $python 'mcp_server.py' '--self-test' 2>&1 | Out-String
    if ($LASTEXITCODE -ne 0) { throw "mcp_server.py --self-test tra ve ma loi $LASTEXITCODE" }
    $parsed = $selfTest | ConvertFrom-Json
    $toolCount = @($parsed.tools.result.tools).Count
    if ($toolCount -lt 1) { throw 'MCP khong tra ve tool nao.' }
    Write-Ok "MCP stdio khoe: $toolCount tool, protocol $($parsed.initialize.result.protocolVersion)."
}
catch {
    Write-Bad "MCP stdio hong: $($_.Exception.Message)"
    Write-Host ''
    Write-Host 'Chay tay de doc loi day du:' -ForegroundColor Yellow
    Write-Host "  cd /d `"$appRoot`""
    Write-Host '  python mcp_server.py --self-test'
    exit 1
}

# --- 3. Tunnel --------------------------------------------------------------
# Buoc kiem tra suc khoe trong start_tunnel.ps1 doi mot vong poll hoan tat.
# Poll la long-poll (timeout 30s) nen no CO THE bao that bai du tunnel van tot.
# Vi vay o day that bai KHONG duoc coi la loi chet nguoi.
Write-Step '3/3 Tunnel OpenAI'
$tunnelScript = Join-Path $PSScriptRoot 'start_tunnel.ps1'
if (-not (Test-Path -LiteralPath $tunnelScript)) {
    Write-Bad "Khong tim thay: $tunnelScript"
    exit 1
}
$tunnelHealthy = $true
try {
    & $tunnelScript
    Write-Ok 'Tunnel bao khoe.'
}
catch {
    $tunnelHealthy = $false
    Write-Warn 'Tunnel chua xac nhan xong vong poll dau tien.'
    Write-Warn 'Thuong khong sao: poll la long-poll toi 30 giay.'
}

# Doc log that de biet tunnel co thuc su len khong.
$logPath = Join-Path $env:LocalAppData 'KhaiHoanAds\tunnel-runtime\stdout.log'
if (Test-Path -LiteralPath $logPath) {
    $started = Select-String -LiteralPath $logPath -Pattern 'tunnel-client started' -SimpleMatch |
        Select-Object -Last 1
    if ($started) {
        Write-Ok 'Log tunnel xac nhan: tunnel-client started.'
        $tunnelHealthy = $true
    }
}

Write-Host ''
if ($tunnelHealthy) {
    Write-Host '========================================================' -ForegroundColor Green
    Write-Ok 'San sang. Sang ChatGPT goi thu mot tool.'
    Write-Host 'Neu van bao Connection failed: vao quan ly plugin,'
    Write-Host 'Ngat ket noi roi Ket noi lai de lam moi endpoint.'
    Write-Host '========================================================' -ForegroundColor Green
}
else {
    Write-Host '========================================================' -ForegroundColor Yellow
    Write-Warn 'Chua chac tunnel da san sang. Cu thu ben ChatGPT truoc.'
    Write-Host "Xem log : $logPath"
    Write-Host 'Trang quan tri tunnel: http://127.0.0.1:8080/ui'
    Write-Host '========================================================' -ForegroundColor Yellow
}
Write-Host ''
Write-Host 'Tunnel chay nen, khong co cua so rieng. De dung han:'
Write-Host '  Stop-Process -Name tunnel-client'

Remove-Variable runtimeKey -ErrorAction SilentlyContinue
