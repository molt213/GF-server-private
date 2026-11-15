@echo off
rem ============================================================
rem  GF private server - device setup (kept as the documented entry point)
rem  The real work lives in device_prep.bat so this script and
rem  start_server.bat cannot drift apart. This wrapper forces a full
rem  reinstall (hosts + CA + placeholder videos).
rem  Usage: double-click while the emulator is running.
rem ============================================================
chcp 65001 >nul
call "%~dp0device_prep.bat" --force
