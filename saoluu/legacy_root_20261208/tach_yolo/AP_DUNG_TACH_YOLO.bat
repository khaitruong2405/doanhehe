@echo off
setlocal
py -3.11 -c "import sys" >nul 2>&1
if errorlevel 1 (
    python "%~dp0apply.py" "%~dp0..\1_bat_tool"
) else (
    py -3.11 "%~dp0apply.py" "%~dp0..\1_bat_tool"
)
pause
