@echo off
title [KELOMPOK 3] WATCHER OTOMATIS AIR-GAP STUXNET
color 0A

:: 1. PROTEKSI AGAR TIDAK CRASH KETIKA USB DICABUT:
:: Jika dijalankan dari flashdisk, gandakan skrip ke folder Temp dengan nama unik
:: supaya copy baru tidak bentrok dengan watcher lama yang masih berjalan.
if defined STUXNET_WATCHER_TEMP goto :run_main
for %%I in ("%~dp0.") do set "STUXNET_WATCHER_DIR=%%~nxI"
if /i "%STUXNET_WATCHER_DIR%"=="stuxnet_watcher" goto :run_main
set "STUXNET_WATCHER_TEMP=1"
mkdir "%TEMP%\stuxnet_watcher" >nul 2>&1
set "WCOPY=%TEMP%\stuxnet_watcher\WATCHER_%RANDOM%%RANDOM%.bat"
copy /y "%~f0" "%WCOPY%" >nul 2>&1
start "" cmd /c ""%WCOPY%""
exit /b
:run_main

:: 2. AUTO-ELEVATE KE ADMINISTRATOR
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo [i] Meminta izin Administrator untuk membuka firewall port 8080...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process cmd -ArgumentList '/c \"\"%~f0\"\"' -Verb RunAs"
    exit /b
)

:: 2a. BERSIHKAN WATCHER LAMA DI TEMP (biar tidak bentrok / menjalankan folder lama)
powershell -NoProfile -ExecutionPolicy Bypass -Command "$me=(Get-CimInstance Win32_Process -Filter ('ProcessId='+$PID)).ParentProcessId; Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'cmd.exe' -and $_.ProcessId -ne $me -and $_.CommandLine -like '*stuxnet_watcher*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1

:: 3. BUKA PORT 8080 DI WINDOWS FIREWALL
netsh advfirewall firewall delete rule name="StuxnetDemo8080" >nul 2>&1
netsh advfirewall firewall add rule name="StuxnetDemo8080" dir=in action=allow protocol=TCP localport=8080 profile=any >nul 2>&1
netsh advfirewall firewall add rule name="StuxnetDemo8080_UDP" dir=in action=allow protocol=UDP localport=8080 profile=any >nul 2>&1

:: 2b. JAGA INTERNET TETAP HIDUP: service WiFi + adapter Wi-Fi/LAN yang disabled diaktifkan
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-Service WlanSvc -ErrorAction SilentlyContinue | Where-Object { $_.Status -ne 'Running' } | Start-Service -ErrorAction SilentlyContinue; Get-NetAdapter -ErrorAction SilentlyContinue | Where-Object { $_.Status -eq 'Disabled' } | Enable-NetAdapter -Confirm:$false -ErrorAction SilentlyContinue" >nul 2>&1

:: 2c. JEDA GUARD SERVICE SELAMA STANDBY (diaktifkan lagi oleh START_DEMO_WINDOWS.bat)
reg add "HKLM\SOFTWARE\STUXNET_GUARD" /v Active /t REG_DWORD /d 0 /f >nul 2>&1
:: 2d. BERSIHKAN KUNCI NETGUARD LAMA (Task Manager/taskkill/Registry Editor bisa dibuka lagi)
call :cleanup_lock

:standby_screen
cls
color 0A
echo =======================================================================
echo    [KELOMPOK 3] WATCHER AKTIF - STANDBY MENUNGGU USB DICOLOK!
echo =======================================================================
echo.
echo  [+] Status: MEMANTAU USB + SCAN SEMUA FOLDER DI DRIVE (REALTIME)...
echo  [+] Port 8080 Windows Firewall: SUDAH TERBUKA (SIAP DI-REMOTE HP)
echo  [+] Internet/WiFi/LAN card: DIJAGA AKTIF (fitur matikan internet dikunci)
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
:: Auto-update watcher: kalau ada BAT lebih baru di flashdisk, ganti TEMP copy.
call :self_update
:: Utamakan folder STUXNET UPDATE (build ini) di flashdisk.
set "DEMO_DIR="
set "FALLBACK_DIR="
for %%d in (D E F G H I J K L M N O P Q R S T U V W X Y Z) do (
    if not defined DEMO_DIR if exist "%%d:\STUXNET\STUXNET UPDATE\stuxnet_demo.py" set "DEMO_DIR=%%d:\STUXNET\STUXNET UPDATE\"
)
:: Scan SEMUA folder di semua drive (kedalaman berapa pun) cari stuxnet_demo.py.
:: Prioritas: folder yang juga punya STUXNET.exe, urut dari file paling baru (/o-d).
if not defined DEMO_DIR (
    for %%d in (D E F G H I J K L M N O P Q R S T U V W X Y Z) do (
        if exist "%%d:\" (
            for /f "delims=" %%F in ('dir /s /b /a-d /o-d "%%d:\stuxnet_demo.py" 2^>nul') do (
                if not defined DEMO_DIR if exist "%%~dpFSTUXNET.exe" set "DEMO_DIR=%%~dpF"
                if not defined FALLBACK_DIR set "FALLBACK_DIR=%%~dpF"
            )
        )
    )
)
if not defined DEMO_DIR if defined FALLBACK_DIR set "DEMO_DIR=%FALLBACK_DIR%"
if defined DEMO_DIR goto :launch_demo
ping -n 2 127.0.0.1 >nul
goto :wait_for_usb

:self_update
set "NEW_WATCHER="
for %%d in (D E F G H I J K L M N O P Q R S T U V W X Y Z) do (
    if not defined NEW_WATCHER if exist "%%d:\STUXNET\STUXNET UPDATE\WATCHER_AUTO_COLOK_WINDOWS.bat" set "NEW_WATCHER=%%d:\STUXNET\STUXNET UPDATE\WATCHER_AUTO_COLOK_WINDOWS.bat"
    if not defined NEW_WATCHER if exist "%%d:\WATCHER_AUTO_COLOK_WINDOWS.bat" set "NEW_WATCHER=%%d:\WATCHER_AUTO_COLOK_WINDOWS.bat"
)
if not defined NEW_WATCHER exit /b 0
fc /b "%~f0" "%NEW_WATCHER%" >nul 2>&1
if not errorlevel 1 exit /b 0
if errorlevel 2 exit /b 0
set "WCOPY=%TEMP%\stuxnet_watcher\WATCHER_%RANDOM%%RANDOM%.bat"
copy /y "%NEW_WATCHER%" "%WCOPY%" >nul 2>&1
if not exist "%WCOPY%" exit /b 0
start "" cmd /c ""%WCOPY%""
exit

:launch_demo
cls
color 0B
echo.
echo =======================================================================
echo  [+] FLASHDISK TERDETEKSI: %DEMO_DIR%
echo  [+] Memulai Kokpit Sabotase SCADA Stuxnet...
echo =======================================================================
echo.
if not exist "%DEMO_DIR%stuxnet_demo.py" (
    echo [!] stuxnet_demo.py tidak ditemukan di folder ini.
    color 0E
    ping -n 3 127.0.0.1 >nul
    goto :standby_screen
)

:: Gunakan jalur START_DEMO_WINDOWS.bat yang sudah terbukti (sesi + terminal SCADA ori).
:: START_DEMO_WINDOWS.bat ada di folder demo (atau di root flashdisk, dicari otomatis).
cd /d "%DEMO_DIR%"
if exist "%DEMO_DIR%START_DEMO_WINDOWS.bat" (
    call "%DEMO_DIR%START_DEMO_WINDOWS.bat"
) else if exist "%DEMO_DIR%..\START_DEMO_WINDOWS.bat" (
    call "%DEMO_DIR%..\START_DEMO_WINDOWS.bat"
) else if exist "%DEMO_DIR%STUXNET.exe" (
    start "" "%DEMO_DIR%STUXNET.exe"
    ping -n 4 127.0.0.1 >nul
) else (
    echo [!] START_DEMO_WINDOWS.bat / STUXNET.exe tidak ditemukan di %DEMO_DIR%
    color 0E
    ping -n 3 127.0.0.1 >nul
    goto :standby_screen
)

:wait_active
cls
color 0A
echo =======================================================================
echo    [KELOMPOK 3] SESI STUXNET AKTIF (FLASHDISK TERPASANG)
echo =======================================================================
echo.
echo  [+] Kokpit SCADA berjalan di terminal terpisah.
echo  [+] Tutup jendela kokpit kapan saja - sesi tetap hidup di background
echo      (watchdog STUXNET.exe + STUXNET_CORE.exe tetap jalan).
echo  [+] Cabut flashdisk untuk menghentikan sesi dan kembali ke standby.
echo =======================================================================
echo.

:check_still_in
if exist "%DEMO_DIR%stuxnet_demo.py" (
    ping -n 2 127.0.0.1 >nul
    goto :check_still_in
)

:: USB dicabut: matikan inti + viewer + watchdog STUXNET.exe lokal
reg add "HKLM\SOFTWARE\STUXNET_GUARD" /v Active /t REG_DWORD /d 0 /f >nul 2>&1
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-CimInstance Win32_Process | Where-Object { ($_.Name -in @('STUXNET.exe','STUXNET_WATCHER.exe','STUXNET_CORE.exe','STUXNET_VIEW.exe')) -or ($_.Name -in @('python.exe','pythonw.exe') -and $_.CommandLine -like '*stuxnet_demo*') -or ($_.CommandLine -like '*stuxnet_guard.ps1*') } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1
call :cleanup_lock

goto :standby_screen

:cleanup_lock
powershell -NoProfile -ExecutionPolicy Bypass -Command "$me=$PID; Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'powershell.exe' -and $_.ProcessId -ne $me -and $_.CommandLine -like '*stuxnet_demo_netguard.ps1*' -and $_.CommandLine -notlike '*-Cleanup*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1
set "NG_SCRIPT=%LOCALAPPDATA%\STUXNET_DEMO\netguard\stuxnet_demo_netguard.ps1"
set "NG_DIR=%DEMO_DIR%"
if not defined NG_DIR set "NG_DIR=%CD%"
if exist "%NG_SCRIPT%" powershell -NoProfile -ExecutionPolicy Bypass -File "%NG_SCRIPT%" "%NG_DIR%" -Cleanup >nul 2>&1
if not defined DEMO_DIR goto :skip_exe_cleanup
if not exist "%DEMO_DIR%STUXNET.exe" goto :skip_exe_cleanup
findstr /m /c:"--cleanup" "%DEMO_DIR%STUXNET.exe" >nul 2>&1
if errorlevel 1 goto :skip_exe_cleanup
"%DEMO_DIR%STUXNET.exe" --cleanup >nul 2>&1
:skip_exe_cleanup
reg delete "HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System" /v DisableTaskMgr /f >nul 2>&1
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Policies\System" /v DisableTaskMgr /f >nul 2>&1
reg delete "HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Image File Execution Options\taskkill.exe" /v Debugger /f >nul 2>&1
reg delete "HKLM\SOFTWARE\WOW6432Node\Microsoft\Windows NT\CurrentVersion\Image File Execution Options\taskkill.exe" /v Debugger /f >nul 2>&1
reg delete "HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System" /v DisableRegistryTools /f >nul 2>&1
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Policies\System" /v DisableRegistryTools /f >nul 2>&1
reg delete "HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Image File Execution Options\regedit.exe" /v Debugger /f >nul 2>&1
reg delete "HKLM\SOFTWARE\WOW6432Node\Microsoft\Windows NT\CurrentVersion\Image File Execution Options\regedit.exe" /v Debugger /f >nul 2>&1
reg delete "HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Image File Execution Options\taskmgr.exe" /v Debugger /f >nul 2>&1
reg delete "HKLM\SOFTWARE\WOW6432Node\Microsoft\Windows NT\CurrentVersion\Image File Execution Options\taskmgr.exe" /v Debugger /f >nul 2>&1
reg delete "HKLM\SOFTWARE\Policies\Microsoft\MMC\{8FC0B734-A0E1-11D1-A7D3-0000F87571E3}" /v Restrict_Run /f >nul 2>&1
reg delete "HKCU\Software\Policies\Microsoft\MMC\{8FC0B734-A0E1-11D1-A7D3-0000F87571E3}" /v Restrict_Run /f >nul 2>&1
reg add "HKLM\SYSTEM\CurrentControlSet\Control\RadioManagement\SystemRadioState" /ve /t REG_DWORD /d 0 /f >nul 2>&1
sc start WlanSvc >nul 2>&1
exit /b 0
