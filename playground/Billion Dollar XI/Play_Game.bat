@echo off
title Billion Dollar XI - Python Edition
cd /d "%~dp0"

echo ===================================================
echo   Starting Billion Dollar XI...
echo   Opening in your default web browser...
echo   (This window closes automatically when you exit)
echo ===================================================

if exist "%~dp0..\..\.venv\Scripts\python.exe" (
    "%~dp0..\..\.venv\Scripts\python.exe" app.py
) else (
    python app.py 2>nul || py app.py
)
