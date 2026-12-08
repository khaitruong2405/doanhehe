@echo off
setlocal
title Tool 3 - LKA
set "PYTHONPATH=%~dp0;%~dp0..\mang_chung;%~dp0..\lwd;%~dp0..\FCW;%~dp0..\lka"
cd /d "%~dp0" || exit /b 1
where py >nul 2>&1
if errorlevel 1 (
    python -m tool_launcher LKA
) else (
    py -3.11 -m tool_launcher LKA
)
if errorlevel 1 pause
