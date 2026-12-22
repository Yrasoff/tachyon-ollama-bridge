@echo off
cd /d "%~dp0"
if not exist ".venv04\Scripts\pythonw.exe" (
  echo Run install.cmd first.
  pause
  exit /b 1
)
start "" "%~dp0.venv04\Scripts\pythonw.exe" -B "%~dp0launch.py"
