@echo off
setlocal
title ADAS - MURTAZA LANE
set "PYTHONPATH=%~dp0;%~dp0..\mang_chung;%~dp0..\data_chay"
cd /d "%~dp0\hieu_chinh_va_day_lai"
python murtaza_lane_tool.py
if errorlevel 1 pause
