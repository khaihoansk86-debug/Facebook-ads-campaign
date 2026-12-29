param(
    [string]$ServerIp = "192.168.1.140",
    [string]$Hostname = "adsfacebook.kh"
)

$ErrorActionPreference = "Stop"

$isAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Start-Process powershell.exe -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -ServerIp `"$ServerIp`" -Hostname `"$Hostname`""
    exit 0
}

$hostsPath = "$env:SystemRoot\System32\drivers\etc\hosts"
$lines = Get-Content -LiteralPath $hostsPath -Encoding UTF8 -ErrorAction SilentlyContinue
$filtered = @($lines | Where-Object { $_ -notmatch "(^|\s)$([regex]::Escape($Hostname))(\s|$)" -and $_ -notmatch "(^|\s)ads\.khaihoan\.local(\s|$)" })
$filtered += "$ServerIp $Hostname"
$filtered += "$ServerIp ads.khaihoan.local"
Set-Content -LiteralPath $hostsPath -Value $filtered -Encoding ASCII
ipconfig /flushdns | Out-Null

# Allow plain HTTP on Chrome & Edge ONLY for internal LAN hostnames (never forces https://443)
foreach ($regBase in @(
    "HKLM:\SOFTWARE\Policies\Google\Chrome\HttpAllowlist",
    "HKLM:\SOFTWARE\Policies\Microsoft\Edge\HttpAllowlist"
)) {
    New-Item -Path $regBase -Force | Out-Null
    New-ItemProperty -Path $regBase -Name "1" -Value $Hostname -PropertyType String -Force | Out-Null
    New-ItemProperty -Path $regBase -Name "2" -Value "ads.khaihoan.local" -PropertyType String -Force | Out-Null
    New-ItemProperty -Path $regBase -Name "3" -Value "n8npc.local" -PropertyType String -Force | Out-Null
}

# Create Desktop Internet Shortcut pointing strictly to http://
$desktop = [Environment]::GetFolderPath("Desktop")
$urlFile = Join-Path $desktop "Khai Hoan Ads Cockpit.url"
Set-Content -LiteralPath $urlFile -Value "[InternetShortcut]`r`nURL=http://$Hostname/`r`n" -Encoding ASCII

Write-Host "[OK] Da co dinh $Hostname -> $ServerIp, tat ep HTTPS rieng cho link noi bo & tao shortcut ngoai Desktop." -ForegroundColor Green
Write-Host "Truy cap ngay: http://$Hostname/ (du phong: http://n8npc.local/ hoac http://$ServerIp`:8897/)"
