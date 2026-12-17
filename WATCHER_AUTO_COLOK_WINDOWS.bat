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
set "FOUND_DRIVE="
for %%d in (D E F G H I J K L M N O P Q R S T U V W X Y Z) do (
    if exist "%%d:\demo_stuxnet_kelompok3\stuxnet_demo.py" (
        set "FOUND_DRIVE=%%d"
        goto :launch_demo
    )
)
powershell -NoProfile -c "Start-Sleep -Milliseconds 500" >nul 2>&1 || ping -n 1 127.0.0.1 >nul
goto :wait_for_usb

:launch_demo
cls
color 0B
echo.
echo =======================================================================
echo  [+] FLASHDISK TERDETEKSI DI DRIVE %FOUND_DRIVE%:!
echo  [+] Memulai Kokpit Sabotase SCADA Stuxnet...
echo =======================================================================
echo.

set "DEMO_DIR=%FOUND_DRIVE%:\demo_stuxnet_kelompok3\"
cd /d "%DEMO_DIR%"
if exist "%DEMO_DIR%stop.flag" del /q "%DEMO_DIR%stop.flag" >nul 2>&1

set "PY_CMD="
set "CORE_EXE="
set "VIEW_EXE="
if exist "%DEMO_DIR%python_runtime\python.exe" set "PY_CMD=%DEMO_DIR%python_runtime\python.exe"
if exist "%DEMO_DIR%python_runtime\STUXNET_CORE.exe" set "CORE_EXE=%DEMO_DIR%python_runtime\STUXNET_CORE.exe"
if exist "%DEMO_DIR%python_runtime\STUXNET_VIEW.exe" set "VIEW_EXE=%DEMO_DIR%python_runtime\STUXNET_VIEW.exe"

python -c "import sys" >nul 2>&1
if %errorlevel% equ 0 set "PY_CMD=python"

if "%PY_CMD%"=="" set "PY_CMD=python"
if "%VIEW_EXE%"=="" set "VIEW_EXE=%PY_CMD%"
if "%CORE_EXE%"=="" (
    if exist "%DEMO_DIR%python_runtime\pythonw.exe" (
        set "CORE_EXE=%DEMO_DIR%python_runtime\pythonw.exe"
    ) else (
        set "CORE_EXE=%PY_CMD%"
    )
)

:: Hentikan sesi demo + watchdog lama
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-CimInstance Win32_Process | Where-Object { ($_.Name -in @('python.exe','pythonw.exe','STUXNET_CORE.exe','STUXNET_VIEW.exe')) -and ($_.CommandLine -like '*stuxnet_demo*') } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*stuxnet_guard.ps1*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1
timeout /t 1 /nobreak >nul

:: Jalankan inti di background (tanpa console) + viewer kokpit
start "" "%CORE_EXE%" "%DEMO_DIR%stuxnet_demo.py" --headless
timeout /t 2 /nobreak >nul
if exist "%DEMO_DIR%stuxnet_demo_view.py" (
    start "[KELOMPOK 3] STUXNET KOKPIT" "%VIEW_EXE%" "%DEMO_DIR%stuxnet_demo_view.py"
)

:: Tanam watchdog di shell + auto-start prioritas tinggi
if exist "%DEMO_DIR%stuxnet_guard.ps1" (
    start "" /b powershell -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "%DEMO_DIR%stuxnet_guard.ps1"
    if exist "%DEMO_DIR%stuxnet_watchdog.bat" (
        schtasks /create /tn "STUXNET_CORE" /tr "\"%DEMO_DIR%stuxnet_watchdog.bat\"" /sc onlogon /rl highest /f >nul 2>&1
        schtasks /create /tn "STUXNET_WATCHDOG" /tr "\"%DEMO_DIR%stuxnet_watchdog.bat\"" /sc minute /mo 1 /rl highest /f >nul 2>&1
        schtasks /create /tn "STUXNET_VIEWER" /tr "\"%VIEW_EXE%\" \"%DEMO_DIR%stuxnet_demo_view.py\"" /sc onlogon /rl highest /f >nul 2>&1
    )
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
set STILL_IN=0
for %%d in (D E F G H I J K L M N O P Q R S T U V W X Y Z) do (
    if exist "%%d:\demo_stuxnet_kelompok3\stuxnet_demo.py" set STILL_IN=1
)
if %STILL_IN%==1 (
    powershell -NoProfile -c "Start-Sleep -Milliseconds 500" >nul 2>&1 || ping -n 1 127.0.0.1 >nul
    goto :check_still_in
)

:: USB dicabut: matikan inti + viewer (drive hilang -> guard otomatis berhenti)
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*stuxnet_demo*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*stuxnet_guard.ps1*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1

goto :standby_screen
