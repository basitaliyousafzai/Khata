@echo off
setlocal
cd /d "%~dp0"
title Khata App Server

echo ==================================================
echo   Starting Khata App...
echo ==================================================

REM 1. Check Python installation
where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python is not installed or not in PATH.
    echo Please install Python 3.11 or newer from:
    echo   https://www.python.org/downloads/
    echo Make sure to check "Add Python to PATH" during installation.
    pause
    exit /b 1
)

REM 2. Create virtual environment on first run
if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Creating Python virtual environment...
    python -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Failed to create virtual environment.
        pause
        exit /b 1
    )
)

REM 3. Install requirements once (marker file prevents slow re-checks)
if not exist ".venv\.deps_installed" (
    echo [2/3] Installing required packages (first time only)...
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\pip.exe" install -r requirements.txt
    if errorlevel 1 (
        echo [ERROR] Failed to install dependencies. Check your internet connection.
        pause
        exit /b 1
    )
    echo installed > ".venv\.deps_installed"
)

REM 4. Launch server and open browser automatically
echo [3/3] Starting Khata server...
".venv\Scripts\python.exe" run_server.py

echo.
echo Khata App has stopped. Auto backup completed.
pause
