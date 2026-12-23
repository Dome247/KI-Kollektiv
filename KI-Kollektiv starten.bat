@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Erster Start: Pakete werden eingerichtet...
  python -m venv .venv || py -3 -m venv .venv || goto fehler
  ".venv\Scripts\python.exe" -m pip install -q -r requirements.txt || goto fehler
)
start "" ".venv\Scripts\pythonw.exe" app.py %*
exit /b 0
:fehler
echo Die Einrichtung hat nicht geklappt. Ist Python installiert?
pause
exit /b 1
