@echo off
cd /d "%~dp0"
".venv04\Scripts\python.exe" -B -m unittest -v
pause
