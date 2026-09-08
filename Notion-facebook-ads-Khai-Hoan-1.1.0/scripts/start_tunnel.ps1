$ErrorActionPreference = 'Stop'

$runtimeKey = $env:CONTROL_PLANE_API_KEY
if ([string]::IsNullOrWhiteSpace($runtimeKey)) {
    $runtimeKey = [Environment]::GetEnvironmentVariable(
        'CONTROL_PLANE_API_KEY',
        [EnvironmentVariableTarget]::User
    )
}

if ([string]::IsNullOrWhiteSpace($runtimeKey)) {
    throw 'CONTROL_PLANE_API_KEY is not configured for this process or the current Windows user.'
}

$env:CONTROL_PLANE_API_KEY = $runtimeKey
$runtimeDir = Join-Path $env:LOCALAPPDATA 'KhaiHoanAds\tunnel-runtime'
$tunnelClient = Join-Path $env:LOCALAPPDATA 'KhaiHoanAds\tunnel-client\v0.0.10\tunnel-client.exe'
New-Item -ItemType Directory -Force -Path $runtimeDir | Out-Null
$pidFile = Join-Path $runtimeDir 'tunnel-client.pid'

$processId = 0
if (Test-Path -LiteralPath $pidFile) {
    $savedPid = 0
    if ([int]::TryParse((Get-Content -LiteralPath $pidFile -Raw).Trim(), [ref]$savedPid)) {
        $savedProcess = Get-Process -Id $savedPid -ErrorAction SilentlyContinue
        if ($savedProcess -and $savedProcess.ProcessName -eq 'tunnel-client') {
            $processId = $savedProcess.Id
        }
    }
}

if ($processId -eq 0) {
    $listener = Get-NetTCPConnection -LocalPort 8080 -State Listen -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if ($listener) {
        $listenerProcess = Get-Process -Id $listener.OwningProcess -ErrorAction SilentlyContinue
        if (-not $listenerProcess -or $listenerProcess.ProcessName -ne 'tunnel-client') {
            throw "Port 8080 is already used by another process."
        }
        $processId = $listenerProcess.Id
        Set-Content -LiteralPath $pidFile -Value $processId -Encoding Ascii
    }
}

if ($processId -eq 0) {
    $process = Start-Process `
        -FilePath $tunnelClient `
        -ArgumentList @('run', '--profile', 'khai-hoan-ads', '--pid.file', $pidFile) `
        -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $runtimeDir 'stdout.log') `
        -RedirectStandardError (Join-Path $runtimeDir 'stderr.log') `
        -PassThru

    $processId = $process.Id
    Write-Output "Started tunnel-client PID $($process.Id)"
}
else {
    Write-Output "Tunnel already running PID $processId"
}

$healthOutput = $null
for ($attempt = 1; $attempt -le 4; $attempt++) {
    Start-Sleep -Seconds 3
    $healthOutput = & $tunnelClient health `
        --port 8080 `
        --pid $processId `
        --require-control-plane-poll `
        --json 2>&1
    if ($LASTEXITCODE -eq 0) {
        Write-Output 'READY: tunnel process and OpenAI control-plane poll are healthy.'
        break
    }
}

if ($LASTEXITCODE -ne 0) {
    throw 'Tunnel process is running but has not completed a successful OpenAI control-plane poll. Start this script outside a restricted sandbox and verify outbound HTTPS 443.'
}

Remove-Variable runtimeKey -ErrorAction SilentlyContinue
