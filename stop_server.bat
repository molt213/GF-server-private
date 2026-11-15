@echo off
setlocal
if not defined GF_HTTP_PORT set "GF_HTTP_PORT=80"
if not defined GF_HTTPS_PORT set "GF_HTTPS_PORT=443"
set "GF_PORTS=%GF_HTTP_PORT%,%GF_HTTPS_PORT%"
rem ============================================================
rem  GF private server - one-click stop
rem  Kills the listeners on GF_HTTP_PORT/GF_HTTPS_PORT plus their python
rem  parent, then waits until the ports are actually free so start_server.bat
rem  can bind.
rem ============================================================
chcp 65001 >nul
powershell -NoProfile -Command "$p = Get-NetTCPConnection -LocalPort %GF_PORTS% -State Listen -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique; if(-not $p){ Write-Host 'no listener on %GF_PORTS%'; exit 0 }; foreach($q in $p){ $pp = (Get-CimInstance Win32_Process -Filter ('ProcessId=' + $q)).ParentProcessId; Stop-Process -Id $q -Force -ErrorAction SilentlyContinue; Write-Host ('stopped listener pid ' + $q); if($pp){ $cmd = (Get-CimInstance Win32_Process -Filter ('ProcessId=' + $pp) -ErrorAction SilentlyContinue).CommandLine; if($cmd -and $cmd -like '*gfserver.py*'){ Stop-Process -Id $pp -Force -ErrorAction SilentlyContinue; Write-Host ('stopped parent pid ' + $pp) } } }; for($i=0; $i -lt 30; $i++){ Start-Sleep -Milliseconds 300; $c = Get-NetTCPConnection -LocalPort %GF_PORTS% -State Listen -ErrorAction SilentlyContinue; if(-not $c){ Write-Host 'port %GF_PORTS% free'; break } }"
echo [gfserver] remaining listeners:
netstat -ano | findstr /C:":%GF_HTTP_PORT% " | findstr /C:"LISTENING"
