@echo off
setlocal
if exist "%~dp0VaMPackageManager.exe" (
    start "" "%~dp0VaMPackageManager.exe"
    exit /b
)
where pythonw.exe >nul 2>nul
if errorlevel 1 (
    py -3 "%~dp0VaM-Packages.pyw"
    if errorlevel 1 pause
) else (
    start "" pythonw.exe "%~dp0VaM-Packages.pyw"
)
