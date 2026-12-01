@echo off
rem Un solo comando: instala lo que falte y abre el radar en el navegador.
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set "PY=%LocalAppData%\Programs\Python\Python312\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" -c "import flask, yt_dlp, google.genai, cv2, tzdata" >nul 2>&1 || "%PY%" -m pip install -r requirements.txt
"%PY%" -m radar %*
if errorlevel 1 pause
