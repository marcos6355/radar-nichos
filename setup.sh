#!/usr/bin/env bash
# Prepara un Linux (Ubuntu/Debian) para el radar de nichos. Uso: bash setup.sh
set -e
cd "$(dirname "$0")"
sudo apt-get update
sudo apt-get install -y python3 python3-venv python3-pip ffmpeg
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
mkdir -p data logs
if [ ! -f .env ]; then
  echo "Falta .env: créalo en esta carpeta con tus claves (no va en git):"
  echo "  YT_API_KEY=..."
  echo "  GEMINI_API_KEY=..."
fi
python -m unittest discover -s tests -q && echo "✔ Pruebas"
echo "Listo. Para abrirlo:  bash iniciar.sh"
