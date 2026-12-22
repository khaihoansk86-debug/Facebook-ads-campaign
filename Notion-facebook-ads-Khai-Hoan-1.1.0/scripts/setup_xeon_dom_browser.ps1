$ErrorActionPreference = "Stop"

$appRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$pythonCandidates = @(
    "C:\Users\Admin\AppData\Local\Python\pythoncore-3.14-64\python.exe",
    (Get-Command python.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -First 1),
    (Get-Command python -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -First 1)
) | Where-Object { $_ -and (Test-Path -LiteralPath $_) }

if (-not $pythonCandidates) {
    throw "Khong tim thay Python tren may."
}
$python = $pythonCandidates[0]

Set-Location -LiteralPath $appRoot
Write-Host "Kiem tra Playwright & mo trinh duyet DOM Business Suite (neu chua login)..." -ForegroundColor Cyan
@'
import json
from ads_core.dom_browser_worker import check_dom_login_session, get_dom_worker_status, open_dom_login_session

st = get_dom_worker_status()
print("Trang thai hien tai:", json.dumps(st, ensure_ascii=False))
if not st.get("playwright_installed"):
    raise SystemExit("Thieu Playwright. Chay: pip install playwright")

probe = check_dom_login_session(headless=True)
if probe.get("logged_in"):
    print("[OK] Phien Business Suite DOM da dang nhap san sang 24/24!")
else:
    print("[!] Chua dang nhap Business Suite -> Dang mo cua so trinh duyet de ban dang nhap 1 lan...")
    res = open_dom_login_session()
    print(res.get("message"))
    import time
    for _ in range(120):
        cur = get_dom_worker_status()
        if not cur.get("login_window_open"):
            print("Ket qua sau dang nhap:", json.dumps(cur, ensure_ascii=False))
            break
        time.sleep(2)
'@ | & $python -
