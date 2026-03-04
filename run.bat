@echo off
cd /d "%~dp0"

title ASTRA — Offline AI Assistant v0.3

echo.
echo  ============================================================
echo    ASTRA — Offline Privacy-First AI Assistant  v0.3
echo  ============================================================
echo.

if not exist "astra_env\Scripts\python.exe" (
    echo  [ERROR] Virtual environment not found.
    echo  Create it using: python -m venv astra_env
    pause
    exit /b 1
)

if not exist "models\vosk-model-en-us-0.22" (
    echo  [WARNING] Vosk model not found at: models\vosk-model-en-us-0.22\
    echo.
    echo  Download from: https://alphacephei.com/vosk/models
    echo  Extract to:    astra\models\vosk-model-en-us-0.22\
    echo.
    pause
)

echo  Starting ASTRA...
echo  Note: Run as Administrator for global hotkeys.
echo.

astra_env\Scripts\python.exe main.py

if errorlevel 1 (
    echo.
    echo  [ASTRA] Exited with error %errorlevel%
    pause
)