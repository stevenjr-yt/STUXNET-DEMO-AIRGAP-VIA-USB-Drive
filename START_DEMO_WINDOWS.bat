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

:: 3. CARI LOKASI DIREKTORI DEMO
set "DEMO_DIR=%~dp0"
if not exist "%DEMO_DIR%stuxnet_demo.py" (
    for %%d in (C D E F G H I J K L M N O P Q R S T U V W X Y Z) do (
        if exist "%%d:\demo_stuxnet_kelompok3\stuxnet_demo.py" (
            set "DEMO_DIR=%%d:\demo_stuxnet_kelompok3\"
        )
    )
)
cd /d "%DEMO_DIR%"

:: 4. PILIH PYTHON RUNTIME
set "PY_CMD="
if exist "%DEMO_DIR%python_runtime\python.exe" (
    set "PY_CMD=%DEMO_DIR%python_runtime\python.exe"
)

python -c "import sys" >nul 2>&1
if %errorlevel% equ 0 set "PY_CMD=python"

if "%PY_CMD%"=="" set "PY_CMD=python"

:: 5. JALANKAN DEMO
cls
echo =======================================================================
echo    [KELOMPOK 3] MEMULAI SIMULASI STUXNET & SABOTASE SCADA...
echo    Port 8080: DIBUKA DI FIREWALL (Siap di-remote dari HP!)
echo =======================================================================
echo.

"%PY_CMD%" "%DEMO_DIR%stuxnet_demo.py"

if %errorlevel% neq 0 (
    echo.
    echo =======================================================================
    echo  [!] Simulasi selesai atau terjadi kendala.
    echo =======================================================================
    pause
)
