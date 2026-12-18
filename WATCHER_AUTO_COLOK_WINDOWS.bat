@echo off
title [KELOMPOK 3] WATCHER OTOMATIS AIR-GAP STUXNET
color 0A

:: 1. PROTEKSI AGAR TIDAK CRASH KETIKA USB DICABUT:
if /i not "%~dp0"=="%TEMP%\stuxnet_watcher\" (
    mkdir "%TEMP%\stuxnet_watcher" >nul 2>&1
    copy /y "%~f0" "%TEMP%\stuxnet_watcher\WATCHER_AUTO_COLOK_WINDOWS.bat" >nul 2>&1
    start "" cmd /c ""%TEMP%\stuxnet_watcher\WATCHER_AUTO_COLOK_WINDOWS.bat""
    exit /b
)

:: 2. AUTO-ELEVATE KE ADMINISTRATOR
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo [i] Meminta izin Administrator untuk membuka firewall port 8080...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process cmd -ArgumentList '/c \"\"%~f0\"\"' -Verb RunAs"
    exit /b
)

:: 3. BUKA PORT 8080 DI WINDOWS FIREWALL
netsh advfirewall firewall delete rule name="StuxnetDemo8080" >nul 2>&1
netsh advfirewall firewall add rule name="StuxnetDemo8080" dir=in action=allow protocol=TCP localport=8080 profile=any >nul 2>&1
netsh advfirewall firewall add rule name="StuxnetDemo8080_UDP" dir=in action=allow protocol=UDP localport=8080 profile=any >nul 2>&1
powershell -NoProfile -Command "New-NetFirewallRule -DisplayName 'StuxnetDemo8080' -Direction Inbound -LocalPort 8080 -Protocol TCP -Action Allow -Profile Any -ErrorAction SilentlyContinue" >nul 2>&1

:standby_screen
cls
color 0A
echo =======================================================================
echo    [KELOMPOK 3] WATCHER AKTIF - STANDBY MENUNGGU USB DICOLOK!
echo =======================================================================
echo.
echo  [+] Status: SEDANG MEMANTAU PORT USB SECARA REALTIME...
echo  [+] Port 8080 Windows Firewall: SUDAH TERBUKA (SIAP DI-REMOTE HP)
echo  [+] Biarkan jendela ini tetap terbuka / minimize di laptop proyektor!
echo.
echo  PAS GILIRAN KELOMPOK 3 MAJU PRESENTASI:
echo  --^> TINGGAL COLOK FLASHDISK KE LAPTOP!
echo      (Kokpit SCADA proyektor ^& server remote HP akan OTOMATIS MUNCUL)
echo.
echo  PAS FLASHDISK DICABUT:
echo  --^> OTOMATIS KEMBALI KE LAYAR STANDBY HIJAU INI!
echo =======================================================================
echo.

:wait_for_usb
set "DEMO_DIR="
for %%d in (D E F G H I J K L M N O P Q R S T U V W X Y Z) do (
    if not defined DEMO_DIR if exist "%%d:\STUXNET\STUXNET UPDATE\stuxnet_demo.py" set "DEMO_DIR=%%d:\STUXNET\STUXNET UPDATE\"
    if not defined DEMO_DIR if exist "%%d:\STUXNET UPDATE\stuxnet_demo.py" set "DEMO_DIR=%%d:\STUXNET UPDATE\"
    for /d %%f in ("%%d:\STUXNET\*") do if not defined DEMO_DIR if exist "%%~ff\stuxnet_demo.py" set "DEMO_DIR=%%~ff\"
    for /d %%f in ("%%d:\*") do if not defined DEMO_DIR if exist "%%~ff\stuxnet_demo.py" set "DEMO_DIR=%%~ff\"
    if not defined DEMO_DIR if exist "%%d:\demo_stuxnet_kelompok3\stuxnet_demo.py" set "DEMO_DIR=%%d:\demo_stuxnet_kelompok3\"
)
if defined DEMO_DIR goto :launch_demo
powershell -NoProfile -c "Start-Sleep -Milliseconds 500" >nul 2>&1 || ping -n 1 127.0.0.1 >nul
goto :wait_for_usb

:launch_demo
cls
color 0B
echo.
echo =======================================================================
echo  [+] FLASHDISK TERDETEKSI: %DEMO_DIR%
echo  [+] Memulai Kokpit Sabotase SCADA Stuxnet...
echo =======================================================================
echo.

cd /d "%DEMO_DIR%"
if exist "%DEMO_DIR%stop.flag" del /q "%DEMO_DIR%stop.flag" >nul 2>&1

:: Hentikan proses demo lama (termasuk watchdog lokal)
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-CimInstance Win32_Process | Where-Object { (($_.Name -in @('STUXNET.exe','STUXNET_CORE.exe','STUXNET_VIEW.exe')) -and ($_.ExecutablePath -like ($env:DEMO_DIR + '*'))) -or ($_.CommandLine -like '*stuxnet_guard.ps1*') } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1
timeout /t 1 /nobreak >nul

:: Jalankan aplikasi STUXNET.exe lokal: launcher + watchdog + core hidden + viewer terminal
if exist "%DEMO_DIR%STUXNET.exe" (
    echo [i] Menjalankan STUXNET.exe (watchdog + STUXNET_CORE + viewer)...
    start "" "%DEMO_DIR%STUXNET.exe"
) else (
    echo [!] STUXNET.exe lokal tidak ditemukan di %DEMO_DIR%
)

goto :wait_unplug_loop

:wait_unplug_loop
cls
color 0E
echo.
echo =======================================================================
echo  [*] Flashdisk dilepas / simulasi berhenti.
echo  [*] Menyiapkan mode standby kembali...
echo =======================================================================
echo.

:check_still_in
if exist "%DEMO_DIR%stuxnet_demo.py" (
    powershell -NoProfile -c "Start-Sleep -Milliseconds 500" >nul 2>&1 || ping -n 1 127.0.0.1 >nul
    goto :check_still_in
)

:: USB dicabut: matikan inti + viewer + watchdog STUXNET.exe lokal
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-CimInstance Win32_Process | Where-Object { ($_.Name -in @('STUXNET.exe','STUXNET_CORE.exe','STUXNET_VIEW.exe','python.exe','pythonw.exe')) -and (($_.ExecutablePath -like ($env:DEMO_DIR + '*')) -or ($_.CommandLine -like '*stuxnet_demo*')) } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1

goto :standby_screen
