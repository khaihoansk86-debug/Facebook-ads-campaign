@echo off
setlocal
cd /d "%~dp0"

REM ===========================================================================
REM  MCP server qua STDIO. Tunnel-client cua OpenAI goi file nay.
REM
REM  HAI QUY TAC SONG CON, dung sua neu khong hieu ro:
REM
REM  1. KHONG "echo" ra stdout.
REM     Voi MCP stdio, stdout CHINH LA kenh giao thuc JSON-RPC. Mot dong chu
REM     tieng Viet lot vao la ChatGPT bao "Connection failed" ngay. Moi thong
REM     bao phai day sang stderr bang 1>&2.
REM
REM  2. KHONG "pause".
REM     Tunnel chay file nay khong co ban phim. "pause" se treo VINH VIEN,
REM     tunnel doi mai khong thay tra loi. Chi pause khi nguoi that chay tay,
REM     bat bang: set KH_MCP_INTERACTIVE=1
REM ===========================================================================

set "PYTHON_BIN="
for /d %%D in ("%LocalAppData%\Python\pythoncore-*") do set "PYTHON_BIN=%%~fD\python.exe"
if defined PYTHON_BIN if exist "%PYTHON_BIN%" (
  "%PYTHON_BIN%" mcp_server.py
  goto :done
)

if exist "%LocalAppData%\Python\bin\python.exe" (
  "%LocalAppData%\Python\bin\python.exe" mcp_server.py
  goto :done
)

where py >nul 2>nul
if not errorlevel 1 (
  py -3 mcp_server.py
  goto :done
)

where python >nul 2>nul
if not errorlevel 1 (
  python mcp_server.py
  goto :done
)

echo [MCP] Khong tim thay Python. Hay cai Python 3.11 tro len tren may server. 1>&2
if "%KH_MCP_INTERACTIVE%"=="1" pause
exit /b 1

:done
if errorlevel 1 (
  echo [MCP] MCP server da dung do co loi. 1>&2
  echo [MCP] Chay de xem chi tiet: python mcp_server.py --self-test 1>&2
  if "%KH_MCP_INTERACTIVE%"=="1" pause
  exit /b 1
)
exit /b 0
