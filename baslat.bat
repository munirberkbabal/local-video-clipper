@echo off
title YouTube Medya Indirici Baslatici
cd /d "%~dp0"

echo Uygulama baslatiliyor...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1"

if %errorlevel% neq 0 (
    echo.
    echo Bir hata olustu. Hata Kodu: %errorlevel%
    pause
)
