@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    echo [VoiceBridge] Virtualenv .venv not found. Run: mise run setup
    pause
    exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" -m voicebridge
