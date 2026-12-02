#!/usr/bin/env bash
# Linux: instala lo que falte (en .venv) y abre el radar en el navegador (http://127.0.0.1:8765). Ctrl+C lo para.
cd "$(dirname "$0")"
export PYTHONIOENCODING=utf-8
if [ ! -d .venv ]; then python3 -m venv .venv; fi
. .venv/bin/activate
python -c "import flask, yt_dlp, google.genai, cv2, tzdata" >/dev/null 2>&1 || pip install -r requirements.txt
python -m radar "$@"
