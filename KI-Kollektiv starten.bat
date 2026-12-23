@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Erster Start: Pakete werden eingerichtet...
  python -m venv .venv || py -3 -m venv .venv || goto fehler
)
rem Nach einem Update koennen neue Pakete dazukommen.
fc /b requirements.txt ".venv\eingerichtet.txt" >nul 2>nul
if errorlevel 1 (
  echo Pakete werden aktualisiert...
  ".venv\Scripts\python.exe" -m pip install -q -r requirements.txt || goto fehler
  copy /y requirements.txt ".venv\eingerichtet.txt" >nul
)
start "" ".venv\Scripts\pythonw.exe" app.py %*
exit /b 0
:fehler
echo Die Einrichtung hat nicht geklappt. Ist Python installiert?
pause
exit /b 1
