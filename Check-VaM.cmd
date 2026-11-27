@echo off
setlocal
set "game=%~1"
if not defined game set /p "game=VaM game folder (contains VaM.exe): "
if not defined game exit /b 2
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0VaM-Preflight.ps1" -GameRoot "%game%"
set "scan_result=%errorlevel%"
pause
exit /b %scan_result%
