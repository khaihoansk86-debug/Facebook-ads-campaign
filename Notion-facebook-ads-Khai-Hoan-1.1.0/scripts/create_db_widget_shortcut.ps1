param(
    [int]$Port = 8897,
    [string]$ShortcutName = "Khai Hoan DB Manager.lnk"
)

$ErrorActionPreference = "Stop"

$appRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$iconPath = Join-Path $appRoot "assets\db_hub.ico"

$pythonCandidates = @(
    "C:\Users\Admin\AppData\Local\Python\pythoncore-3.14-64\python.exe",
    (Get-Command python.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -First 1),
    (Get-Command python -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -First 1)
) | Where-Object { $_ -and (Test-Path -LiteralPath $_) }

if (-not $pythonCandidates) {
    throw "Khong tim thay Python de tao icon .ico"
}
$python = $pythonCandidates[0]

# Generate crisp multi-size Obsidian + Teal 3-tier Database Cylinder .ico using Pillow
$pyCode = @"
from pathlib import Path
from PIL import Image, ImageDraw

out_path = Path(r'$iconPath')
out_path.parent.mkdir(parents=True, exist_ok=True)

size = 256
img = Image.new('RGBA', (size, size), (0, 0, 0, 0))
draw = ImageDraw.Draw(img)

# Rounded dark-obsidian tile background with subtle teal rim
draw.rounded_rectangle((12, 12, 244, 244), radius=54, fill=(9, 13, 22, 255), outline=(45, 212, 191, 220), width=6)
draw.rounded_rectangle((22, 22, 234, 234), radius=46, fill=(13, 19, 31, 255))

# 3-stack database cylinder in bright teal/emerald
cx = 128
rx, ry = 66, 22
tiers = [(160, (13, 148, 136, 255)), (118, (20, 184, 166, 255)), (76, (45, 212, 191, 255))]

for y_mid, color in tiers:
    # Cylinder body
    draw.rectangle((cx - rx, y_mid, cx + rx, y_mid + 34), fill=color)
    draw.ellipse((cx - rx, y_mid + 34 - ry, cx + rx, y_mid + 34 + ry), fill=color, outline=(6, 10, 16, 230), width=3)
    # Top cap
    top_col = (min(255, color[0] + 35), min(255, color[1] + 28), min(255, color[2] + 22), 255)
    draw.ellipse((cx - rx, y_mid - ry, cx + rx, y_mid + ry), fill=top_col, outline=(6, 10, 16, 230), width=3)
    # Status LED dot on each tier
    draw.ellipse((cx + 34, y_mid + 13, cx + 46, y_mid + 25), fill=(240, 253, 250, 245))

# Live green status badge on bottom-right corner
draw.ellipse((178, 178, 236, 236), fill=(9, 13, 22, 255))
draw.ellipse((186, 186, 228, 228), fill=(16, 185, 129, 255))

img.save(out_path, format='ICO', sizes=[(256, 256), (64, 64), (48, 48), (32, 32), (16, 16)])
print('[OK] Icon saved:', out_path)
"@
$pyCode | & $python -

$browserCandidates = @(
    "C:\Program Files\Google\Chrome\Application\chrome.exe",
    "C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "C:\Program Files\Microsoft\Edge\Application\msedge.exe"
) | Where-Object { Test-Path -LiteralPath $_ }

$desktopDir = [Environment]::GetFolderPath("Desktop")
$lnkPath = Join-Path $desktopDir $ShortcutName
$widgetUrl = "http://127.0.0.1:$Port/db-widget"

$wsh = New-Object -ComObject WScript.Shell
$shortcut = $wsh.CreateShortcut($lnkPath)
if ($browserCandidates) {
    $shortcut.TargetPath = $browserCandidates[0]
    $shortcut.Arguments = "--app=$widgetUrl --window-size=620,780"
} else {
    $shortcut.TargetPath = "explorer.exe"
    $shortcut.Arguments = $widgetUrl
}
$shortcut.WorkingDirectory = $appRoot
$shortcut.IconLocation = "$iconPath,0"
$shortcut.Description = "Trung tam thong ke & sao luu Database tren Server Xeon (Khai Hoan)"
$shortcut.Save()

Write-Host "[OK] Da tao icon Desktop '$lnkPath' -> $widgetUrl" -ForegroundColor Green
