[CmdletBinding()]
param(
    [string]$AppRoot = '',
    [string]$PythonPath = '',
    [string]$TunnelClientPath = '',
    [string]$TunnelProfile = 'khai-hoan-ads',
    [switch]$SkipNetwork,
    [switch]$Json
)

# Kiểm tra chỉ đọc trước khi cài Windows Service cho MCP Khải Hoàn Ads.
# Script không cài service, không sửa biến môi trường, không ghi .env/.web_state
# và không bao giờ in giá trị token/secret.
$ErrorActionPreference = 'Continue'
$checks = [System.Collections.Generic.List[object]]::new()

if ([string]::IsNullOrWhiteSpace($AppRoot)) {
    $AppRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
}

function Add-Check {
    param(
        [ValidateSet('SẴN SÀNG', 'THIẾU', 'CẢNH BÁO')]
        [string]$Status,
        [string]$Name,
        [string]$Message
    )
    [void]$script:checks.Add([pscustomobject]@{
        status = $Status
        name = $Name
        message = $Message
    })
}

function Get-SafeEnvPresence {
    param([string]$Path)
    $presence = @{}
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        return $presence
    }
    foreach ($line in (Get-Content -LiteralPath $Path -Encoding UTF8 -ErrorAction SilentlyContinue)) {
        if ($line -notmatch '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$') {
            continue
        }
        $key = $Matches[1]
        $raw = $Matches[2].Trim()
        if (($raw.StartsWith('"') -and $raw.EndsWith('"')) -or
            ($raw.StartsWith("'") -and $raw.EndsWith("'"))) {
            $raw = $raw.Substring(1, [Math]::Max(0, $raw.Length - 2)).Trim()
        }
        $presence[$key] = -not [string]::IsNullOrWhiteSpace($raw)
    }
    return $presence
}

function Test-Configured {
    param(
        [string]$Name,
        [hashtable]$EnvPresence
    )
    $processValue = [Environment]::GetEnvironmentVariable($Name, [EnvironmentVariableTarget]::Process)
    if (-not [string]::IsNullOrWhiteSpace($processValue)) {
        return $true
    }
    return $EnvPresence.ContainsKey($Name) -and [bool]$EnvPresence[$Name]
}

function Resolve-PythonExecutable {
    param([string]$RequestedPath)
    if (-not [string]::IsNullOrWhiteSpace($RequestedPath)) {
        if (Test-Path -LiteralPath $RequestedPath -PathType Leaf) {
            return (Resolve-Path -LiteralPath $RequestedPath).Path
        }
        return $null
    }

    $candidates = @()
    $pythonRoot = Join-Path $env:LOCALAPPDATA 'Python'
    if (Test-Path -LiteralPath $pythonRoot -PathType Container) {
        $candidates += Get-ChildItem -LiteralPath $pythonRoot -Directory -ErrorAction SilentlyContinue |
            Where-Object { $_.Name -like 'pythoncore-*' } |
            Sort-Object Name -Descending |
            ForEach-Object { Join-Path $_.FullName 'python.exe' }
        $candidates += Join-Path $pythonRoot 'bin\python.exe'
    }
    $pythonCommand = Get-Command 'python.exe' -ErrorAction SilentlyContinue
    if ($pythonCommand -and $pythonCommand.Source) {
        $candidates += $pythonCommand.Source
    }
    foreach ($candidate in $candidates) {
        if ($candidate -and (Test-Path -LiteralPath $candidate -PathType Leaf)) {
            return (Resolve-Path -LiteralPath $candidate).Path
        }
    }
    return $null
}

function Resolve-TunnelExecutable {
    param([string]$RequestedPath)
    if (-not [string]::IsNullOrWhiteSpace($RequestedPath)) {
        if (Test-Path -LiteralPath $RequestedPath -PathType Leaf) {
            return (Resolve-Path -LiteralPath $RequestedPath).Path
        }
        return $null
    }
    $root = Join-Path $env:LOCALAPPDATA 'KhaiHoanAds\tunnel-client'
    if (-not (Test-Path -LiteralPath $root -PathType Container)) {
        return $null
    }
    $candidate = Get-ChildItem -LiteralPath $root -Directory -ErrorAction SilentlyContinue |
        Sort-Object Name -Descending |
        ForEach-Object { Join-Path $_.FullName 'tunnel-client.exe' } |
        Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } |
        Select-Object -First 1
    if ($candidate) {
        return (Resolve-Path -LiteralPath $candidate).Path
    }
    return $null
}

function Test-DirectoryWriteAcl {
    param([string]$Path)
    try {
        $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
        $sidSet = [System.Collections.Generic.HashSet[string]]::new()
        [void]$sidSet.Add($identity.User.Value)
        foreach ($group in $identity.Groups) {
            [void]$sidSet.Add($group.Value)
        }
        $acl = Get-Acl -LiteralPath $Path -ErrorAction Stop
        $rules = $acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])
        $writeMask = [Security.AccessControl.FileSystemRights]::WriteData -bor
            [Security.AccessControl.FileSystemRights]::CreateFiles -bor
            [Security.AccessControl.FileSystemRights]::Modify -bor
            [Security.AccessControl.FileSystemRights]::FullControl
        $allowed = $false
        foreach ($rule in $rules) {
            if (-not $sidSet.Contains($rule.IdentityReference.Value)) {
                continue
            }
            if (($rule.FileSystemRights -band $writeMask) -eq 0) {
                continue
            }
            if ($rule.AccessControlType -eq [Security.AccessControl.AccessControlType]::Deny) {
                return $false
            }
            $allowed = $true
        }
        return $allowed
    }
    catch {
        return $false
    }
}

function Get-PortOwner {
    param([int]$Port)
    try {
        $listener = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction Stop |
            Select-Object -First 1
        if (-not $listener) {
            return $null
        }
        $process = Get-Process -Id $listener.OwningProcess -ErrorAction SilentlyContinue
        $processName = 'không xác định'
        if ($process) {
            $processName = $process.ProcessName
        }
        return [pscustomobject]@{ process_id = $listener.OwningProcess; process_name = $processName }
    }
    catch {
        return $null
    }
}

function Test-HttpsEndpoint {
    param([string]$Url)
    $oldProgressPreference = $ProgressPreference
    $ProgressPreference = 'SilentlyContinue'
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Method Get -Uri $Url -TimeoutSec 10 -ErrorAction Stop
        $statusCode = [int]$response.StatusCode
        return [pscustomobject]@{ ok = $true; status_code = $statusCode }
    }
    catch {
        if ($_.Exception.Response) {
            $statusCode = [int]$_.Exception.Response.StatusCode.value__
            return [pscustomobject]@{ ok = $true; status_code = $statusCode }
        }
        return [pscustomobject]@{ ok = $false; status_code = $null }
    }
    finally {
        $ProgressPreference = $oldProgressPreference
    }
}

$resolvedAppRoot = $null
try {
    $resolvedAppRoot = (Resolve-Path -LiteralPath $AppRoot -ErrorAction Stop).Path
}
catch {
    Add-Check 'THIẾU' 'Thư mục ứng dụng' 'Không tìm thấy thư mục ứng dụng đã chỉ định.'
}

try {
    $windows = Get-CimInstance Win32_OperatingSystem -ErrorAction Stop
    Add-Check 'SẴN SÀNG' 'Windows' ("{0}; phiên bản {1}" -f $windows.Caption, $windows.Version)
}
catch {
    if ($env:OS -eq 'Windows_NT') {
        Add-Check 'CẢNH BÁO' 'Windows' ("Windows_NT; không đọc được Edition qua CIM, kernel {0}." -f [Environment]::OSVersion.Version)
    }
    else {
        Add-Check 'THIẾU' 'Windows' 'Máy hiện tại không phải Windows.'
    }
}

try {
    $principal = [Security.Principal.WindowsPrincipal]::new(
        [Security.Principal.WindowsIdentity]::GetCurrent()
    )
    $isAdmin = $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    if ($isAdmin) {
        Add-Check 'SẴN SÀNG' 'Quyền Administrator' 'Phiên hiện tại có thể cài Windows Service ở bước sau.'
    }
    else {
        Add-Check 'THIẾU' 'Quyền Administrator' 'Hãy mở PowerShell bằng Run as administrator khi cài service; preflight vẫn chỉ đọc.'
    }
}
catch {
    Add-Check 'THIẾU' 'Quyền Administrator' 'Không xác định được quyền của phiên hiện tại.'
}

$python = Resolve-PythonExecutable -RequestedPath $PythonPath
if (-not $python) {
    Add-Check 'THIẾU' 'Python' 'Không tìm thấy Python 3.11 trở lên.'
    Add-Check 'THIẾU' 'pywin32' 'Chưa thể kiểm tra vì không tìm thấy Python.'
}
else {
    $versionRaw = (& $python --version 2>&1 | Out-String).Trim()
    $versionExitCode = $LASTEXITCODE
    $versionOutput = ''
    $pythonSupported = $false
    if ($versionExitCode -eq 0 -and $versionRaw -match 'Python\s+(\d+)\.(\d+)\.(\d+)') {
        $major = [int]$Matches[1]
        $minor = [int]$Matches[2]
        $patchVersion = [int]$Matches[3]
        $versionOutput = "{0}.{1}.{2}" -f $major, $minor, $patchVersion
        $pythonSupported = ($major -gt 3) -or ($major -eq 3 -and $minor -ge 11)
    }
    if ($pythonSupported) {
        Add-Check 'SẴN SÀNG' 'Python' ("Python {0} tại {1}" -f $versionOutput, $python)
    }
    else {
        Add-Check 'THIẾU' 'Python' ("Cần Python 3.11 trở lên; bản tìm thấy: {0}" -f $versionOutput)
    }

    & $python -c 'import win32serviceutil, win32service, win32event' 2>$null
    if ($LASTEXITCODE -eq 0) {
        Add-Check 'SẴN SÀNG' 'pywin32' 'Đã có module cần cho Windows Service wrapper.'
    }
    else {
        Add-Check 'THIẾU' 'pywin32' 'Chưa cài pywin32 cho đúng Python đang dùng.'
    }
}

$tunnelClient = Resolve-TunnelExecutable -RequestedPath $TunnelClientPath
if (-not $tunnelClient) {
    Add-Check 'THIẾU' 'tunnel-client' 'Không tìm thấy tunnel-client.exe trong LocalAppData\KhaiHoanAds.'
    Add-Check 'THIẾU' 'Tunnel profile' ("Không thể kiểm tra profile {0}." -f $TunnelProfile)
}
else {
    $tunnelVersion = (& $tunnelClient --version 2>$null | Out-String).Trim()
    if ($LASTEXITCODE -eq 0) {
        Add-Check 'SẴN SÀNG' 'tunnel-client' ("Đã tìm thấy {0} tại {1}" -f $tunnelVersion, $tunnelClient)
    }
    else {
        Add-Check 'THIẾU' 'tunnel-client' 'Có file tunnel-client nhưng không đọc được phiên bản.'
    }

    $profileOutput = (& $tunnelClient profiles list --json 2>$null | Out-String)
    $profileFound = $false
    if ($LASTEXITCODE -eq 0) {
        try {
            $profiles = @($profileOutput | ConvertFrom-Json -ErrorAction Stop)
            $profileFound = @($profiles | Where-Object { $_.name -eq $TunnelProfile }).Count -gt 0
        }
        catch {
            $profileFound = $false
        }
    }
    if ($profileFound) {
        Add-Check 'SẴN SÀNG' 'Tunnel profile' ("Đã có profile {0}; không đọc hoặc in nội dung secret." -f $TunnelProfile)
    }
    else {
        Add-Check 'THIẾU' 'Tunnel profile' ("Chưa có profile {0}." -f $TunnelProfile)
    }
}

$controlPlaneKey = [Environment]::GetEnvironmentVariable(
    'CONTROL_PLANE_API_KEY', [EnvironmentVariableTarget]::Process
)
if ([string]::IsNullOrWhiteSpace($controlPlaneKey)) {
    $controlPlaneKey = [Environment]::GetEnvironmentVariable(
        'CONTROL_PLANE_API_KEY', [EnvironmentVariableTarget]::User
    )
}
if ([string]::IsNullOrWhiteSpace($controlPlaneKey)) {
    $controlPlaneKey = [Environment]::GetEnvironmentVariable(
        'CONTROL_PLANE_API_KEY', [EnvironmentVariableTarget]::Machine
    )
}
if ([string]::IsNullOrWhiteSpace($controlPlaneKey)) {
    Add-Check 'THIẾU' 'CONTROL_PLANE_API_KEY' 'KHÔNG có; preflight không in giá trị khóa.'
}
else {
    Add-Check 'SẴN SÀNG' 'CONTROL_PLANE_API_KEY' 'CÓ; preflight không in giá trị khóa.'
}
$controlPlaneKey = $null

$envPresence = @{}
if ($resolvedAppRoot) {
    $envPath = Join-Path $resolvedAppRoot '.env'
    if (Test-Path -LiteralPath $envPath -PathType Leaf) {
        $envPresence = Get-SafeEnvPresence -Path $envPath
        Add-Check 'SẴN SÀNG' '.env' 'Đã tìm thấy; chỉ kiểm tra tên biến có cấu hình, không đọc ra giá trị.'
    }
    else {
        Add-Check 'THIẾU' '.env' 'Không tìm thấy file .env của backend.'
    }

    $requiredPaths = @('mcp_server.py', 'run_web_lan.bat', 'scripts\start_tunnel.ps1')
    $missingPaths = @($requiredPaths | Where-Object {
        -not (Test-Path -LiteralPath (Join-Path $resolvedAppRoot $_))
    })
    if ($missingPaths.Count -eq 0) {
        Add-Check 'SẴN SÀNG' 'Đường dẫn ứng dụng' 'Đã có mcp_server.py, run_web_lan.bat và scripts\start_tunnel.ps1.'
    }
    else {
        Add-Check 'THIẾU' 'Đường dẫn ứng dụng' ("Thiếu: {0}" -f ($missingPaths -join ', '))
    }

    $statePath = Join-Path $resolvedAppRoot '.web_state'
    if (-not (Test-Path -LiteralPath $statePath -PathType Container)) {
        Add-Check 'THIẾU' '.web_state' 'Chưa có thư mục runtime; preflight không tự tạo.'
    }
    elseif (Test-DirectoryWriteAcl -Path $statePath) {
        Add-Check 'SẴN SÀNG' '.web_state' 'Thư mục tồn tại và ACL cho phép tài khoản hiện tại ghi.'
    }
    else {
        Add-Check 'CẢNH BÁO' '.web_state' 'Thư mục tồn tại nhưng ACL chưa chứng minh được quyền ghi cho tài khoản hiện tại.'
    }
}

foreach ($name in @('META_ACCESS_TOKEN', 'META_AD_ACCOUNT_ID', 'META_PAGE_ID', 'PLANNER_SESSION_SECRET')) {
    if (Test-Configured -Name $name -EnvPresence $envPresence) {
        Add-Check 'SẴN SÀNG' ("Cấu hình {0}" -f $name) 'CÓ; không in giá trị.'
    }
    else {
        Add-Check 'THIẾU' ("Cấu hình {0}" -f $name) 'KHÔNG có.'
    }
}

if (Test-Configured -Name 'META_PAGE_ACCESS_TOKEN' -EnvPresence $envPresence) {
    Add-Check 'SẴN SÀNG' 'Cấu hình META_PAGE_ACCESS_TOKEN' 'CÓ; không in giá trị.'
}
else {
    Add-Check 'CẢNH BÁO' 'Cấu hình META_PAGE_ACCESS_TOKEN' 'KHÔNG có; chỉ cần khi System User không đọc được Page qua me/accounts.'
}

$supabaseUrlReady = Test-Configured -Name 'SUPABASE_URL' -EnvPresence $envPresence
$supabaseSecretReady = Test-Configured -Name 'SUPABASE_SECRET_KEY' -EnvPresence $envPresence
if ($supabaseUrlReady -and $supabaseSecretReady) {
    Add-Check 'SẴN SÀNG' 'Supabase' 'SUPABASE_URL và SUPABASE_SECRET_KEY đều CÓ; không in giá trị.'
}
else {
    Add-Check 'CẢNH BÁO' 'Supabase' 'Chưa đủ SUPABASE_URL và SUPABASE_SECRET_KEY; các module đồng bộ dùng Supabase sẽ chưa sẵn sàng.'
}

if ($python -and $resolvedAppRoot -and (Test-Path -LiteralPath (Join-Path $resolvedAppRoot 'mcp_server.py'))) {
    $mcpOutput = (& $python (Join-Path $resolvedAppRoot 'mcp_server.py') --self-test 2>$null | Out-String)
    if ($LASTEXITCODE -eq 0) {
        try {
            $mcpReport = $mcpOutput | ConvertFrom-Json -ErrorAction Stop
            $tools = @($mcpReport.tools.result.tools)
            $toolNames = @($tools | ForEach-Object { [string]$_.name })
            $requiredTools = @(
                'get_planner_catalog',
                'get_planning_context',
                'get_funnel_map',
                'send_notion_sources_to_planner',
                'submit_planner_review',
                'get_campaign_work_items',
                'get_meta_campaign_performance',
                'get_meta_ads_analysis'
            )
            $missingTools = @($requiredTools | Where-Object { $_ -notin $toolNames })
            $duplicateTools = @($toolNames | Group-Object | Where-Object { $_.Count -gt 1 })
            if ($tools.Count -gt 0 -and $missingTools.Count -eq 0 -and $duplicateTools.Count -eq 0) {
                Add-Check 'SẴN SÀNG' 'MCP self-test' ("Initialize thành công, {0} tool và đủ các tool nghiệp vụ bắt buộc." -f $tools.Count)
            }
            else {
                $detail = if ($missingTools.Count -gt 0) {
                    "Thiếu tool bắt buộc: {0}." -f ($missingTools -join ', ')
                }
                elseif ($duplicateTools.Count -gt 0) {
                    "Có tên tool bị trùng: {0}." -f (($duplicateTools | ForEach-Object { $_.Name }) -join ', ')
                }
                else {
                    'Danh sách tool rỗng.'
                }
                Add-Check 'THIẾU' 'MCP self-test' $detail
            }
        }
        catch {
            Add-Check 'THIẾU' 'MCP self-test' 'Output self-test không phải JSON hợp lệ.'
        }
    }
    else {
        Add-Check 'THIẾU' 'MCP self-test' ("mcp_server.py --self-test thoát với mã {0}." -f $LASTEXITCODE)
    }
}
else {
    Add-Check 'THIẾU' 'MCP self-test' 'Không đủ Python hoặc mcp_server.py để chạy kiểm tra.'
}

foreach ($port in @(8080, 8000)) {
    $owner = Get-PortOwner -Port $port
    if (-not $owner) {
        Add-Check 'SẴN SÀNG' ("Cổng {0}" -f $port) 'Đang trống.'
        continue
    }
    if ($port -eq 8080 -and $owner.process_name -eq 'tunnel-client') {
        Add-Check 'SẴN SÀNG' 'Cổng 8080' ("Tunnel đang lắng nghe; PID {0}." -f $owner.process_id)
    }
    elseif ($port -eq 8000 -and $owner.process_name -match 'python') {
        Add-Check 'SẴN SÀNG' 'Cổng 8000' ("Backend Python đang lắng nghe; PID {0}." -f $owner.process_id)
    }
    else {
        Add-Check 'CẢNH BÁO' ("Cổng {0}" -f $port) ("Đang do tiến trình {0} (PID {1}) sử dụng." -f $owner.process_name, $owner.process_id)
    }
}

if ($tunnelClient) {
    $tunnelOwner = Get-PortOwner -Port 8080
    if ($tunnelOwner -and $tunnelOwner.process_name -eq 'tunnel-client') {
        $healthOutput = (& $tunnelClient health --port 8080 --require-control-plane-poll --json 2>$null | Out-String)
        if ($LASTEXITCODE -eq 0) {
            Add-Check 'SẴN SÀNG' 'Tunnel health' 'Tiến trình sống, ready và đã poll OpenAI control plane thành công.'
        }
        else {
            Add-Check 'CẢNH BÁO' 'Tunnel health' 'Tunnel đang chạy nhưng chưa xác nhận được control-plane poll.'
        }
    }
    else {
        Add-Check 'CẢNH BÁO' 'Tunnel health' 'Tunnel chưa chạy; preflight không tự khởi động.'
    }
}
else {
    Add-Check 'THIẾU' 'Tunnel health' 'Chưa có tunnel-client để kiểm tra.'
}

if ($SkipNetwork) {
    Add-Check 'CẢNH BÁO' 'OpenAI HTTPS' 'Đã bỏ qua theo -SkipNetwork.'
    Add-Check 'CẢNH BÁO' 'Meta HTTPS' 'Đã bỏ qua theo -SkipNetwork.'
}
else {
    $openAiHttps = Test-HttpsEndpoint -Url 'https://api.openai.com/v1/models'
    if ($openAiHttps.ok) {
        Add-Check 'SẴN SÀNG' 'OpenAI HTTPS' ("Kết nối HTTPS được; HTTP {0} khi không gửi khóa." -f $openAiHttps.status_code)
    }
    else {
        Add-Check 'THIẾU' 'OpenAI HTTPS' 'Không kết nối được api.openai.com qua HTTPS.'
    }

    $metaHttps = Test-HttpsEndpoint -Url 'https://graph.facebook.com/'
    if ($metaHttps.ok) {
        Add-Check 'SẴN SÀNG' 'Meta HTTPS' ("Kết nối HTTPS được; HTTP {0} khi không gửi token." -f $metaHttps.status_code)
    }
    else {
        Add-Check 'THIẾU' 'Meta HTTPS' 'Không kết nối được graph.facebook.com qua HTTPS.'
    }
}

$missingCount = @($checks | Where-Object { $_.status -eq 'THIẾU' }).Count
$warningCount = @($checks | Where-Object { $_.status -eq 'CẢNH BÁO' }).Count
$readyCount = @($checks | Where-Object { $_.status -eq 'SẴN SÀNG' }).Count
$result = 'SẴN SÀNG'
if ($missingCount -gt 0) {
    $result = 'THIẾU'
}
elseif ($warningCount -gt 0) {
    $result = 'CẢNH BÁO'
}

$report = [pscustomobject]@{
    result = $result
    summary = [pscustomobject]@{
        ready = $readyCount
        missing = $missingCount
        warnings = $warningCount
    }
    checks = @($checks)
}

if ($Json) {
    $report | ConvertTo-Json -Depth 6 -Compress
}
else {
    Write-Host ''
    Write-Host 'KIỂM TRA SẴN SÀNG MÁY CHỦ — KHẢI HOÀN ADS MCP' -ForegroundColor Cyan
    Write-Host 'Chỉ đọc: không cài service, không sửa cấu hình, không in secret.'
    Write-Host ''
    foreach ($check in $checks) {
        $color = 'Green'
        if ($check.status -eq 'THIẾU') { $color = 'Red' }
        elseif ($check.status -eq 'CẢNH BÁO') { $color = 'Yellow' }
        Write-Host ("[{0}] {1}: {2}" -f $check.status, $check.name, $check.message) -ForegroundColor $color
    }
    Write-Host ''
    Write-Host ("KẾT LUẬN: {0} — đạt {1}, thiếu {2}, cảnh báo {3}." -f $result, $readyCount, $missingCount, $warningCount)
}

if ($missingCount -gt 0) {
    exit 2
}
exit 0
