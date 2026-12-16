@echo off
title [KELOMPOK 3] UPDATE FILE DEMO DI FLASHDISK
color 0B

:: Menyalin stuxnet_demo.py terbaru ke semua flashdisk yang terpasang.
:: Jalankan file ini dari folder hasil download / repo, lalu colok flashdisk.

echo ======================================================================
echo  UPDATE FLASHDISK - STUXNET DEMO KELOMPOK 3
echo ======================================================================
echo.

set "SRC=%~dp0stuxnet_demo.py"
if not exist "%SRC%" (
    echo [X] File %SRC% tidak ditemukan.
    pause
    exit /b 1
)

set "FOUND=0"
for %%d in (D E F G H I J K L M N O P Q R S T U V W X Y Z) do (
    if exist "%%d:\demo_stuxnet_kelompok3\stuxnet_demo.py" (
        copy /y "%SRC%" "%%d:\demo_stuxnet_kelompok3\stuxnet_demo.py" >nul 2>&1
        if exist "%%d:\demo_stuxnet_kelompok3\stuxnet_demo.py" (
            echo [OK] Terupdate di %%d:\demo_stuxnet_kelompok3\
            set "FOUND=1"
        )
    )
)

echo.
if "%FOUND%"=="1" (
    echo [SELESAI] Flashdisk sudah pakai kode terbaru.
    echo.
    echo  Sekarang jalankan WATCHER_AUTO_COLOK_WINDOWS.bat dari flashdisk.
    echo  Saat demo jalan, buka https://stuxnet.cysecdarmajaya.my.id
    echo  Status harus berubah jadi SESI AKTIF / LIVE (tanpa IP lokal).
) else (
    echo [!] Flashdisk dengan folder demo_stuxnet_kelompok3 belum terdeteksi.
    echo     Colok flashdisk dulu, lalu jalankan ulang file ini.
    echo     Atau salin manual stuxnet_demo.py ke folder demo di flashdisk.
)
echo.
pause
