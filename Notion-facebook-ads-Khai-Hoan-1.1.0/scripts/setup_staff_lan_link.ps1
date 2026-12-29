param(
    [string]$ServerIp = "192.168.1.140",
    [string]$Hostname = "adsfacebook.kh"
)

$ErrorActionPreference = "Stop"

# Self-elevate if not Administrator so hosts file can be updated
$isAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Start-Process powershell.exe -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -ServerIp `"$ServerIp`" -Hostname `"$Hostname`""
    exit 0
}

$hostsPath = "$env:SystemRoot\System32\drivers\etc\hosts"
$lines = Get-Content -LiteralPath $hostsPath -Encoding UTF8 -ErrorAction SilentlyContinue
$filtered = @($lines | Where-Object { $_ -notmatch "(^|\s)$([regex]::Escape($Hostname))(\s|$)" })
$filtered += "$ServerIp $Hostname"
Set-Content -LiteralPath $hostsPath -Value $filtered -Encoding ASCII
ipconfig /flushdns | Out-Null

# Create Desktop Internet Shortcut explicitly pointing to http:// so browsers never force HTTPS port 443
$desktop = [Environment]::GetFolderPath("Desktop")
$urlFile = Join-Path $desktop "Khai Hoan Ads Cockpit.url"
Set-Content -LiteralPath $urlFile -Value "[InternetShortcut]`r`nURL=http://$Hostname/`r`n" -Encoding ASCII

Write-Host "[OK] Da gan $Hostname -> $ServerIp va tao shortcut 'Khai Hoan Ads Cockpit' tren Desktop." -ForegroundColor Green
Write-Host "Truy cap ngay: http://$Hostname/ (hoac http://n8npc.local/ khong can hosts)"
