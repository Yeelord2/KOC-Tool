@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
if not exist "%~dp0.venv\Scripts\python.exe" (
  call "%~dp0First Time Setup.cmd"
  exit /b
)
"%~dp0.venv\Scripts\python.exe" -B "%~dp0KOCTool.py" %*
if errorlevel 1 (
  echo.
  echo KOC Tool could not start. Run First Time Setup.cmd if the Python installation changed.
  pause
)
