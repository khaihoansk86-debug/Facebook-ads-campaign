@echo off
setlocal
cd /d "%~dp0.."
set "KH_PYTHON=C:\Users\Admin\AppData\Local\Python\pythoncore-3.14-64\python.exe"
if not exist "%KH_PYTHON%" set "KH_PYTHON=python"
echo [Khai Hoan Ads] MCP LAN: http://0.0.0.0:8765/mcp
echo Nhan Ctrl+C de dung MCP LAN.
"%KH_PYTHON%" mcp_server.py --transport http --host 0.0.0.0 --port 8765
if errorlevel 1 pause
