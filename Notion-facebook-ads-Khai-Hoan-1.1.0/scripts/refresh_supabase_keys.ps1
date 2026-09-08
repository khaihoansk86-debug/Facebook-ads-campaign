param(
    [string]$ProjectRef = "kuelttmrhdkajclaaths"
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$envPath = Join-Path $projectRoot ".env"

if (-not (Test-Path -LiteralPath $envPath)) {
    throw "Không tìm thấy file .env của tool."
}
if ($ProjectRef -notmatch '^[a-z0-9]{20}$') {
    throw "Project ref Supabase không hợp lệ."
}

$raw = npx.cmd supabase projects api-keys --project-ref $ProjectRef --output json | Out-String
if ($LASTEXITCODE -ne 0) {
    throw "Supabase CLI không đọc được API key của project $ProjectRef."
}
$keys = $raw | ConvertFrom-Json
$secret = $keys | Where-Object { $_.name -eq "service_role" } | Select-Object -First 1
$publishable = $keys | Where-Object { $_.type -eq "publishable" } | Select-Object -First 1
if (-not $secret) {
    throw "Project chưa trả service_role JWT cần cho Supabase Storage."
}
if (-not $publishable) {
    $publishable = $keys | Where-Object { $_.name -eq "anon" } | Select-Object -First 1
}
if (-not $secret.api_key -or -not $publishable.api_key) {
    throw "Project chưa trả đủ secret key và publishable key."
}

$content = [IO.File]::ReadAllText($envPath)
$newline = if ($content.Contains("`r`n")) { "`r`n" } else { "`n" }

function Set-EnvValue([string]$Name, [string]$Value) {
    $script:content = [regex]::Replace(
        $script:content,
        "(?m)^$([regex]::Escape($Name))=.*$",
        [Text.RegularExpressions.MatchEvaluator]{ param($match) "$Name=$Value" },
        1
    )
    if ($script:content -notmatch "(?m)^$([regex]::Escape($Name))=") {
        if ($script:content -and -not $script:content.EndsWith($script:newline)) {
            $script:content += $script:newline
        }
        $script:content += "$Name=$Value$script:newline"
    }
}

Set-EnvValue "SUPABASE_URL" "https://$ProjectRef.supabase.co"
Set-EnvValue "SUPABASE_SECRET_KEY" ([string]$secret.api_key)
Set-EnvValue "SUPABASE_PUBLISHABLE_KEY" ([string]$publishable.api_key)

$utf8 = New-Object Text.UTF8Encoding($false)
[IO.File]::WriteAllText($envPath, $content, $utf8)
Write-Output "Đã cập nhật SUPABASE_URL, SUPABASE_SECRET_KEY và SUPABASE_PUBLISHABLE_KEY cho project $ProjectRef."
Write-Output "Không có giá trị khóa nào được in ra màn hình."
