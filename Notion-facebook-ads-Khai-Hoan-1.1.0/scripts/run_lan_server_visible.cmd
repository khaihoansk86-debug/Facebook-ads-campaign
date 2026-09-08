@echo off
title Khai Hoan Ads LAN Server
color 0B
echo ============================================================
echo KHAI HOAN ADS - MAY CHU LAN
echo Khong dong cua so nay khi nhan vien dang su dung tool.
echo ============================================================
echo.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_lan_server.ps1"
echo.
echo Backend da dung hoac khong the khoi dong.
echo Nhan phim bat ky de dong cua so nay.
pause >nul
