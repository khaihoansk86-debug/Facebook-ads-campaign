param(
    [Parameter(Mandatory = $true)]
    [ValidateLength(1, 100)]
    [string]$EmployeeName,
    [switch]$ReplaceExisting
)

$ErrorActionPreference = 'Stop'
$appRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$envPath = Join-Path $appRoot '.env'
if (-not (Test-Path -LiteralPath $envPath)) {
    New-Item -ItemType File -Path $envPath | Out-Null
}

$lines = [System.Collections.Generic.List[string]]::new()
Get-Content -LiteralPath $envPath -Encoding UTF8 | ForEach-Object { $lines.Add($_) }
$prefix = 'MCP_LAN_TOKENS_JSON='
$existingIndex = -1
$existingRaw = ''
for ($index = 0; $index -lt $lines.Count; $index++) {
    if ($lines[$index].StartsWith($prefix, [System.StringComparison]::Ordinal)) {
        $existingIndex = $index
        $existingRaw = $lines[$index].Substring($prefix.Length).Trim().Trim('"').Trim("'")
        break
    }
}

$tokenMap = [ordered]@{}
if ($existingRaw) {
    $parsed = $existingRaw | ConvertFrom-Json
    foreach ($property in $parsed.PSObject.Properties) { $tokenMap[$property.Name] = [string]$property.Value }
}
if ($tokenMap.Contains($EmployeeName) -and -not $ReplaceExisting) {
    throw "Nhan vien '$EmployeeName' da co token. Dung -ReplaceExisting neu can thu hoi token cu."
}

$bytes = [byte[]]::new(32)
$generator = [System.Security.Cryptography.RandomNumberGenerator]::Create()
try { $generator.GetBytes($bytes) } finally { $generator.Dispose() }
$token = 'khmcp_' + ([BitConverter]::ToString($bytes) -replace '-', '').ToLowerInvariant()
$tokenMap[$EmployeeName] = $token
$json = $tokenMap | ConvertTo-Json -Compress
$newLine = $prefix + $json
if ($existingIndex -ge 0) { $lines[$existingIndex] = $newLine } else { $lines.Add($newLine) }
[System.IO.File]::WriteAllLines($envPath, $lines, [System.Text.UTF8Encoding]::new($false))

Set-Clipboard -Value $token
Write-Host "[OK] Da tao token MCP cho: $EmployeeName" -ForegroundColor Green
Write-Host '[OK] Token da duoc sao chep vao clipboard. Khong gui token qua nhom chat cong khai.' -ForegroundColor Green
Write-Host 'Tren may nhan vien, luu token vao bien KHAI_HOAN_MCP_TOKEN roi ket noi URL MCP cua may chu.'
