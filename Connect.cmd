@echo off
setlocal
set "CONNECT_MODE="
if /I "%~1"=="--cli" set "CONNECT_MODE=-Cli"
if not defined CONNECT_MTK_REPO if exist "%~dp0vendor\mtkclient" set "CONNECT_MTK_REPO=%~dp0vendor\mtkclient"
powershell.exe -NoProfile -STA -WindowStyle Hidden -ExecutionPolicy Bypass -File "%~dp0scripts\setup-window.ps1" %CONNECT_MODE%
if errorlevel 1 pause
