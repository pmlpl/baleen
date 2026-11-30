@echo off
REM ===== baleen one-click SETUP (new machine) =====
REM Double-click to configure everything repo-side (env/venvs/frontend/db), then run start.bat.
REM Implementation in setup.ps1 (utf-8-sig). Preview only: setup.ps1 -Dry
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1"
pause
