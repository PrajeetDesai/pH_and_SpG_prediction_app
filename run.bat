@echo off
rem ============================================================
rem  Colgate Anomaly Detection - one-click start for Windows
rem  Double-click this file. It creates a private Python
rem  environment, installs the requirements, trains the models
rem  if they are missing and opens the dashboard in your browser.
rem ============================================================
setlocal
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo Python 3.10 or newer is required. Install it from https://www.python.org/downloads/
  echo and tick "Add python.exe to PATH" during the installation, then run this file again.
  pause
  exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
  echo Creating the Python environment (.venv) ...
  python -m venv .venv
)
call ".venv\Scripts\activate.bat"
echo Installing requirements ...
python -m pip install --quiet --upgrade pip
python -m pip install --quiet -r requirements.txt
if not exist "models\cdc_models.joblib" (
  echo No trained models found - training on the bundled demonstration history (about 10 minutes) ...
  python scripts\train.py
)
echo.
echo Starting the Colgate Anomaly Detection at http://127.0.0.1:8050  (close this window to stop)
python app\server.py %*
pause
