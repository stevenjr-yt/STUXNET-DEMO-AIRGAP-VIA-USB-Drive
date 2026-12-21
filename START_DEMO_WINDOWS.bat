@echo off
title [KELOMPOK 3] SIMULASI SABOTASE STUXNET & SCADA AIR-GAP
color 0B

:: 1. AUTO-ELEVATE KE ADMINISTRATOR (AGAR FIREWALL PORT 8080 PASTI DIBUKA WINDOWS)
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo [i] Meminta izin Administrator agar Port 8080 bisa diakses dari HP / Laptop lain...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process cmd -ArgumentList '/c \"\"%~f0\"\"' -Verb RunAs"
    exit /b
)

:: 2. BUKA PORT 8080 DI WINDOWS FIREWALL (SEMUA PROFIL: PUBLIC, PRIVATE, DOMAIN)
netsh advfirewall firewall delete rule name="StuxnetDemo8080" >nul 2>&1
netsh advfirewall firewall add rule name="StuxnetDemo8080" dir=in action=allow protocol=TCP localport=8080 profile=any >nul 2>&1
netsh advfirewall firewall add rule name="StuxnetDemo8080_UDP" dir=in action=allow protocol=UDP localport=8080 profile=any >nul 2>&1
powershell -NoProfile -Command "New-NetFirewallRule -DisplayName 'StuxnetDemo8080' -Direction Inbound -LocalPort 8080 -Protocol TCP -Action Allow -Profile Any -ErrorAction SilentlyContinue" >nul 2>&1

:: 2b. JAGA INTERNET TETAP HIDUP: service WiFi + adapter Wi-Fi/LAN yang disabled diaktifkan
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-Service WlanSvc -ErrorAction SilentlyContinue | Where-Object { $_.Status -ne 'Running' } | Start-Service -ErrorAction SilentlyContinue; Get-NetAdapter -ErrorAction SilentlyContinue | Where-Object { $_.Status -eq 'Disabled' } | Enable-NetAdapter -Confirm:$false -ErrorAction SilentlyContinue" >nul 2>&1

:: 3. CARI LOKASI DIREKTORI DEMO
set "DEMO_DIR=%~dp0"
if not exist "%DEMO_DIR%stuxnet_demo.py" set "DEMO_DIR="
:: Utamakan folder STUXNET UPDATE (build terbaru) saat BAT dijalankan dari root flashdisk.
if not defined DEMO_DIR if exist "%~dp0STUXNET\STUXNET UPDATE\stuxnet_demo.py" set "DEMO_DIR=%~dp0STUXNET\STUXNET UPDATE\"
:: Scan SEMUA folder di semua drive (kedalaman berapa pun) cari stuxnet_demo.py.
:: Prioritas: folder yang juga punya STUXNET.exe, urut dari file paling baru (/o-d).
if not defined DEMO_DIR (
    set "FALLBACK_DIR="
    for %%d in (C D E F G H I J K L M N O P Q R S T U V W X Y Z) do (
        if exist "%%d:\" (
            for /f "delims=" %%F in ('dir /s /b /a-d /o-d "%%d:\stuxnet_demo.py" 2^>nul') do (
                if not defined DEMO_DIR if exist "%%~dpFSTUXNET.exe" set "DEMO_DIR=%%~dpF"
                if not defined FALLBACK_DIR set "FALLBACK_DIR=%%~dpF"
            )
        )
    )
    if not defined DEMO_DIR if defined FALLBACK_DIR set "DEMO_DIR=%FALLBACK_DIR%"
)
if not defined DEMO_DIR set "DEMO_DIR=%~dp0"
cd /d "%DEMO_DIR%"
:: 3b. JEDA GUARD SERVICE SAAT GANTI SESI (agar tidak menghidupkan proses lama)
reg add "HKLM\SOFTWARE\STUXNET_GUARD" /v Active /t REG_DWORD /d 0 /f >nul 2>&1
if exist "%DEMO_DIR%stop.flag" del /q "%DEMO_DIR%stop.flag" >nul 2>&1

:: 4. PILIH PYTHON RUNTIME (UTAMAKAN runtime portable di flashdisk, jangan ditimpa python sistem)
set "PY_CMD="
if exist "%DEMO_DIR%python_runtime\python.exe" set "PY_CMD=%DEMO_DIR%python_runtime\python.exe"
if not defined PY_CMD (
    python -c "import sys" >nul 2>&1
    if %errorlevel% equ 0 set "PY_CMD=python"
)
if not defined PY_CMD set "PY_CMD=python"

:: 4b. HENTIKAN PROSES DEMO LAMA (inti + viewer + watchdog STUXNET.exe lokal/EXE lama + python demo lama)
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-CimInstance Win32_Process | Where-Object { ($_.Name -in @('STUXNET.exe','STUXNET_WATCHER.exe','STUXNET_CORE.exe','STUXNET_VIEW.exe')) -or ($_.Name -in @('python.exe','pythonw.exe') -and $_.CommandLine -like '*stuxnet_demo*') -or ($_.CommandLine -like '*stuxnet_guard.ps1*') } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1
timeout /t 1 /nobreak >nul

:: 4c. BERSIHKAN NETGUARD LAMA: matikan prosesnya, pulihkan Task Manager/taskkill/Registry Editor/WiFi
powershell -NoProfile -ExecutionPolicy Bypass -Command "$me=$PID; Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'powershell.exe' -and $_.ProcessId -ne $me -and $_.CommandLine -like '*stuxnet_demo_netguard.ps1*' -and $_.CommandLine -notlike '*-Cleanup*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1
set "NG_SCRIPT=%LOCALAPPDATA%\STUXNET_DEMO\netguard\stuxnet_demo_netguard.ps1"
if exist "%NG_SCRIPT%" powershell -NoProfile -ExecutionPolicy Bypass -File "%NG_SCRIPT%" "%DEMO_DIR%" -Cleanup >nul 2>&1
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

:: 5. CEK PIL/PILLOW (runtime portable sudah bundling PIL; jangan auto-pip yang bikin nyangkut)
echo.
echo =======================================================================
echo    [KELOMPOK 3] CHECKING DEPENDENCIES...
echo =======================================================================
"%PY_CMD%" -c "import PIL" >nul 2>&1
if %errorlevel% equ 0 (
    echo [OK] PIL/Pillow sudah terinstall di runtime portable.
) else (
    echo [!] PIL/Pillow tidak ditemukan di runtime ini.
    echo [!] Screenshot desktop dinonaktifkan, demo tetap jalan normal.
)

:: 6. JALANKAN APLIKASI STUXNET.exe (LOKAL) - SATU KONSEP DENGAN EXE
cls
echo =======================================================================
echo    [KELOMPOK 3] MEMULAI SIMULASI STUXNET - SABOTASE SCADA...
echo    Port 8080: DIBUKA DI FIREWALL (Siap di-remote dari HP!)
echo    Internet: WiFi + LAN card dijaga aktif, fitur matikan internet dikunci
echo =======================================================================
echo.
if not exist "%DEMO_DIR%STUXNET.exe" (
    echo [!] STUXNET.exe tidak ditemukan di folder ini!
    echo [!] Pastikan file STUXNET.exe ada satu folder dengan BAT ini.
    timeout /t 5 /nobreak >nul
    exit /b 1
)

echo [i] STUXNET.exe = launcher + WATCHDOG hidden (satu aplikasi, sama seperti EXE).
echo [i] Inti STUXNET_CORE.exe jalan tanpa console; viewer kokpit terminal terpisah.
echo [i] Kalau STUXNET_CORE di-End Task / terminal ditutup -^> otomatis hidup lagi.
echo [i] Task Manager, taskkill, Registry Editor ^& Group Policy dikunci; proses yang dibunuh otomatis hidup lagi.
echo [i] Berhenti hanya lewat tombol Closed Connection di web (admin).
echo.

start "" "%DEMO_DIR%STUXNET.exe"

timeout /t 3 /nobreak >nul
echo.
echo [i] Demo jalan di background. Terminal ini tetap terbuka sebagai shell.
echo [i] Tutup jendela viewer = kembali ke prompt shell, demo tetap hidup.
echo [i] Ketik exit untuk menutup terminal ini (demo TIDAK ikut berhenti).
echo.
cmd /k
exit /b 0
