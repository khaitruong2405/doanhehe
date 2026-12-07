@echo off
title Tool 00 - WiFi
cd /d "%~dp0"
py -3.11 "..\mang_chung\tools\wifi_tool.py"
if errorlevel 1 pause
