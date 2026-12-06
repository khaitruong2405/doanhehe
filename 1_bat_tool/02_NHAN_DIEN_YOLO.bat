@echo off
setlocal
set "PYTHONPATH=%~dp0"
cd /d "%~dp0" || exit /b 1
py -3.11 -c "import tkinter, cv2, PIL, numpy" >nul 2>&1
if errorlevel 1 (
    python -m hieu_chinh_va_day_lai.xem_yolo
) else (
    py -3.11 -m hieu_chinh_va_day_lai.xem_yolo
)
if errorlevel 1 pause
