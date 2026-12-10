@echo off
setlocal
title Tool 2 - FCW
cd /d "%~dp0" || exit /b 1
call "%~dp0_python.bat" -m tool_launcher FCW
set "toolExit=%errorlevel%"
if not "%toolExit%"=="0" pause
exit /b %toolExit%
