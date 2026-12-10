@echo off
setlocal
set "PYTHONPATH=%~dp0;%~dp0..;%~dp0..\mang_chung"
if defined ADAS_PYTHON goto custom
if exist "%~dp0..\.venv\Scripts\python.exe" goto venv
where py >nul 2>&1
if errorlevel 1 goto system
py -3.11 -c "import sys" >nul 2>&1
if not errorlevel 1 goto py311
:system
python %*
exit /b %errorlevel%
:py311
py -3.11 %*
exit /b %errorlevel%
:venv
"%~dp0..\.venv\Scripts\python.exe" %*
exit /b %errorlevel%
:custom
"%ADAS_PYTHON%" %*
exit /b %errorlevel%
