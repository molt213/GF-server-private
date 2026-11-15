@echo off
rem ============================================================
rem  GF private server - device prep (MuMu emulator, root needed)
rem  Idempotent: checks first, only installs what is missing.
rem    1) hosts: all private-server domains -> GF_PUBLIC_HOST (default 10.0.2.2)
rem    2) CA into apex(conscrypt) + zygote namespace + legacy store
rem    3) two placeholder .usm files for dorm gacha playback
rem  Usage: device_prep.bat            (skip if already prepared)
rem         device_prep.bat --force    (reinstall unconditionally)
rem  Called automatically by start_server.bat.
rem ============================================================
setlocal
chcp 65001 >nul
set "SERIAL=127.0.0.1:16384"
rem /system/etc/hosts only accepts an IP (no domain and no :port).
rem 10.0.2.2 is the fixed host alias inside MuMu; GF_PUBLIC_HOST overrides it.
set "HOST=10.0.2.2"
if defined GF_PUBLIC_HOST set "HOST=%GF_PUBLIC_HOST%"
if not defined GF_CERT_DIR set "GF_CERT_DIR=%~dp0server\certs"
set "CA=%GF_CERT_DIR%\gf_ca.pem"
rem Old sunborngame domains are kept; the three molt213.top names match the
rem patched client (hosts list in D:\claude\gf\patch_plan.json).
set "HOSTS_DOMAINS=gf-cn.cdn.sunborngame.com gfcn-transit.gw.sunborngame.com gfcn-transit.ly.sunborngame.com gfcn-transitheart-gw.sunborngame.com gfcn-game.gw.merge.sunborngame.com gf-report-data-jp-api.sunborngame.com gf-report-data-cn-api.sunborngame.com gf-cn.oss-cn-beijing.aliyuncs.com gf-cn.oss.aliyuncs.com gfcn-transit01.molt213.top oss-gfcn-beijing.molt213.top cdn-gfcn.molt213.top"
set "PKG=com.sunborn.girlsfrontline.cn"
set "FORCE="
if /i "%~1"=="--force" set "FORCE=1"

rem ---------- locate adb ----------
set "ADB="
if exist "%~dp0adb.exe" set "ADB=%~dp0adb.exe"
if not defined ADB if exist "E:\Program Files\Netease\MuMu\nx_main\adb.exe" set "ADB=E:\Program Files\Netease\MuMu\nx_main\adb.exe"
if not defined ADB if exist "D:\android-sdk\platform-tools\adb.exe" set "ADB=D:\android-sdk\platform-tools\adb.exe"
if not defined ADB for /f "delims=" %%p in ('where adb 2^>nul') do if not defined ADB set "ADB=%%p"
if not defined ADB (
  echo [device] adb not found - device prep skipped.
  echo [device] set ADB manually in this file if you use another SDK path.
  exit /b 0
)

rem ---------- device present? ----------
"%ADB%" devices > "%TEMP%\gf_dev.txt" 2>nul
findstr /c:"%SERIAL%" "%TEMP%\gf_dev.txt" >nul
if errorlevel 1 (
  "%ADB%" connect %SERIAL% >nul 2>&1
  ping -n 2 127.0.0.1 >nul
  "%ADB%" devices > "%TEMP%\gf_dev.txt" 2>nul
)
findstr /c:"%SERIAL%" "%TEMP%\gf_dev.txt" >nul
if errorlevel 1 (
  echo [device] emulator %SERIAL% not connected - device prep skipped.
  echo [device] start MuMu first, then run start_server.bat again.
  exit /b 0
)

"%ADB%" -s %SERIAL% root >nul 2>&1
"%ADB%" -s %SERIAL% wait-for-device
ping -n 3 127.0.0.1 >nul

rem ---------- already prepared? ----------
if not defined FORCE (
  "%ADB%" -s %SERIAL% shell "for h in %HOSTS_DOMAINS%; do grep -q \"^%HOST% $h$\" /system/etc/hosts || exit 1; done; nsenter -t $(pidof zygote64) -m -- ls /apex/com.android.conscrypt/cacerts/c05d588b.0 >/dev/null 2>&1 && echo PREP_OK" > "%TEMP%\gf_prep_chk.txt" 2>nul
  findstr /c:"PREP_OK" "%TEMP%\gf_prep_chk.txt" >nul
  if not errorlevel 1 (
    echo [device] already prepared: hosts + CA in zygote trust store.
    goto :videos
  )
)

echo [device] hosts: private-server domains -^> %HOST% ...
"%ADB%" -s %SERIAL% shell "for h in %HOSTS_DOMAINS%; do sed -i \"/[[:space:]]$h$/d\" /system/etc/hosts; echo \"%HOST% $h\" >> /system/etc/hosts; done"

echo [device] CA: build a trust-store snapshot that includes gf_ca ...
"%ADB%" -s %SERIAL% push "%CA%" /sdcard/gf_ca.pem
"%ADB%" -s %SERIAL% shell "rm -rf /data/local/tmp/gf_cacerts_full; mkdir -p /data/local/tmp/gf_cacerts_full; cp /apex/com.android.conscrypt/cacerts/* /data/local/tmp/gf_cacerts_full/ 2>/dev/null; cp /sdcard/gf_ca.pem /data/local/tmp/gf_cacerts_full/c05d588b.0; chmod 644 /data/local/tmp/gf_cacerts_full/*"

echo [device] CA: shell namespace ...
"%ADB%" -s %SERIAL% shell "mount | grep -q 'tmpfs on /apex/com.android.conscrypt/cacerts' || mount -t tmpfs tmpfs /apex/com.android.conscrypt/cacerts; cp /data/local/tmp/gf_cacerts_full/* /apex/com.android.conscrypt/cacerts/; chmod 644 /apex/com.android.conscrypt/cacerts/*"

echo [device] CA: zygote namespace ^(what the game sees^) ...
"%ADB%" -s %SERIAL% shell "Z=$(pidof zygote64); [ -n \"$Z\" ] && nsenter -t $Z -m -- mount -t tmpfs tmpfs /apex/com.android.conscrypt/cacerts && nsenter -t $Z -m -- cp /data/local/tmp/gf_cacerts_full/* /apex/com.android.conscrypt/cacerts/ && nsenter -t $Z -m -- chmod 644 /apex/com.android.conscrypt/cacerts/* && echo zygote-ca-ok"

echo [device] CA: legacy /system/etc/security/cacerts ...
"%ADB%" -s %SERIAL% shell "mount -o rw,remount /system 2>/dev/null; mkdir -p /system/etc/security/cacerts; cp /sdcard/gf_ca.pem /system/etc/security/cacerts/c05d588b.0; chmod 644 /system/etc/security/cacerts/c05d588b.0"

echo [device] self-check ...
"%ADB%" -s %SERIAL% shell "ls /apex/com.android.conscrypt/cacerts/c05d588b.0 /system/etc/security/cacerts/c05d588b.0 >/dev/null 2>&1 && echo CERT_OK || echo CERT_MISSING"
"%ADB%" -s %SERIAL% shell "echo -n 'cert count in zygote: '; nsenter -t $(pidof zygote64) -m -- ls /apex/com.android.conscrypt/cacerts | wc -l"

rem the running game keeps the old trust store: kill it so it re-inherits
"%ADB%" -s %SERIAL% shell "am force-stop %PKG%"

:videos
rem placeholders for dorm gacha playback (missing -> Show NRE black screen)
set "VDIR=/sdcard/Android/data/%PKG%/files/Android/New"
"%ADB%" -s %SERIAL% shell "mkdir -p %VDIR%; [ -f %VDIR%/GLN_GC_white.usm ] || : > %VDIR%/GLN_GC_white.usm; [ -f %VDIR%/GLN_GC_rainbow.usm ] || : > %VDIR%/GLN_GC_rainbow.usm"

rem boss capture videos: official PC client <Name>_buhuo.usm.bytes -> <Name>_buhuo.usm
rem best effort: no source folder (PC client not installed) -> skip, keep going
if not defined GSRC set "GSRC=D:\steam\steamapps\common\GIRLS' FRONTLINE\GrilsFrontLine_Data\StreamingAssets\Res\Pc"
if exist "%GSRC%\*_buhuo.usm.bytes" (
  echo [device] boss videos from "%GSRC%" ...
  for %%f in ("%GSRC%\*_buhuo.usm.bytes") do (
    "%ADB%" -s %SERIAL% push "%%~ff" "%VDIR%/%%~nf" >nul 2>&1
  )
  echo [device] boss videos: pushed.
) else (
  echo [device] boss videos: source folder not found - skipped.
)

echo [device] ready. If the game still says 'failed to get server list':
echo [device]   1. the emulator must reach %HOST% -^> this PC
echo [device]   2. fully restart the game after this script force-stopped it
echo [device]   3. server\logs\requests.log should show 'oss config ... ResConfigLocal'
endlocal
