@echo off
setlocal
title ADAS - CONG CU 01
set "PYTHONPATH=%~dp0;%~dp0..\mang_chung;%~dp0..\data_chay"
cd /d "%~dp0..\data_chay"
py -3.11 -c "import tkinter, cv2, PIL" >nul 2>&1
if not errorlevel 1 (
    py -3.11 -m hieu_chinh_va_day_lai.giao_dien_roi_dong
) else (
    python -m hieu_chinh_va_day_lai.giao_dien_roi_dong
)
if errorlevel 1 pause
