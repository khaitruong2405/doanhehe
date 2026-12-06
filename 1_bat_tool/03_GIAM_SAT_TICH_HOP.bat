@echo off
setlocal
title ADAS - NHANH 3
set "PYTHONPATH=%~dp0;%~dp0..\mang_chung"
if not exist "%~dp0..\mang_chung\tools\discover_devices.py" (
    echo Khong tim thay mang_chung\tools\discover_devices.py.
    echo Giai nen ban cap nhat vao thu muc goc cua du an ADAS.
    pause
    exit /b 1
)
if not exist "%~dp0..\data_chay" mkdir "%~dp0..\data_chay"
cd /d "%~dp0..\data_chay" || exit /b 1
py -3.11 -c "import tkinter, cv2, numpy, PIL" >nul 2>&1
if not errorlevel 1 (
    py -3.11 -c "from tool02_lo_trinh.giam_sat import main; main(integrated=True)"
) else (
    python -c "from tool02_lo_trinh.giam_sat import main; main(integrated=True)"
)
if errorlevel 1 pause
