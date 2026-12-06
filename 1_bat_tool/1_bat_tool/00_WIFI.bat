@echo off
title ADAS - CONG CU 00 (WIFI)
set "PYTHONPATH=%~dp0..\mang_chung;%~dp0..\mang_chung\tools"
cd /d "%~dp0..\mang_chung"
python tools\wifi_tool.py
if errorlevel 1 pause
