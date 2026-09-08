$ErrorActionPreference = 'Stop'

try {
    $plainKey = (Get-Clipboard -Raw).Trim()

    if ([string]::IsNullOrWhiteSpace($plainKey) -or $plainKey.Length -lt 20) {
        throw 'Clipboard khong chua Runtime API key day du. Hay bam Copy key tren OpenAI roi chay lai.'
    }

    [Environment]::SetEnvironmentVariable(
        'CONTROL_PLANE_API_KEY',
        $plainKey,
        [EnvironmentVariableTarget]::User
    )

    Write-Host 'Da luu CONTROL_PLANE_API_KEY cho tai khoan Windows hien tai.' -ForegroundColor Green
    Write-Host 'Khong dong cua so OpenAI cho den khi tunnel duoc kiem tra thanh cong.'
}
finally {
    Set-Clipboard -Value ' '
    Remove-Variable plainKey -ErrorAction SilentlyContinue
}
