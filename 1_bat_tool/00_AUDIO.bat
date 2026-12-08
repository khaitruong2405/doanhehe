@echo off
setlocal
cd /d "%~dp0..\mang_chung" || exit /b 1
set "PYTHONPATH=%~dp0..;%~dp0..\mang_chung"
if "%~1"=="" (set /p "CYD_HOST=CYD IP: ") else (set "CYD_HOST=%~1")
if not defined CYD_HOST exit /b 1
py -3.11 -m adas_core.voice_listener --host "%CYD_HOST%"
