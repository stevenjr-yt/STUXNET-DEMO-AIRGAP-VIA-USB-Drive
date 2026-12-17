@echo off
start "" /b powershell -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "%~dp0stuxnet_guard.ps1"
exit /b 0
