@echo off
setlocal
pushd "%~dp0" || exit /b 1
title Meteorology-AI-Group8
set "EXE=.venv\Scripts\python.exe"
if not exist "%EXE%" set "EXE=.runtime\python\python.exe"
if not exist "%EXE%" (
    echo Python environment missing. See README.md or run the two commands below:
    echo    py -3.11 -m venv .venv
    echo    .venv\Scripts\python.exe -m pip install -r requirements.txt
    popd
    pause
    exit /b 1
)
echo Starting EGWU CL31 on this computer...
"%EXE%" -I -B -X utf8 "experiments\launch_console.py" %*
set "rc=%errorlevel%"
if not "%rc%"=="0" pause
popd
exit /b %rc%
