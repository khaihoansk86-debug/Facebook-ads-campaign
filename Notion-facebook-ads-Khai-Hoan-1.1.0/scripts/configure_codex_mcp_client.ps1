param(
    [string]$ServerIp = '192.168.1.98',
    [int]$Port = 8765
)

$ErrorActionPreference = 'Stop'
$token = Read-Host 'Dan token MCP rieng cua nhan vien' -AsSecureString
$pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($token)
try {
    $plainToken = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
    if (-not $plainToken.StartsWith('khmcp_') -or $plainToken.Length -lt 64) {
        throw 'Token MCP khong hop le hoac chua duoc sao chep day du.'
    }
    [Environment]::SetEnvironmentVariable('KHAI_HOAN_MCP_TOKEN', $plainToken, 'User')
}
finally {
    if ($pointer -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer) }
    $plainToken = $null
}

$codex = Get-Command codex.cmd -ErrorAction Stop
& $codex.Source mcp remove -c 'service_tier="fast"' khai_hoan_ads 2>$null | Out-Null
& $codex.Source mcp add -c 'service_tier="fast"' khai_hoan_ads `
    --url "http://${ServerIp}:${Port}/mcp" `
    --bearer-token-env-var KHAI_HOAN_MCP_TOKEN
if ($LASTEXITCODE -ne 0) { throw 'Codex khong the luu ket noi MCP Khai Hoan Ads.' }

$configPath = Join-Path $env:USERPROFILE '.codex\config.toml'
# Keep this block idempotent: rerunning the setup must not append duplicate
# TOML keys, which would make Codex reject the whole configuration file.
$managedStart = '# BEGIN khai_hoan_ads_tool_policy'
$managedEnd = '# END khai_hoan_ads_tool_policy'
$approvalConfig = @'
# BEGIN khai_hoan_ads_tool_policy
default_tools_approval_mode = "auto"
enabled_tools = [
  "get_planner_catalog",
  "get_planning_context",
  "get_funnel_map",
  "get_page_posts",
  "get_creative_previews",
  "get_meta_audience_assets",
  "get_saved_presets",
  "create_audience_preset",
  "create_placement_preset",
  "create_budget_preset",
  "update_saved_preset",
  "preview_planner_plan",
  "preview_meta_publish_contract",
  "submit_planner_review",
  "list_meta_errors",
  "create_improvement_suggestion",
  "list_improvement_suggestions",
  "list_planner_reviews",
  "get_planner_review",
]

[mcp_servers.khai_hoan_ads.tools.create_audience_preset]
approval_mode = "prompt"

[mcp_servers.khai_hoan_ads.tools.create_placement_preset]
approval_mode = "prompt"

[mcp_servers.khai_hoan_ads.tools.create_budget_preset]
approval_mode = "prompt"

[mcp_servers.khai_hoan_ads.tools.update_saved_preset]
approval_mode = "prompt"

[mcp_servers.khai_hoan_ads.tools.submit_planner_review]
approval_mode = "prompt"

[mcp_servers.khai_hoan_ads.tools.create_improvement_suggestion]
approval_mode = "prompt"
# END khai_hoan_ads_tool_policy
'@
$configLines = [System.Collections.Generic.List[string]]::new()
Get-Content -LiteralPath $configPath -Encoding UTF8 | ForEach-Object { $configLines.Add($_) }
$sectionIndex = $configLines.IndexOf('[mcp_servers.khai_hoan_ads]')
if ($sectionIndex -lt 0) { throw 'Khong tim thay cau hinh MCP vua tao.' }
# Remove a block written by an earlier run before inserting the fresh policy.
$oldStart = $configLines.IndexOf($managedStart)
if ($oldStart -ge 0) {
    $oldEnd = $configLines.IndexOf($managedEnd)
    if ($oldEnd -lt $oldStart) { throw 'Khoi policy MCP bi hong, khong tu y ghi de.' }
    $configLines.RemoveRange($oldStart, $oldEnd - $oldStart + 1)
    if ($oldStart -lt $sectionIndex) { $sectionIndex-- }
}
$insertIndex = $configLines.Count
for ($index = $sectionIndex + 1; $index -lt $configLines.Count; $index++) {
    if ($configLines[$index].StartsWith('[')) { $insertIndex = $index; break }
}
$approvalLines = $approvalConfig -split "`r?`n"
$configLines.InsertRange($insertIndex, [string[]]$approvalLines)
[System.IO.File]::WriteAllLines($configPath, $configLines, [System.Text.UTF8Encoding]::new($false))

Write-Host '[OK] Da cau hinh Codex ket noi MCP Khai Hoan Ads.' -ForegroundColor Green
Write-Host 'Hay dong han Codex roi mo lai va kiem tra /mcp.'
