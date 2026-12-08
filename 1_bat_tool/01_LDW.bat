@echo off
setlocal
title Tool 1 - LDW
set "PYTHONPATH=%~dp0;%~dp0..\mang_chung;%~dp0..\lwd;%~dp0..\FCW;%~dp0..\lka"
cd /d "%~dp0" || exit /b 1
where py >nul 2>&1
if errorlevel 1 (
    python -m tool_launcher LDW
) else (
    py -3.11 -m tool_launcher LDW
)
if errorlevel 1 pause
