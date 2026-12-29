param(
    [int]$LocalPort = 8897,
    [string]$TunnelName = "",
    [string]$CloudflaredPath = "C:\Program Files (x86)\cloudflared\cloudflared.EXE"
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path -LiteralPath $CloudflaredPath)) {
    $cmd = Get-Command cloudflared -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -First 1
    if ($cmd) { $CloudflaredPath = $cmd }
}
if (-not $CloudflaredPath -or -not (Test-Path -LiteralPath $CloudflaredPath)) {
    throw "Chua tim thay cloudflared.exe tren may chu."
}

$verifyToken = "khaihoan_webhook_verify"
$envFile = Join-Path (Split-Path -Parent $PSScriptRoot) ".env"
if (Test-Path -LiteralPath $envFile) {
    $line = Get-Content -LiteralPath $envFile | Where-Object { $_ -match '^\s*META_WEBHOOK_VERIFY_TOKEN\s*=' } | Select-Object -First 1
    if ($line) { $verifyToken = ($line -split '=', 2)[1].Trim() }
}

Write-Host "Khoi chay Cloudflare Tunnel -> http://127.0.0.1:$LocalPort/api/meta/messenger-webhook" -ForegroundColor Cyan
Write-Host "Verify Token (dien vao Meta App -> Webhooks -> Page): $verifyToken" -ForegroundColor Yellow

if ($TunnelName) {
    & $CloudflaredPath tunnel run $TunnelName
} else {
    & $CloudflaredPath tunnel --url "http://127.0.0.1:$LocalPort"
}
