#!/usr/bin/env bash
# Linux: la pasada diaria automática (equivale a run_daily.bat). Para programarla:  crontab -e  y añade por ejemplo
#   0 8 * * *  bash /ruta/a/radar-nichos/run_daily.sh
cd "$(dirname "$0")"
export PYTHONIOENCODING=utf-8
mkdir -p logs
. .venv/bin/activate
echo "===== $(date) =====" >> logs/daily.log
nice -n 10 python niche_finder.py --format long --no-open >> logs/daily.log 2>&1
