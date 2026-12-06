@echo off
setlocal
title CAMERA ADAS - TOOL 02 - CHI XEM
set "PYTHONPATH=%~dp0;%~dp0..\mang_chung;%~dp0..\data_chay"
cd /d "%~dp0..\data_chay"
py -3.11 -c "import tkinter, cv2, PIL" >nul 2>&1
if not errorlevel 1 (
    py -3.11 -m tool02_lo_trinh.giam_sat
) else (
    python -m tool02_lo_trinh.giam_sat
)
if errorlevel 1 pause
