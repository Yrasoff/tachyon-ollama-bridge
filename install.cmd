@echo off
setlocal
cd /d "%~dp0"
echo Tachyon Ollama Bridge 0.4.2 - Windows x64
echo Step 1/3 - Creating a separate Python environment
if exist ".venv04\Scripts\python.exe" goto packages
py -3.14 -m venv .venv04
if errorlevel 1 py -3.12 -m venv .venv04
if errorlevel 1 goto failed
:packages
echo Step 2/3 - Installing Qt and system metrics
".venv04\Scripts\python.exe" -m pip install --disable-pip-version-check --only-binary=:all: -r requirements.txt
if errorlevel 1 goto failed
echo Step 3/3 - Checking Qt and Bridge
".venv04\Scripts\python.exe" -B -c "import app,psutil,PySide6; a=app.QApplication([]); print('Qt OK',PySide6.__version__)"
if errorlevel 1 goto failed
echo Installation complete. Close old Bridge using Exit, then run 01-start.cmd.
pause
exit /b 0
:failed
echo Setup failed. Check Python 3.14 or 3.12 x64, Internet access and the error above.
pause
exit /b 1
