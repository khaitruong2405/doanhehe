@echo off
setlocal
title Tool 3 - LKA
cd /d "%~dp0" || exit /b 1
call "%~dp0_python.bat" -m tool_launcher LKA
set "toolExit=%errorlevel%"
if not "%toolExit%"=="0" pause
exit /b %toolExit%
