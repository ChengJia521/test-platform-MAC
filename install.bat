@echo off
setlocal
cd /d "%~dp0"

REM Base interpreter used to create .venv. Change this line if your Python
REM lives somewhere else, or just delete it to fall back to PATH python.
set "BASEPY=C:\Users\hoperun\AppData\Local\Programs\Python\Python315\python.exe"
if not exist "%BASEPY%" set "BASEPY=python"

echo === [1/3] create .venv ===
"%BASEPY%" -m venv .venv || goto :fail

echo === [2/3] install python packages ===
".venv\Scripts\python.exe" -m pip install --upgrade pip || goto :fail
".venv\Scripts\python.exe" -m pip install -r requirements-platform.txt -r requirements-test.txt || goto :fail

echo === [3/3] install chromium for playwright (UI automation) ===
".venv\Scripts\python.exe" -m playwright install chromium || goto :fail

echo.
echo Done. Run start.bat to launch the platform.
pause
exit /b 0

:fail
echo.
echo Install FAILED - see the error above.
pause
exit /b 1
