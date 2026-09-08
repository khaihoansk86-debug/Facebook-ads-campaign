$ErrorActionPreference = 'Continue'

# ---------------------------------------------------------------------------
# Chan doan duong ChatGPT -> MCP. Chi DOC, khong sua gi.
#
# Tach bach hai kha nang, vi cach chua khac han nhau:
#   A. tunnel-client khong noi duoc OpenAI
#   B. tunnel-client khoe, nhung MCP subprocess no sinh ra bi treo
#
# Cai bay dang ngo nhat: run_mcp_server.bat co lenh "pause" o nhanh loi.
# Khi tunnel chay no bang stdio (khong co ban phim), "pause" se treo VINH VIEN
# -> tunnel thay MCP khong tra loi -> ChatGPT bao "Connection failed".
# ---------------------------------------------------------------------------

$appRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location -LiteralPath $appRoot

function Head($t) { Write-Host "`n=== $t ===" -ForegroundColor Cyan }
function Ok($t)   { Write-Host "[OK]  $t"  -ForegroundColor Green }
function Bad($t)  { Write-Host "[LOI] $t"  -ForegroundColor Red }
function Note($t) { Write-Host "      $t"  -ForegroundColor Gray }

Head '1. Tien trinh tunnel'
$proc = Get-Process -Name 'tunnel-client' -ErrorAction SilentlyContinue
if ($proc) {
    foreach ($p in $proc) {
        $age = (New-TimeSpan -Start $p.StartTime -End (Get-Date))
        Ok ("PID {0} - song {1:N0} phut - CPU {2:N1}s" -f $p.Id, $age.TotalMinutes, $p.CPU)
    }
}
else { Bad 'tunnel-client KHONG chay.' }

Head '2. Cong 8080 (admin UI cua tunnel)'
try {
    $health = Invoke-RestMethod -Uri 'http://127.0.0.1:8080/healthz' -TimeoutSec 6
    Ok ('healthz: ' + ($health | ConvertTo-Json -Compress -Depth 4))
}
catch { Bad "healthz khong tra loi: $($_.Exception.Message)" }
try {
    $ready = Invoke-RestMethod -Uri 'http://127.0.0.1:8080/readyz' -TimeoutSec 6
    Ok ('readyz : ' + ($ready | ConvertTo-Json -Compress -Depth 4))
}
catch { Bad "readyz khong tra loi: $($_.Exception.Message)" }

Head '3. Ra Internet toi api.openai.com'
try {
    $t = Test-NetConnection -ComputerName 'api.openai.com' -Port 443 -WarningAction SilentlyContinue
    if ($t.TcpTestSucceeded) { Ok 'TCP 443 toi api.openai.com: thong.' }
    else { Bad 'TCP 443 toi api.openai.com: KHONG thong.' }
}
catch { Bad "Khong kiem tra duoc: $($_.Exception.Message)" }

Head '4. MCP qua stdio - DUNG chuoi tunnel goi'
# Day la phep thu quan trong nhat. Chay chinh run_mcp.bat, bom JSON-RPC vao
# stdin, doc stdout. Neu treo -> da bat duoc thu phan.
$runMcp = Join-Path $env:LocalAppData 'KhaiHoanAds\tunnel-client\v0.0.10\run_mcp.bat'
if (-not (Test-Path -LiteralPath $runMcp)) {
    Bad "Khong tim thay $runMcp"
}
else {
    Note "Chay: $runMcp"
    $inputFile = Join-Path $env:TEMP 'kh_mcp_in.txt'
    $outFile = Join-Path $env:TEMP 'kh_mcp_out.txt'
    $errFile = Join-Path $env:TEMP 'kh_mcp_err.txt'
    @(
        '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"chan-doan","version":"1"}}}'
        '{"jsonrpc":"2.0","method":"notifications/initialized"}'
        '{"jsonrpc":"2.0","id":2,"method":"tools/list"}'
    ) | Set-Content -LiteralPath $inputFile -Encoding Ascii

    $p = Start-Process -FilePath 'cmd.exe' `
        -ArgumentList @('/d', '/c', 'run_mcp.bat') `
        -WorkingDirectory (Split-Path -Parent $runMcp) `
        -RedirectStandardInput $inputFile `
        -RedirectStandardOutput $outFile `
        -RedirectStandardError $errFile `
        -NoNewWindow -PassThru

    if ($p.WaitForExit(30000)) {
        Ok "MCP thoat binh thuong, ma $($p.ExitCode)."
    }
    else {
        Bad 'MCP TREO qua 30 giay - day chinh la nguyen nhan Connection failed.'
        Note 'Nhieu kha nang run_mcp_server.bat dung phai lenh "pause".'
        try { $p.Kill() } catch {}
    }

    $out = if (Test-Path $outFile) { Get-Content -LiteralPath $outFile -Raw } else { '' }
    $err = if (Test-Path $errFile) { Get-Content -LiteralPath $errFile -Raw } else { '' }

    $jsonLines = 0; $junkLines = 0; $junkSample = @()
    foreach ($line in ($out -split "`r?`n")) {
        if (-not $line.Trim()) { continue }
        try { $null = $line | ConvertFrom-Json; $jsonLines++ }
        catch { $junkLines++; if ($junkSample.Count -lt 3) { $junkSample += $line.Trim() } }
    }
    Note "stdout: $jsonLines dong JSON hop le, $junkLines dong RAC"
    if ($junkLines -gt 0) {
        Bad 'stdout co dong rac. Voi MCP stdio, stdout LA kenh giao thuc;'
        Bad 'bat ky dong echo nao lot vao cung lam hong ket noi.'
        foreach ($s in $junkSample) { Note "  rac: $s" }
    }
    elseif ($jsonLines -ge 2) { Ok 'stdout sach va tra du phan hoi.' }
    else { Bad 'stdout khong co du phan hoi JSON.' }

    if ($err.Trim()) { Note "stderr: $($err.Trim().Substring(0, [Math]::Min(300, $err.Trim().Length)))" }
}

Head '5. Nhat ky tunnel'
$log = Join-Path $env:LocalAppData 'KhaiHoanAds\tunnel-runtime\stdout.log'
if (Test-Path -LiteralPath $log) {
    $item = Get-Item -LiteralPath $log
    $quietMin = (New-TimeSpan -Start $item.LastWriteTime -End (Get-Date)).TotalMinutes
    Note ("Ghi lan cuoi: {0} ({1:N0} phut truoc)" -f $item.LastWriteTime, $quietMin)
    if ($quietMin -gt 30) {
        Note 'Im lang lau. Co the binh thuong (poll thanh cong khong ghi log),'
        Note 'cung co the tunnel dang treo. Doi chieu voi buoc 2.'
    }
    Note '--- 5 dong cuoi ---'
    Get-Content -LiteralPath $log -Tail 5 | ForEach-Object {
        try { $o = $_ | ConvertFrom-Json; Note ("  {0}  {1}" -f $o.level, $o.msg) }
        catch { Note ("  " + $_.Substring(0, [Math]::Min(120, $_.Length))) }
    }
}
else { Bad "Khong tim thay $log" }

Write-Host ''
Write-Host 'Chup ca man hinh nay gui lai de chan doan tiep.' -ForegroundColor Cyan
