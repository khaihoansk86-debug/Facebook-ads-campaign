$ErrorActionPreference = 'Stop'
$displayName = 'Khai Hoan Ads MCP LAN 8765'
$existing = Get-NetFirewallRule -DisplayName $displayName -ErrorAction SilentlyContinue
if ($existing) {
    Set-NetFirewallRule -DisplayName $displayName -Enabled True -Profile Private -Direction Inbound -Action Allow
    Write-Host '[OK] Firewall rule da ton tai va da duoc bat.' -ForegroundColor Green
    exit 0
}
New-NetFirewallRule `
    -DisplayName $displayName `
    -Direction Inbound `
    -Action Allow `
    -Protocol TCP `
    -LocalPort 8765 `
    -RemoteAddress LocalSubnet `
    -Profile Private | Out-Null
Write-Host '[OK] Da mo TCP 8765 chi cho LocalSubnet tren mang Private.' -ForegroundColor Green
