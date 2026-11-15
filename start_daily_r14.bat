@echo off
rem GF daily retest launcher (round 14, item 8.2). Local only.
setlocal
cd /d "%~dp0server"
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
set GF_MANIFEST=ResConfigLocal
set GF_DAILY=1
if not exist logs mkdir logs
start "gfserver" /min cmd /c "python gfserver.py >> logs\r14_daily_stdout.log 2>&1"
endlocal
