@echo off
rem Daily automatic run (started by Windows Task Scheduler "Analizador de canales").
rem LONG VIDEOS ONLY: uses all the usable quota (10,000 minus the 1,000 reserve for CanalStats).
rem Shorts are paused. To turn them back on, add this line before the long-video one:
rem   "C:\Users\marco\AppData\Local\Programs\Python\Python312\python.exe" niche_finder.py --format shorts --share 0.5 --no-open >> logs\daily.log 2>&1
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
if not exist logs mkdir logs
echo ===== %date% %time% ===== >> logs\daily.log
"C:\Users\marco\AppData\Local\Programs\Python\Python312\python.exe" niche_finder.py --format long --no-open >> logs\daily.log 2>&1
