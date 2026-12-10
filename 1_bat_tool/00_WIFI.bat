@echo off
setlocal
title Tool 00 - WiFi
cd /d "%~dp0" || exit /b 1
call "%~dp0_python.bat" "%~dp0..\mang_chung\tools\wifi_tool.py"
set "toolExit=%errorlevel%"
if not "%toolExit%"=="0" pause
exit /b %toolExit%
