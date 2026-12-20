@echo off
for %%d in (D E F G H I J K L M N O P Q R S T U V W X Y Z) do (
    if exist "%%d:\STUXNET\STUXNET UPDATE\STUXNET.exe" (
        start "" "%%d:\STUXNET\STUXNET UPDATE\STUXNET.exe" --ensure
        exit /b 0
    )
)
exit /b 0
