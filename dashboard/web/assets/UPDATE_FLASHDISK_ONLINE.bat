@echo off
title [KELOMPOK 3] AMBIL DEMO TERBARU DARI DOMAIN
color 0B

echo ======================================================================
echo  UPDATE DEMO STUXNET - AMBIL FILE TERBARU DARI DOMAIN
echo ======================================================================
echo.

echo [1/3] Mengunduh stuxnet_demo.py terbaru...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$o=Join-Path $env:TEMP 'stuxnet_demo_latest.py'; Invoke-WebRequest -Uri 'https://stuxnet.cysecdarmajaya.my.id/assets/stuxnet_demo.py' -OutFile $o -UseBasicParsing; if(!(Test-Path $o)){exit 1}"
if not exist "%TEMP%\stuxnet_demo_latest.py" (
    echo [X] Gagal mengunduh. Pastikan laptop terhubung internet.
    pause
    exit /b 1
)
echo [OK] File terbaru berhasil diunduh.

echo [2/3] Menyalin ke flashdisk...
set "FOUND=0"
for %%d in (C D E F G H I J K L M N O P Q R S T U V W X Y Z) do (
    if exist "%%d:\demo_stuxnet_kelompok3\stuxnet_demo.py" (
        copy /y "%TEMP%\stuxnet_demo_latest.py" "%%d:\demo_stuxnet_kelompok3\stuxnet_demo.py" >nul 2>&1
        echo   [OK] %%d:\demo_stuxnet_kelompok3\
        set "FOUND=1"
    )
    if exist "%%d:\STUXNET UPDATE\stuxnet_demo.py" (
        copy /y "%TEMP%\stuxnet_demo_latest.py" "%%d:\STUXNET UPDATE\stuxnet_demo.py" >nul 2>&1
        echo   [OK] %%d:\STUXNET UPDATE\
        set "FOUND=1"
    )
)

echo.
if "%FOUND%"=="1" (
    echo [3/3] SELESAI. File flashdisk sudah versi terbaru.
    echo.
    echo   LAKUKAN INI SEKARANG:
    echo   1. Tutup jendela demo yang sedang berjalan (klik x / Ctrl+C).
    echo   2. Jalankan ulang START_DEMO_WINDOWS.bat dari flashdisk.
    echo   3. Buka https://stuxnet.cysecdarmajaya.my.id/desktop
    echo      Status harus LIVE dan gambar desktop harus muncul.
) else (
    echo [!] Folder demo tidak ditemukan. Colok flashdisk dulu, lalu jalankan ulang.
)
echo.
pause
