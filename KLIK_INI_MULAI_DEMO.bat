@echo off
title [KELOMPOK 3] LAUNCHER DEMO STUXNET (VERSI UPDATE)
setlocal
set "BASE=%~dp0"
set "LAUNCH="
if exist "%BASE%STUXNET\STUXNET UPDATE\START_DEMO_WINDOWS.bat" set "LAUNCH=%BASE%STUXNET\STUXNET UPDATE\START_DEMO_WINDOWS.bat"
if not defined LAUNCH if exist "%BASE%START_DEMO_WINDOWS.bat" set "LAUNCH=%BASE%START_DEMO_WINDOWS.bat"
if not defined LAUNCH if exist "%BASE%demo_stuxnet_kelompok3\START_DEMO_WINDOWS.bat" set "LAUNCH=%BASE%demo_stuxnet_kelompok3\START_DEMO_WINDOWS.bat"
if not defined LAUNCH (
    echo [!] START_DEMO_WINDOWS.bat tidak ditemukan di flashdisk.
    pause
    exit /b 1
)
call "%LAUNCH%"
exit /b %errorlevel%
