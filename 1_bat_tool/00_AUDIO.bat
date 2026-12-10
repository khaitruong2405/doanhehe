@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if "%~1"=="" (set /p "CYD_HOST=CYD IP: ") else (set "CYD_HOST=%~1")
if not defined CYD_HOST exit /b 1
call "%~dp0_python.bat" -m adas_core.voice_listener --host "%CYD_HOST%"
