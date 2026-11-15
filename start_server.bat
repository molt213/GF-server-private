@echo off
rem ============================================================
rem  GF private server - one-click start (local research only)
rem  Usage: double-click this file, or run start_server.bat
rem  Requires: Python 3.8+ on PATH
rem ============================================================
setlocal
cd /d "%~dp0server"
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
chcp 65001 >nul

rem ---- listen address / ports / public base (defaults keep legacy behavior) ----
rem Child python inherits these; set them before the spawn below.
if not defined GF_BIND_HOST set "GF_BIND_HOST=127.0.0.1"
if not defined GF_HTTP_PORT set "GF_HTTP_PORT=80"
if not defined GF_HTTPS_PORT set "GF_HTTPS_PORT=443"
if not defined GF_PUBLIC_HOST set "GF_PUBLIC_HOST=10.0.2.2"
set "GF_PORTS=%GF_HTTP_PORT%,%GF_HTTPS_PORT%"
if not defined GF_PUBLIC_ADDR (
  set "GF_PUBLIC_ADDR=http://%GF_PUBLIC_HOST%"
  if not "%GF_HTTP_PORT%"=="80" set "GF_PUBLIC_ADDR=http://%GF_PUBLIC_HOST%:%GF_HTTP_PORT%"
)
rem Optional cert overrides pass through untouched: GF_CERT / GF_KEY / GF_CERT_DIR

rem Resource manifest: use the current live manifest ResConfigLocal.
rem Full download (~5.6GB):  set GF_MANIFEST=ResConfigLocal.fulltrimmed.bak
rem Skip download:           set GF_MANIFEST=ResConfigLocal.cleared.bak
set GF_MANIFEST=ResConfigLocal

rem Daily mode: gray zone / daily map / event buffs. Without it Daily/index
rem returns an empty shell and the gray zone shows no spots at all.
set GF_DAILY=1

rem Refuse to start while the configured ports are occupied. Windows allows a
rem second process to bind the same port; two servers would race on l1.json.
powershell -NoProfile -Command "$c=Get-NetTCPConnection -LocalPort %GF_PORTS% -State Listen -ErrorAction SilentlyContinue; if($c){exit 1}else{exit 0}"
if errorlevel 1 (
  echo [gfserver] port %GF_PORTS% is already listening; refusing to start a second instance.
  echo [gfserver] run stop_server.bat first if this is a stale instance.
  powershell -NoProfile -Command "Get-NetTCPConnection -LocalPort %GF_PORTS% -State Listen -ErrorAction SilentlyContinue | Select-Object LocalPort,OwningProcess"
  pause
  exit /b 1
)

if not exist logs mkdir logs
echo [gfserver] starting... log: server\logs\server_stdout.log
start "gfserver" /min cmd /c "python gfserver.py >> logs\server_stdout.log 2>&1"

set "SRVPID="
for /l %%i in (1,1,10) do (
  ping -n 2 127.0.0.1 >nul
  if not defined SRVPID (
    for /f %%p in ('powershell -NoProfile -Command "(Get-NetTCPConnection -LocalPort %GF_HTTP_PORT% -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty OwningProcess)"') do set "SRVPID=%%p"
  )
)
if not defined SRVPID (
  echo [gfserver] failed: port %GF_HTTP_PORT% is not listening. Last log lines:
  powershell -NoProfile -Command "Get-Content -Tail 20 'logs\server_stdout.log'"
  pause
  exit /b 1
)
set "SHOW_HOST=%GF_BIND_HOST%"
if "%GF_BIND_HOST%"=="0.0.0.0" set "SHOW_HOST=%GF_PUBLIC_HOST%"
echo [gfserver] ready: http://%SHOW_HOST%:%GF_HTTP_PORT%  https://%SHOW_HOST%:%GF_HTTPS_PORT%  (pid %SRVPID%)
echo [gfserver] in the emulator, point %GF_PUBLIC_HOST% at this PC (MuMu default works).

rem The emulator loses the custom CA on every boot (it lives in a tmpfs inside
rem the zygote namespace), which shows up as "failed to get server list".
rem Re-install it here so a plain start_server.bat is enough.
call "%~dp0device_prep.bat"

endlocal
