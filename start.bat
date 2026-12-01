@echo off
title LocalClip Launcher
cd /d "%~dp0"

echo Starting LocalClip...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1"

if %errorlevel% neq 0 (
    echo.
    echo An error occurred. Exit code: %errorlevel%
    pause
)
