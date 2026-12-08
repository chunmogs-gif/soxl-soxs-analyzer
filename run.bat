@echo off
chcp 65001 >nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0analyze.ps1" -OpenReport
echo.
pause
