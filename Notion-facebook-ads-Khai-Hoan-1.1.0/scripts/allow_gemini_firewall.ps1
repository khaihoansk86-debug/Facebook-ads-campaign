$ErrorActionPreference = 'Stop'

$python = 'C:\Users\Admin\AppData\Local\Python\pythoncore-3.14-64\python.exe'
$ruleName = 'Khai Hoan Ads - Python Gemini HTTPS'

if (-not (Test-Path -LiteralPath $python)) {
    throw "Khong tim thay Python tai $python"
}

$existing = Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue
if ($existing) {
    $existing | Remove-NetFirewallRule
}

New-NetFirewallRule `
    -DisplayName $ruleName `
    -Direction Outbound `
    -Action Allow `
    -Program $python `
    -Protocol TCP `
    -RemotePort 443 `
    -Profile Any | Out-Null

Write-Host '[OK] Da cho phep Python cua Khai Hoan Ads truy cap HTTPS/443.' -ForegroundColor Green

$tcp = [System.Net.Sockets.TcpClient]::new()
try {
    $connect = $tcp.ConnectAsync('generativelanguage.googleapis.com', 443)
    if (-not $connect.Wait([TimeSpan]::FromSeconds(10)) -or -not $tcp.Connected) {
        throw 'Ket noi Gemini van bi chan sau khi them Firewall rule.'
    }
    Write-Host '[OK] Ket noi Gemini thanh cong. Hay thu lai AI Copilot.' -ForegroundColor Green
}
catch {
    Write-Host '[CANH BAO] Windows Firewall rule da duoc them nhung ket noi van that bai.' -ForegroundColor Yellow
    Write-Host 'Hay kiem tra antivirus, router hoac chinh sach mang van phong.'
    Write-Host "Chi tiet: $($_.Exception.Message)"
}
finally {
    $tcp.Dispose()
}

Read-Host 'Nhan Enter de dong'
